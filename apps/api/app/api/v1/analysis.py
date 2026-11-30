from decimal import Decimal
from typing import Any

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import LEGAL_DISCLAIMER
from app.core.deps import (
    TenantContext,
    enforce_monthly_analysis_quota,
    get_current_tenant,
)
from app.core.security import create_share_token, decode_token, redact_pii_text
from app.db.models import (
    AnalysisRun,
    AuctionLot,
    AuditLog,
    Document,
    ExtractedFinding,
    FinancialScenario,
    JudicialProcess,
    MissingInfoItem,
)
from app.db.session import get_db
from app.pipeline.financial_engine import FinancialInputs, calculate_financial_scenario
from app.pipeline.orchestrator import execute_analysis_run

router = APIRouter(tags=["analysis"])


class TriggerAnalysisRequest(BaseModel):
    override_bid_amount: Decimal | None = Field(default=None, ge=0)
    override_appraisal_value: Decimal | None = Field(default=None, ge=0)


class ShareReportRequest(BaseModel):
    anonymize_pii: bool = True
    expires_hours: int = Field(default=72, ge=1, le=720)


async def _build_full_report_payload(
    db: AsyncSession,
    *,
    run: AnalysisRun,
    lot: AuctionLot,
    anonymize_pii: bool = False,
) -> dict[str, Any]:
    findings = list(
        (await db.execute(select(ExtractedFinding).where(ExtractedFinding.analysis_run_id == run.id)))
        .scalars()
        .all()
    )
    processes = list(
        (await db.execute(select(JudicialProcess).where(JudicialProcess.analysis_run_id == run.id)))
        .scalars()
        .all()
    )
    scenarios = list(
        (await db.execute(select(FinancialScenario).where(FinancialScenario.analysis_run_id == run.id)))
        .scalars()
        .all()
    )
    missing = list(
        (await db.execute(select(MissingInfoItem).where(MissingInfoItem.analysis_run_id == run.id)))
        .scalars()
        .all()
    )
    docs = list(
        (
            await db.execute(
                select(Document).where(
                    Document.lot_id == lot.id,
                    Document.organization_id == lot.organization_id,
                )
            )
        )
        .scalars()
        .all()
    )

    def _clean(text: str | None) -> str | None:
        if text is None:
            return None
        return redact_pii_text(text) if anonymize_pii else text

    return {
        "legal_disclaimer": LEGAL_DISCLAIMER,
        "anonymized_lgpd": anonymize_pii,
        "analysis": {
            "id": run.id,
            "status": run.status,
            "prompt_version": run.prompt_version,
            "dual_read_mode": run.dual_read_mode,
            "model_a": run.model_a,
            "model_b": run.model_b,
            "risk_score": run.risk_score,
            "risk_level": run.risk_level,
            "risk_breakdown": run.risk_breakdown or [],
            "telemetry": {
                "input_tokens": run.total_input_tokens,
                "output_tokens": run.total_output_tokens,
                "total_tokens": run.total_input_tokens + run.total_output_tokens,
                "estimated_cost_usd": str(run.estimated_cost_usd),
            },
            "started_at": run.started_at.isoformat(),
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        },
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
        },
        "documents": [
            {
                "id": d.id,
                "doc_type": d.doc_type,
                "filename": d.filename,
                "page_count": d.page_count,
                "ocr_used": d.ocr_used,
                "low_text_pages": d.low_text_pages or [],
                "pages": (
                    [
                        {
                            "page_number": p["page_number"],
                            "text": _clean(p.get("text", "")),
                        }
                        for p in (d.extracted_pages or [])
                    ]
                    if not anonymize_pii
                    else []
                ),
            }
            for d in docs
        ],
        "missing_info_panel": [
            {
                "id": m.id,
                "severity": m.severity,
                "code": m.code,
                "title": m.title,
                "description": _clean(m.description),
                "recommended_action": m.recommended_action,
            }
            for m in missing
        ],
        "findings": [
            {
                "id": f.id,
                "category": f.category,
                "field_key": f.field_key,
                "label": f.label,
                "normalized_value": f.normalized_value,
                "verification_status": f.verification_status,
                "quote_exact": _clean(f.quote_exact),
                "page_number": f.page_number,
                "clause_ref": f.clause_ref,
                "char_start": f.char_start,
                "char_end": f.char_end,
                "match_score": f.match_score,
                "model_a_payload": f.model_a_payload if not anonymize_pii else None,
                "model_b_payload": f.model_b_payload if not anonymize_pii else None,
            }
            for f in findings
        ],
        "judicial_processes": [
            {
                "id": p.id,
                "cnj_number": p.cnj_number,
                "tribunal": p.tribunal,
                "status": p.status,
                "classe": p.classe,
                "assuntos": p.assuntos or [],
                "orgao_julgador": p.orgao_julgador,
                "filing_date": p.filing_date,
                "movements": p.movements or [],
                "source_note": p.source_note,
                "checked_at": p.checked_at.isoformat(),
            }
            for p in processes
        ],
        "financial_scenarios": [
            {
                "id": s.id,
                "scenario_name": s.scenario_name,
                "inputs": s.inputs_json,
                "outputs": s.outputs_json,
                "updated_at": s.updated_at.isoformat(),
            }
            for s in scenarios
        ],
    }


@router.post("/lots/{lot_id}/analyze", status_code=status.HTTP_201_CREATED)
async def trigger_lot_analysis(
    lot_id: str,
    payload: TriggerAnalysisRequest | None = None,
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    await enforce_monthly_analysis_quota(ctx, db)

    lot = (
        await db.execute(
            select(AuctionLot).where(
                AuctionLot.id == lot_id,
                AuctionLot.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if lot is None:
        raise HTTPException(status_code=404, detail="Lote não encontrado neste workspace.")

    run = AnalysisRun(
        organization_id=ctx.organization.id,
        lot_id=lot.id,
        status="queued",
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)

    req = payload or TriggerAnalysisRequest()
    try:
        await execute_analysis_run(
            db,
            run=run,
            lot=lot,
            user_id=ctx.user.id,
            override_bid_amount=req.override_bid_amount,
            override_appraisal_value=req.override_appraisal_value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return await _build_full_report_payload(db, run=run, lot=lot, anonymize_pii=False)


@router.get("/analysis/{run_id}")
async def get_analysis_report(
    run_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    run = (
        await db.execute(
            select(AnalysisRun).where(
                AnalysisRun.id == run_id,
                AnalysisRun.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=404, detail="Análise não encontrada neste workspace.")

    lot = await db.get(AuctionLot, run.lot_id)
    if lot is None or lot.organization_id != ctx.organization.id:
        raise HTTPException(status_code=404, detail="Lote não encontrado.")

    return await _build_full_report_payload(db, run=run, lot=lot, anonymize_pii=False)


@router.post("/analysis/{run_id}/simulate")
async def simulate_custom_financial(
    run_id: str,
    inputs: FinancialInputs,
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    """Recalcula cenário financeiro 100% determinístico com parâmetros editados pelo usuário."""
    run = (
        await db.execute(
            select(AnalysisRun).where(
                AnalysisRun.id == run_id,
                AnalysisRun.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=404, detail="Análise não encontrada neste workspace.")

    outputs = calculate_financial_scenario(inputs)

    existing = (
        await db.execute(
            select(FinancialScenario).where(
                FinancialScenario.analysis_run_id == run.id,
                FinancialScenario.scenario_name == "custom",
            )
        )
    ).scalar_one_or_none()

    inputs_dict = inputs.model_dump(mode="json")
    if existing:
        existing.inputs_json = inputs_dict
        existing.outputs_json = outputs
    else:
        db.add(
            FinancialScenario(
                analysis_run_id=run.id,
                scenario_name="custom",
                inputs_json=inputs_dict,
                outputs_json=outputs,
            )
        )
    await db.commit()

    return {
        "scenario_name": "custom",
        "inputs": inputs_dict,
        "outputs": outputs,
        "legal_disclaimer": LEGAL_DISCLAIMER,
    }


@router.post("/analysis/{run_id}/share")
async def create_shareable_report_link(
    run_id: str,
    payload: ShareReportRequest,
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    run = (
        await db.execute(
            select(AnalysisRun).where(
                AnalysisRun.id == run_id,
                AnalysisRun.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=404, detail="Análise não encontrada neste workspace.")

    token = create_share_token(
        organization_id=ctx.organization.id,
        analysis_run_id=run.id,
        anonymize_pii=payload.anonymize_pii,
        expires_hours=payload.expires_hours,
    )
    db.add(
        AuditLog(
            organization_id=ctx.organization.id,
            user_id=ctx.user.id,
            action="report_shared",
            resource_type="analysis_run",
            resource_id=run.id,
            metadata_json={
                "anonymize_pii": payload.anonymize_pii,
                "expires_hours": payload.expires_hours,
            },
        )
    )
    await db.commit()
    return {
        "share_token": token,
        "share_path": f"/shared/{token}",
        "anonymize_pii": payload.anonymize_pii,
        "expires_hours": payload.expires_hours,
    }


@router.get("/reports/shared/{share_token}")
async def get_shared_report(
    share_token: str,
    db: AsyncSession = Depends(get_db),
):
    try:
        payload = decode_token(share_token)
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Link de compartilhamento inválido ou expirado.")

    if payload.get("type") != "report_share":
        raise HTTPException(status_code=401, detail="Token inválido.")

    run_id = payload.get("run_id")
    org_id = payload.get("org")
    anonymize_pii = bool(payload.get("anonymize_pii", True))

    run = (
        await db.execute(
            select(AnalysisRun).where(
                AnalysisRun.id == run_id,
                AnalysisRun.organization_id == org_id,
            )
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=404, detail="Relatório compartilhado não encontrado.")

    lot = await db.get(AuctionLot, run.lot_id)
    if lot is None:
        raise HTTPException(status_code=404, detail="Lote não encontrado.")

    return await _build_full_report_payload(db, run=run, lot=lot, anonymize_pii=anonymize_pii)
