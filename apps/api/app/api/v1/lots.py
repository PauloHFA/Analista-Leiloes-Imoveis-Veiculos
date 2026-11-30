from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.deps import TenantContext, get_current_tenant
from app.core.storage import (
    build_tenant_storage_key,
    compute_sha256,
    get_storage_backend,
)
from app.db.models import AnalysisRun, AuctionLot, AuditLog, Document
from app.db.session import get_db
from app.pipeline.authenticity import verify_auction_authenticity
from app.pipeline.pdf_parser import parse_pdf_bytes, run_ocr_on_low_text_pages

router = APIRouter(prefix="/lots", tags=["lots"])


class CreateLotRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=255)
    uf: str | None = Field(default=None, min_length=2, max_length=2)
    city: str | None = Field(default=None, max_length=120)
    auction_url: str | None = Field(default=None, max_length=1000)
    auctioneer_name: str | None = Field(default=None, max_length=160)
    auctioneer_registry: str | None = Field(default=None, max_length=80)


async def _get_tenant_lot_or_404(db: AsyncSession, org_id: str, lot_id: str) -> AuctionLot:
    stmt = select(AuctionLot).where(
        AuctionLot.id == lot_id,
        AuctionLot.organization_id == org_id,
    )
    lot = (await db.execute(stmt)).scalar_one_or_none()
    if lot is None:
        raise HTTPException(status_code=404, detail="Lote não encontrado neste workspace.")
    return lot


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_lot(
    payload: CreateLotRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    auth_check = verify_auction_authenticity(
        auction_url=payload.auction_url,
        auctioneer_name=payload.auctioneer_name,
        auctioneer_registry=payload.auctioneer_registry,
    )
    lot = AuctionLot(
        organization_id=ctx.organization.id,
        created_by_user_id=ctx.user.id,
        source_type="manual",
        asset_type="imovel",
        title=payload.title.strip(),
        uf=payload.uf.upper() if payload.uf else None,
        city=payload.city.strip() if payload.city else None,
        auction_url=payload.auction_url.strip() if payload.auction_url else None,
        auctioneer_name=payload.auctioneer_name.strip() if payload.auctioneer_name else None,
        auctioneer_registry=payload.auctioneer_registry.strip() if payload.auctioneer_registry else None,
        domain_trust_status=auth_check.status,
        domain_trust_details=auth_check.to_dict(),
        collected_at=datetime.now(UTC),
    )
    db.add(lot)
    await db.commit()
    await db.refresh(lot)

    return {
        "id": lot.id,
        "title": lot.title,
        "uf": lot.uf,
        "city": lot.city,
        "source_type": lot.source_type,
        "auction_url": lot.auction_url,
        "domain_trust_status": lot.domain_trust_status,
        "domain_trust_details": lot.domain_trust_details,
        "created_at": lot.created_at.isoformat(),
    }


@router.get("")
async def list_lots(
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(AuctionLot)
        .where(AuctionLot.organization_id == ctx.organization.id)
        .order_by(desc(AuctionLot.created_at))
        .limit(100)
    )
    lots = list((await db.execute(stmt)).scalars().all())
    result = []
    for lot in lots:
        docs = list(
            (
                await db.execute(
                    select(Document).where(
                        Document.lot_id == lot.id,
                        Document.organization_id == ctx.organization.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        latest_run = (
            await db.execute(
                select(AnalysisRun)
                .where(
                    AnalysisRun.lot_id == lot.id,
                    AnalysisRun.organization_id == ctx.organization.id,
                )
                .order_by(desc(AnalysisRun.started_at))
                .limit(1)
            )
        ).scalar_one_or_none()

        result.append(
            {
                "id": lot.id,
                "title": lot.title,
                "uf": lot.uf,
                "city": lot.city,
                "source_type": lot.source_type,
                "domain_trust_status": lot.domain_trust_status,
                "documents_count": len(docs),
                "has_matricula": any(d.doc_type == "matricula" for d in docs),
                "latest_analysis": (
                    {
                        "id": latest_run.id,
                        "status": latest_run.status,
                        "risk_score": latest_run.risk_score,
                        "risk_level": latest_run.risk_level,
                        "completed_at": latest_run.completed_at.isoformat() if latest_run.completed_at else None,
                    }
                    if latest_run
                    else None
                ),
                "created_at": lot.created_at.isoformat(),
            }
        )
    return {"lots": result}


@router.get("/compare")
async def compare_lots(
    lot_ids: str = Query(..., description="IDs dos lotes separados por vírgula (2 a 4 lotes)"),
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    """Compara lado a lado de 2 a 4 lotes do mesmo workspace."""
    ids = [i.strip() for i in lot_ids.split(",") if i.strip()]
    if len(ids) < 2 or len(ids) > 4:
        raise HTTPException(status_code=400, detail="Informe entre 2 e 4 IDs de lotes para comparação.")

    from app.db.models import ExtractedFinding, FinancialScenario, MissingInfoItem

    comparisons = []
    for lid in ids:
        lot = await _get_tenant_lot_or_404(db, ctx.organization.id, lid)
        run = (
            await db.execute(
                select(AnalysisRun)
                .where(
                    AnalysisRun.lot_id == lot.id,
                    AnalysisRun.organization_id == ctx.organization.id,
                    AnalysisRun.status == "completed",
                )
                .order_by(desc(AnalysisRun.completed_at))
                .limit(1)
            )
        ).scalar_one_or_none()

        findings_map = {}
        missing_count = 0
        base_scenario = None
        if run:
            findings = list(
                (await db.execute(select(ExtractedFinding).where(ExtractedFinding.analysis_run_id == run.id)))
                .scalars()
                .all()
            )
            findings_map = {
                f.field_key: {"value": f.normalized_value, "status": f.verification_status}
                for f in findings
            }
            missing_count = len(
                list(
                    (await db.execute(select(MissingInfoItem).where(MissingInfoItem.analysis_run_id == run.id)))
                    .scalars()
                    .all()
                )
            )
            scen = (
                await db.execute(
                    select(FinancialScenario).where(
                        FinancialScenario.analysis_run_id == run.id,
                        FinancialScenario.scenario_name == "base_fast",
                    )
                )
            ).scalar_one_or_none()
            if scen:
                base_scenario = {
                    "total_cash_cost": scen.outputs_json.get("total_cash_cost"),
                    "base_roi_pct": scen.outputs_json.get("returns_by_market_band", {})
                    .get("base", {})
                    .get("roi_pct"),
                    "base_net_profit": scen.outputs_json.get("returns_by_market_band", {})
                    .get("base", {})
                    .get("net_profit"),
                }

        comparisons.append(
            {
                "lot_id": lot.id,
                "title": lot.title,
                "city": lot.city,
                "uf": lot.uf,
                "domain_trust_status": lot.domain_trust_status,
                "risk_score": run.risk_score if run else None,
                "risk_level": run.risk_level if run else None,
                "missing_info_count": missing_count,
                "key_findings": {
                    k: findings_map.get(k)
                    for k in (
                        "occupation_status",
                        "condo_debt_responsibility",
                        "iptu_debt_responsibility",
                        "matricula_encumbrances",
                        "financing_allowed",
                        "fgts_allowed",
                    )
                },
                "base_financial": base_scenario,
            }
        )

    return {"comparisons": comparisons}


@router.get("/{lot_id}")
async def get_lot_detail(
    lot_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    lot = await _get_tenant_lot_or_404(db, ctx.organization.id, lot_id)
    docs = list(
        (
            await db.execute(
                select(Document)
                .where(Document.lot_id == lot.id, Document.organization_id == ctx.organization.id)
                .order_by(Document.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    runs = list(
        (
            await db.execute(
                select(AnalysisRun)
                .where(AnalysisRun.lot_id == lot.id, AnalysisRun.organization_id == ctx.organization.id)
                .order_by(desc(AnalysisRun.started_at))
            )
        )
        .scalars()
        .all()
    )

    return {
        "lot": {
            "id": lot.id,
            "title": lot.title,
            "uf": lot.uf,
            "city": lot.city,
            "source_type": lot.source_type,
            "auction_url": lot.auction_url,
            "auctioneer_name": lot.auctioneer_name,
            "auctioneer_registry": lot.auctioneer_registry,
            "domain_trust_status": lot.domain_trust_status,
            "domain_trust_details": lot.domain_trust_details,
            "collected_at": lot.collected_at.isoformat() if lot.collected_at else None,
            "created_at": lot.created_at.isoformat(),
        },
        "documents": [
            {
                "id": d.id,
                "doc_type": d.doc_type,
                "filename": d.filename,
                "sha256": d.sha256,
                "file_size_bytes": d.file_size_bytes,
                "page_count": d.page_count,
                "ocr_used": d.ocr_used,
                "low_text_pages": d.low_text_pages or [],
                "retention_until": d.retention_until.isoformat() if d.retention_until else None,
                "created_at": d.created_at.isoformat(),
            }
            for d in docs
        ],
        "analysis_runs": [
            {
                "id": r.id,
                "status": r.status,
                "dual_read_mode": r.dual_read_mode,
                "model_a": r.model_a,
                "model_b": r.model_b,
                "risk_score": r.risk_score,
                "risk_level": r.risk_level,
                "total_tokens": r.total_input_tokens + r.total_output_tokens,
                "estimated_cost_usd": str(r.estimated_cost_usd),
                "started_at": r.started_at.isoformat(),
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            }
            for r in runs
        ],
    }


@router.post("/{lot_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_document(
    lot_id: str,
    doc_type: Literal["edital", "matricula", "outros"] = Form(...),
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    lot = await _get_tenant_lot_or_404(db, ctx.organization.id, lot_id)
    settings = get_settings()

    pdf_bytes = await file.read()
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(pdf_bytes) == 0:
        raise HTTPException(status_code=400, detail="Arquivo vazio.")
    if len(pdf_bytes) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Arquivo excede o limite de {settings.max_upload_mb} MB.",
        )
    if not pdf_bytes.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Apenas arquivos PDF válidos são aceitos.")

    try:
        parsed = parse_pdf_bytes(pdf_bytes)
        if parsed.low_text_pages:
            parsed = await run_ocr_on_low_text_pages(pdf_bytes, parsed)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Não foi possível ler o PDF: {exc}")

    sha = compute_sha256(pdf_bytes)
    retention_until = datetime.now(UTC) + timedelta(days=ctx.organization.data_retention_days)

    doc = Document(
        organization_id=ctx.organization.id,
        lot_id=lot.id,
        doc_type=doc_type,
        filename=file.filename or f"{doc_type}.pdf",
        storage_key="pending",
        sha256=sha,
        file_size_bytes=len(pdf_bytes),
        page_count=parsed.page_count,
        ocr_used=parsed.ocr_used,
        low_text_pages=parsed.low_text_pages,
        extracted_pages=parsed.to_pages_json(),
        retention_until=retention_until,
    )
    db.add(doc)
    await db.flush()

    storage_key = build_tenant_storage_key(ctx.organization.id, lot.id, doc.id, doc.filename)
    storage = get_storage_backend()
    storage.put_bytes(storage_key, pdf_bytes, content_type="application/pdf")
    doc.storage_key = storage_key

    db.add(
        AuditLog(
            organization_id=ctx.organization.id,
            user_id=ctx.user.id,
            action="document_uploaded",
            resource_type="document",
            resource_id=doc.id,
            metadata_json={"doc_type": doc_type, "page_count": parsed.page_count, "sha256": sha},
        )
    )
    await db.commit()
    await db.refresh(doc)

    return {
        "id": doc.id,
        "doc_type": doc.doc_type,
        "filename": doc.filename,
        "sha256": doc.sha256,
        "page_count": doc.page_count,
        "ocr_used": doc.ocr_used,
        "low_text_pages": doc.low_text_pages,
        "cnj_numbers_detected": parsed.cnj_numbers,
        "retention_until": doc.retention_until.isoformat() if doc.retention_until else None,
    }


@router.get("/{lot_id}/documents/{doc_id}/file")
async def download_private_document(
    lot_id: str,
    doc_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    """Retorna o PDF privado exclusivamente para membros da organização proprietária."""
    stmt = select(Document).where(
        Document.id == doc_id,
        Document.lot_id == lot_id,
        Document.organization_id == ctx.organization.id,
    )
    doc = (await db.execute(stmt)).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Documento não encontrado neste workspace.")

    storage = get_storage_backend()
    try:
        data = storage.get_bytes(doc.storage_key)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Arquivo PDF não localizado no storage privado.")

    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{doc.filename}"'},
    )


@router.delete("/{lot_id}/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document_lgpd(
    lot_id: str,
    doc_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    """Exclusão definitiva de documento (compliance LGPD) com trilha de auditoria."""
    stmt = select(Document).where(
        Document.id == doc_id,
        Document.lot_id == lot_id,
        Document.organization_id == ctx.organization.id,
    )
    doc = (await db.execute(stmt)).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Documento não encontrado neste workspace.")

    storage = get_storage_backend()
    storage.delete(doc.storage_key)

    db.add(
        AuditLog(
            organization_id=ctx.organization.id,
            user_id=ctx.user.id,
            action="document_deleted_lgpd",
            resource_type="document",
            resource_id=doc.id,
            metadata_json={"filename": doc.filename, "doc_type": doc.doc_type},
        )
    )
    await db.delete(doc)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
