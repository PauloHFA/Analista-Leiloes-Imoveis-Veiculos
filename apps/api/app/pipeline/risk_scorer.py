"""Nota de risco 100% determinística e explicável (baseada em achados verificados e lacunas)."""

from typing import Any

from app.pipeline.reconciler import MissingInfoDraft, ReconciledFinding


def compute_explainable_risk_score(
    *,
    findings: list[ReconciledFinding],
    missing_items: list[MissingInfoDraft],
    domain_trust_status: str,
    judicial_processes_count: int = 0,
) -> tuple[int, str, list[dict[str, Any]]]:
    """
    Retorna (score_0_a_100, risk_level, breakdown_explicavel).
    Cada ponto é auditável e vinculado a um risco verificado ou lacuna explícita.
    """
    score = 0
    breakdown: list[dict[str, Any]] = []

    def _add(points: int, reason: str, code: str) -> None:
        nonlocal score
        score += points
        breakdown.append({"code": code, "points": points, "reason": reason})

    if domain_trust_status == "suspicious":
        _add(45, "Domínio do leilão sinalizado como suspeito ou fora da lista oficial", "DOMAIN_SUSPICIOUS")
    elif domain_trust_status == "unverified":
        _add(10, "Domínio do leilão não consta na allowlist de portais oficiais verificados", "DOMAIN_UNVERIFIED")

    by_key = {f.field_key: f for f in findings}

    occ = by_key.get("occupation_status")
    if occ and occ.verification_status in ("VERIFIED", "VERIFIED_OCR") and occ.normalized_value == "ocupado":
        _add(20, "Imóvel ocupado (risco de ação de imissão na posse e prazo incerto)", "OCCUPIED")

    enc = by_key.get("matricula_encumbrances")
    if enc and enc.verification_status in ("VERIFIED", "VERIFIED_OCR"):
        if enc.normalized_value == "usufruto_ou_gravame_grave":
            _add(35, "Gravame grave na matrícula (usufruto/inalienabilidade/indisponibilidade)", "GRAVAME_GRAVE")
        elif enc.normalized_value == "penhora_ou_indisponibilidade":
            _add(20, "Penhora ou indisponibilidade registrada na matrícula", "PENHORA")
        elif enc.normalized_value == "hipoteca_ou_alienacao":
            _add(15, "Hipoteca ou alienação fiduciária em outro contrato", "HIPOTECA")

    condo = by_key.get("condo_debt_responsibility")
    if condo and condo.verification_status in ("VERIFIED", "VERIFIED_OCR") and condo.normalized_value == "arrematante":
        _add(15, "Dívidas de condomínio transferidas ao arrematante", "CONDO_BUYER")

    iptu = by_key.get("iptu_debt_responsibility")
    if iptu and iptu.verification_status in ("VERIFIED", "VERIFIED_OCR") and iptu.normalized_value == "arrematante":
        _add(12, "Dívidas de IPTU/tributos atribuídas ao arrematante", "IPTU_BUYER")

    conflicts = [f for f in findings if f.verification_status == "CONFLICT_NEEDS_REVIEW"]
    if conflicts:
        pts = min(20, len(conflicts) * 10)
        _add(
            pts,
            f"{len(conflicts)} campo(s) com divergência entre Gemini e OpenAI exigindo revisão humana",
            "LLM_CONFLICT",
        )

    unverified = [f for f in findings if f.verification_status == "UNVERIFIED"]
    if unverified:
        pts = min(20, len(unverified) * 10)
        _add(
            pts,
            f"{len(unverified)} afirmação(ões) bloqueada(s) por falta de citação literal confirmada",
            "UNVERIFIED_CITATIONS",
        )

    has_missing_matricula = any(m.code == "MATRICULA_MISSING" for m in missing_items)
    if has_missing_matricula:
        _add(25, "Matrícula atualizada ausente — ônus ocultos não auditados", "MATRICULA_MISSING")

    if judicial_processes_count > 0:
        _add(
            min(15, judicial_processes_count * 5),
            f"{judicial_processes_count} processo(s) judicial(is) associado(s) identificado(s) nos documentos",
            "JUDICIAL_PROCESSES",
        )

    capped = min(100, score)
    if capped >= 70:
        level = "critico"
    elif capped >= 45:
        level = "alto"
    elif capped >= 20:
        level = "moderado"
    else:
        level = "baixo"

    return capped, level, breakdown
