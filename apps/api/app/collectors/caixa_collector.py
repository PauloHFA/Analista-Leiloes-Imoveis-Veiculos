"""Coletor oficial de imóveis da Caixa (CSV público por UF)."""

import csv
import io
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import CaixaCatalogItem

CAIXA_CSV_URL_TEMPLATE = (
    "https://venda-imoveis.caixa.gov.br/listaweb/Lista_imoveis_{uf}.csv"
)

VALID_UFS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
    "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
    "SP", "SE", "TO",
}


@dataclass(frozen=True)
class CaixaParsedRow:
    caixa_id: str
    uf: str
    city: str
    neighborhood: str | None
    address: str | None
    property_type: str | None
    description: str | None
    appraisal_value: Decimal | None
    min_bid: Decimal | None
    discount_pct: Decimal | None
    modality: str | None
    source_url: str | None


def parse_brl_decimal(raw: str | None) -> Decimal | None:
    if not raw:
        return None
    cleaned = re.sub(r"[^\d,.-]", "", raw.strip())
    if not cleaned:
        return None
    if "," in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _decode_caixa_bytes(raw_bytes: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("latin-1", errors="replace")


def _normalize_header(h: str) -> str:
    return (
        h.strip()
        .lower()
        .replace("°", "")
        .replace("º", "")
        .replace("á", "a")
        .replace("à", "a")
        .replace("ã", "a")
        .replace("é", "e")
        .replace("ê", "e")
        .replace("í", "i")
        .replace("ó", "o")
        .replace("ô", "o")
        .replace("õ", "o")
        .replace("ú", "u")
        .replace("ç", "c")
    )


def parse_caixa_csv(raw_bytes: bytes, default_uf: str = "SP") -> list[CaixaParsedRow]:
    """Faz parse tolerante do CSV oficial da Caixa (cabeçalhos variáveis e linhas de título)."""
    text = _decode_caixa_bytes(raw_bytes)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []

    header_idx = 0
    for idx, ln in enumerate(lines[:10]):
        norm = _normalize_header(ln)
        if ";" in ln and ("imovel" in norm or "cidade" in norm or "preco" in norm):
            header_idx = idx
            break

    csv_body = "\n".join(lines[header_idx:])
    reader = csv.reader(io.StringIO(csv_body), delimiter=";")
    raw_headers = next(reader, [])
    headers = [_normalize_header(h) for h in raw_headers]

    def _get(row: list[str], *candidates: str) -> str:
        for cand in candidates:
            for i, h in enumerate(headers):
                if cand in h and i < len(row):
                    val = row[i].strip()
                    if val:
                        return val
        return ""

    parsed: list[CaixaParsedRow] = []
    seen_ids: set[str] = set()

    for row in reader:
        if not row or len(row) < 4:
            continue
        caixa_id = _get(row, "n do imovel", "numero do imovel", "codigo", "imovel")
        caixa_id = re.sub(r"\D", "", caixa_id) or caixa_id.strip()
        if not caixa_id or caixa_id in seen_ids:
            continue
        seen_ids.add(caixa_id)

        uf = (_get(row, "uf") or default_uf).upper()[:2]
        city = _get(row, "cidade", "municipio") or "Não informada"
        neighborhood = _get(row, "bairro") or None
        address = _get(row, "endereco") or None
        description = _get(row, "descricao") or None
        modality = _get(row, "modalidade") or None
        source_url = _get(row, "link", "url") or None

        min_bid = parse_brl_decimal(_get(row, "preco", "valor de venda", "lance"))
        appraisal = parse_brl_decimal(_get(row, "valor de avaliacao", "avaliacao"))
        discount = parse_brl_decimal(_get(row, "desconto"))
        if discount is None and appraisal and min_bid and appraisal > 0:
            discount = (((appraisal - min_bid) / appraisal) * Decimal("100")).quantize(
                Decimal("0.01")
            )

        prop_type = None
        if description:
            first_token = description.split(",")[0].strip()
            prop_type = first_token[:80] if first_token else None

        parsed.append(
            CaixaParsedRow(
                caixa_id=caixa_id,
                uf=uf,
                city=city,
                neighborhood=neighborhood,
                address=address,
                property_type=prop_type,
                description=description,
                appraisal_value=appraisal,
                min_bid=min_bid,
                discount_pct=discount,
                modality=modality,
                source_url=source_url,
            )
        )
    return parsed


async def fetch_caixa_csv_bytes(uf: str) -> bytes:
    uf_clean = uf.upper().strip()
    if uf_clean not in VALID_UFS:
        raise ValueError(f"UF inválida: {uf}")

    settings = get_settings()
    url = CAIXA_CSV_URL_TEMPLATE.format(uf=uf_clean)
    headers = {
        "User-Agent": settings.caixa_user_agent,
        "Accept": "text/csv,text/plain,*/*",
    }
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        resp = await client.get(url, headers=headers)
        resp.raise_for_status()
        return resp.content


async def sync_caixa_catalog_from_csv(
    db: AsyncSession,
    *,
    uf: str,
    csv_bytes: bytes,
) -> dict[str, int | str]:
    """Sincroniza o catálogo Caixa para uma UF, preservando timestamp e marcando removidos."""
    uf_clean = uf.upper().strip()
    rows = parse_caixa_csv(csv_bytes, default_uf=uf_clean)
    collected_at = datetime.now(timezone.utc)

    existing_stmt = select(CaixaCatalogItem).where(CaixaCatalogItem.uf == uf_clean)
    existing_items = {
        item.caixa_id: item for item in (await db.execute(existing_stmt)).scalars().all()
    }

    inserted = 0
    updated = 0
    seen_ids: set[str] = set()

    for row in rows:
        seen_ids.add(row.caixa_id)
        current = existing_items.get(row.caixa_id)
        if current is None:
            db.add(
                CaixaCatalogItem(
                    caixa_id=row.caixa_id,
                    uf=row.uf,
                    city=row.city,
                    neighborhood=row.neighborhood,
                    address=row.address,
                    property_type=row.property_type,
                    description=row.description,
                    appraisal_value=row.appraisal_value,
                    min_bid=row.min_bid,
                    discount_pct=row.discount_pct,
                    modality=row.modality,
                    source_url=row.source_url,
                    collected_at=collected_at,
                    is_active=True,
                )
            )
            inserted += 1
        else:
            current.city = row.city
            current.neighborhood = row.neighborhood
            current.address = row.address
            current.property_type = row.property_type
            current.description = row.description
            current.appraisal_value = row.appraisal_value
            current.min_bid = row.min_bid
            current.discount_pct = row.discount_pct
            current.modality = row.modality
            current.source_url = row.source_url
            current.collected_at = collected_at
            current.is_active = True
            updated += 1

    # Marca como inativos os imóveis que saíram da lista oficial (evita dados desatualizados)
    deactivated = 0
    if seen_ids:
        inactive_ids = [cid for cid, item in existing_items.items() if cid not in seen_ids and item.is_active]
        if inactive_ids:
            await db.execute(
                update(CaixaCatalogItem)
                .where(CaixaCatalogItem.caixa_id.in_(inactive_ids))
                .values(is_active=False)
            )
            deactivated = len(inactive_ids)

    await db.commit()
    return {
        "uf": uf_clean,
        "total_parsed": len(rows),
        "inserted": inserted,
        "updated": updated,
        "deactivated": deactivated,
        "collected_at": collected_at.isoformat(),
    }
