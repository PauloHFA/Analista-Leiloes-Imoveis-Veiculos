from decimal import Decimal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.caixa_collector import (
    VALID_UFS,
    fetch_caixa_csv_bytes,
    sync_caixa_catalog_from_csv,
)
from app.core.config import get_settings
from app.core.deps import TenantContext, get_current_tenant
from app.db.models import AuctionLot, CaixaCatalogItem
from app.db.session import get_db
from app.pipeline.authenticity import verify_auction_authenticity

router = APIRouter(prefix="/caixa", tags=["caixa"])


@router.get("/items")
async def list_caixa_items(
    uf: str | None = Query(default=None, min_length=2, max_length=2),
    city: str | None = Query(default=None),
    min_discount: Decimal | None = Query(default=None, ge=0, le=100),
    max_price: Decimal | None = Query(default=None, ge=0),
    modality: str | None = Query(default=None),
    only_active: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    target_uf = (uf or get_settings().caixa_default_uf).upper()
    stmt = select(CaixaCatalogItem).where(CaixaCatalogItem.uf == target_uf)

    if only_active:
        stmt = stmt.where(CaixaCatalogItem.is_active.is_(True))
    if city:
        stmt = stmt.where(CaixaCatalogItem.city.ilike(f"%{city.strip()}%"))
    if min_discount is not None:
        stmt = stmt.where(CaixaCatalogItem.discount_pct >= min_discount)
    if max_price is not None:
        stmt = stmt.where(CaixaCatalogItem.min_bid <= max_price)
    if modality:
        stmt = stmt.where(CaixaCatalogItem.modality.ilike(f"%{modality.strip()}%"))

    stmt = stmt.order_by(desc(CaixaCatalogItem.discount_pct), CaixaCatalogItem.min_bid.asc())
    stmt = stmt.offset(offset).limit(limit)

    items = list((await db.execute(stmt)).scalars().all())
    return {
        "uf": target_uf,
        "count": len(items),
        "items": [
            {
                "id": it.id,
                "caixa_id": it.caixa_id,
                "uf": it.uf,
                "city": it.city,
                "neighborhood": it.neighborhood,
                "address": it.address,
                "property_type": it.property_type,
                "description": it.description,
                "appraisal_value": str(it.appraisal_value) if it.appraisal_value is not None else None,
                "min_bid": str(it.min_bid) if it.min_bid is not None else None,
                "discount_pct": str(it.discount_pct) if it.discount_pct is not None else None,
                "modality": it.modality,
                "source_url": it.source_url,
                "collected_at": it.collected_at.isoformat() if it.collected_at else None,
                "is_active": it.is_active,
            }
            for it in items
        ],
    }


@router.post("/sync")
async def sync_caixa_uf(
    uf: str | None = Query(default=None, min_length=2, max_length=2),
    csv_file: UploadFile | None = File(default=None),
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    """
    Sincroniza a lista oficial da Caixa para a UF escolhida.
    Aceita upload direto do CSV oficial da Caixa ou tenta download do arquivo público oficial.
    """
    target_uf = (uf or get_settings().caixa_default_uf).upper()
    if target_uf not in VALID_UFS:
        raise HTTPException(status_code=400, detail=f"UF inválida: {target_uf}")

    if csv_file is not None:
        csv_bytes = await csv_file.read()
    else:
        try:
            csv_bytes = await fetch_caixa_csv_bytes(target_uf)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=(
                    f"Não foi possível baixar o CSV oficial da Caixa para {target_uf}: {exc}. "
                    "Você também pode enviar o arquivo CSV oficial baixado manualmente no campo 'csv_file'."
                ),
            )

    summary = await sync_caixa_catalog_from_csv(db, uf=target_uf, csv_bytes=csv_bytes)
    return summary


@router.post("/items/{caixa_item_id}/import-to-lot", status_code=status.HTTP_201_CREATED)
async def import_caixa_item_to_lot(
    caixa_item_id: str,
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    """Importa um imóvel público da Caixa para um lote privado no workspace do usuário."""
    item = await db.get(CaixaCatalogItem, caixa_item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Imóvel da Caixa não encontrado no catálogo.")

    url = item.source_url or f"https://venda-imoveis.caixa.gov.br/sistema/detalhe-imovel.asp?hdnimovel={item.caixa_id}"
    auth_check = verify_auction_authenticity(auction_url=url)

    title_parts = [p for p in [item.property_type or "Imóvel Caixa", item.neighborhood, f"{item.city}/{item.uf}"] if p]
    lot = AuctionLot(
        organization_id=ctx.organization.id,
        created_by_user_id=ctx.user.id,
        source_type="caixa",
        asset_type="imovel",
        caixa_item_id=item.id,
        title=" — ".join(title_parts)[:255],
        uf=item.uf,
        city=item.city,
        auction_url=url,
        domain_trust_status=auth_check.status,
        domain_trust_details=auth_check.to_dict(),
        collected_at=item.collected_at,
    )
    db.add(lot)
    await db.commit()
    await db.refresh(lot)

    return {
        "lot_id": lot.id,
        "title": lot.title,
        "source_type": lot.source_type,
        "collected_at": lot.collected_at.isoformat() if lot.collected_at else None,
        "domain_trust_status": lot.domain_trust_status,
        "next_step": "Anexe o PDF do edital (e a matrícula, se disponível) em POST /api/v1/lots/{lot_id}/documents.",
    }
