"""Cliente da API pública DataJud (CNJ) para consulta de metadados processuais."""

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import get_settings

DATAJUD_BASE_URL = "https://api-publica.datajud.cnj.jus.br"

# Mapeamento (J, TR) do padrão CNJ NNNNNNN-DD.AAAA.J.TR.OOOO para o índice DataJud
TJ_ALIASES: dict[str, str] = {
    "01": "tjac", "02": "tjal", "03": "tjap", "04": "tjam", "05": "tjba",
    "06": "tjce", "07": "tjdft", "08": "tjes", "09": "tjgo", "10": "tjma",
    "11": "tjmt", "12": "tjms", "13": "tjmg", "14": "tjpa", "15": "tjpb",
    "16": "tjpr", "17": "tjpe", "18": "tjpi", "19": "tjrj", "20": "tjrn",
    "21": "tjrs", "22": "tjro", "23": "tjrr", "24": "tjsc", "25": "tjse",
    "26": "tjsp", "27": "tjto",
}

TRF_ALIASES: dict[str, str] = {
    "01": "trf1", "02": "trf2", "03": "trf3", "04": "trf4", "05": "trf5", "06": "trf6",
}


@dataclass(frozen=True)
class DataJudResult:
    cnj_number: str
    tribunal: str | None
    status: str  # found | not_found_or_sealed | key_missing | error
    classe: str | None
    assuntos: list[str]
    orgao_julgador: str | None
    filing_date: str | None
    movements: list[dict[str, Any]]
    source_note: str
    checked_at: datetime


def resolve_datajud_alias(cnj_number: str) -> str | None:
    """Resolve o alias do tribunal DataJud a partir do número CNJ."""
    digits = re.sub(r"\D", "", cnj_number)
    if len(digits) != 20:
        return None
    j_code = digits[13]
    tr_code = digits[14:16]

    if j_code == "8":
        return TJ_ALIASES.get(tr_code)
    if j_code == "4":
        return TRF_ALIASES.get(tr_code)
    if j_code == "5":
        tr_int = int(tr_code)
        if 1 <= tr_int <= 24:
            return f"trt{tr_int}"
    return None


async def query_datajud_process(cnj_number: str) -> DataJudResult:
    """Consulta metadados públicos de um processo via API DataJud (CNJ)."""
    now = datetime.now(timezone.utc)
    alias = resolve_datajud_alias(cnj_number)
    digits = re.sub(r"\D", "", cnj_number)
    settings = get_settings()

    if not alias:
        return DataJudResult(
            cnj_number=cnj_number,
            tribunal=None,
            status="error",
            classe=None,
            assuntos=[],
            orgao_julgador=None,
            filing_date=None,
            movements=[],
            source_note="Número CNJ com segmento/tribunal não mapeado na API pública do DataJud.",
            checked_at=now,
        )

    if not settings.datajud_api_key:
        return DataJudResult(
            cnj_number=cnj_number,
            tribunal=alias.upper(),
            status="key_missing",
            classe=None,
            assuntos=[],
            orgao_julgador=None,
            filing_date=None,
            movements=[],
            source_note=(
                "DATAJUD_API_KEY não configurada. Consulte a chave pública vigente em "
                "datajud-wiki.cnj.jus.br e configure no .env."
            ),
            checked_at=now,
        )

    url = f"{DATAJUD_BASE_URL}/api_publica_{alias}/_search"
    headers = {
        "Authorization": f"APIKey {settings.datajud_api_key}",
        "Content-Type": "application/json",
    }
    body = {"query": {"match": {"numeroProcesso": digits}}, "size": 1}

    try:
        async with httpx.AsyncClient(timeout=settings.datajud_timeout_seconds) as client:
            resp = await client.post(url, headers=headers, json=body)
            if resp.status_code in (401, 403):
                return DataJudResult(
                    cnj_number=cnj_number,
                    tribunal=alias.upper(),
                    status="error",
                    classe=None,
                    assuntos=[],
                    orgao_julgador=None,
                    filing_date=None,
                    movements=[],
                    source_note=(
                        "Chave pública do DataJud rejeitada (401/403). O CNJ pode rotacionar "
                        "a chave pública periodicamente — atualize DATAJUD_API_KEY."
                    ),
                    checked_at=now,
                )
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:  # noqa: BLE001
        return DataJudResult(
            cnj_number=cnj_number,
            tribunal=alias.upper(),
            status="error",
            classe=None,
            assuntos=[],
            orgao_julgador=None,
            filing_date=None,
            movements=[],
            source_note=f"Erro ao consultar DataJud ({alias.upper()}): {exc}",
            checked_at=now,
        )

    hits = data.get("hits", {}).get("hits", [])
    if not hits:
        return DataJudResult(
            cnj_number=cnj_number,
            tribunal=alias.upper(),
            status="not_found_or_sealed",
            classe=None,
            assuntos=[],
            orgao_julgador=None,
            filing_date=None,
            movements=[],
            source_note=(
                "Processo não localizado no índice público do DataJud. Pode estar em segredo "
                "de justiça, recém-distribuído ou fora da cobertura atual do CNJ."
            ),
            checked_at=now,
        )

    src = hits[0].get("_source", {})
    classe = (src.get("classe") or {}).get("nome")
    assuntos = [a.get("nome") for a in (src.get("assuntos") or []) if a.get("nome")]
    orgao = (src.get("orgaoJulgador") or {}).get("nome")
    filing_date = src.get("dataAjuizamento")

    raw_movs = src.get("movimentos") or []
    sorted_movs = sorted(
        raw_movs,
        key=lambda m: m.get("dataHora") or "",
        reverse=True,
    )[:10]
    movements = [
        {
            "data_hora": m.get("dataHora"),
            "nome": m.get("nome"),
            "codigo": m.get("codigo"),
        }
        for m in sorted_movs
    ]

    return DataJudResult(
        cnj_number=cnj_number,
        tribunal=alias.upper(),
        status="found",
        classe=classe,
        assuntos=assuntos,
        orgao_julgador=orgao,
        filing_date=filing_date,
        movements=movements,
        source_note=(
            "Metadados públicos via API DataJud (CNJ). A API fornece apenas metadados e "
            "movimentações — nunca o teor integral das peças processuais."
        ),
        checked_at=now,
    )
