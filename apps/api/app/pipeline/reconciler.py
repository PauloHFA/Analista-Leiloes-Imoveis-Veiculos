"""Reconciliador de dupla leitura (Gemini vs. OpenAI) + gerador do painel 'O que não sabemos'."""

from dataclasses import dataclass
from typing import Any

from app.pipeline.citation_verifier import CitationVerificationResult, verify_citation
from app.pipeline.llm_clients import ModelReadResult
from app.pipeline.pdf_parser import ExtractedPage
from app.pipeline.schemas import FIELD_METADATA, NOT_FOUND_VALUE, FindingClaim


@dataclass(frozen=True)
class ReconciledFinding:
    category: str
    field_key: str
    label: str
    normalized_value: str
    verification_status: str  # VERIFIED | VERIFIED_OCR | CONFLICT_NEEDS_REVIEW | UNVERIFIED | NOT_FOUND
    quote_exact: str | None
    page_number: int | None
    clause_ref: str | None
    char_start: int | None
    char_end: int | None
    match_score: int
    model_a_payload: dict[str, Any] | None
    model_b_payload: dict[str, Any] | None


@dataclass(frozen=True)
class MissingInfoDraft:
    severity: str  # high | medium | low
    code: str
    title: str
    description: str
    recommended_action: str


def _serialize_model_claim(
    model_name: str,
    claim: FindingClaim | None,
    ver: CitationVerificationResult | None,
) -> dict[str, Any] | None:
    if claim is None:
        return None
    return {
        "model": model_name,
        "value": claim.value,
        "quote_exact": claim.quote_exact,
        "page_number": ver.verified_page_number if ver and ver.verified_page_number else claim.page_number,
        "clause_ref": claim.clause_ref,
        "citation_status": ver.status if ver else "NOT_RUN",
        "match_score": ver.match_score if ver else 0,
    }


def _norm_val(v: str | None) -> str:
    return (v or NOT_FOUND_VALUE).strip().lower()


def _is_verified_status(status: str) -> bool:
    return status in ("VERIFIED", "VERIFIED_OCR")


def reconcile_dual_readings(
    *,
    result_a: ModelReadResult,
    result_b: ModelReadResult,
    dual_read_mode: str,
    pages: list[ExtractedPage],
    doc_ocr_used: bool = False,
    has_matricula_doc: bool = False,
    low_text_pages: list[int] | None = None,
) -> tuple[list[ReconciledFinding], list[MissingInfoDraft]]:
    """
    Reconcilia duas leituras independentes após validar deterministicamente TODAS as citações.
    """
    findings: list[ReconciledFinding] = []
    missing_items: list[MissingInfoDraft] = []

    if not has_matricula_doc:
        missing_items.append(
            MissingInfoDraft(
                severity="high",
                code="MATRICULA_MISSING",
                title="Matrícula do imóvel não enviada",
                description=(
                    "A análise foi feita sem a matrícula atualizada do Cartório de Registro de Imóveis. "
                    "Ônus reais como penhoras, hipotecas, usufruto ou outra alienação fiduciária podem não constar no edital."
                ),
                recommended_action="Obtenha a certidão atualizada de matrícula no cartório ou portal ONR/Registradores e anexe o PDF ao lote.",
            )
        )

    if low_text_pages:
        pages_str = ", ".join(str(p) for p in low_text_pages[:12])
        missing_items.append(
            MissingInfoDraft(
                severity="high",
                code="LOW_TEXT_SCANNED_PAGES",
                title="Páginas possivelmente escaneadas ou ilegíveis",
                description=(
                    f"As páginas [{pages_str}] apresentaram baixíssima densidade de texto selecionável. "
                    "Cláusulas ou averbações nessas páginas podem não ter sido lidas completamente."
                ),
                recommended_action="Inspecione manualmente as páginas listadas no PDF original ou envie uma versão com OCR nítido.",
            )
        )

    if dual_read_mode == "single_degraded":
        failed_provider = result_a.provider if result_a.payload is None else result_b.provider
        missing_items.append(
            MissingInfoDraft(
                severity="medium",
                code="SINGLE_MODEL_DEGRADED",
                title="Leitura dupla degradada para modelo único",
                description=(
                    f"O provedor '{failed_provider}' falhou durante a análise. "
                    "O relatório foi gerado com apenas 1 leitura, sem conferência cruzada entre modelos."
                ),
                recommended_action="Reexecute a análise ou revise manualmente os pontos críticos no edital.",
            )
        )
    elif dual_read_mode == "heuristic_demo":
        missing_items.append(
            MissingInfoDraft(
                severity="high",
                code="DEMO_HEURISTIC_MODE",
                title="Modo demonstração local (sem chaves Gemini/OpenAI)",
                description=(
                    "Nenhuma chave de API de LLM foi configurada. A extração utilizou apenas regras locais "
                    "de regex citáveis, com cobertura reduzida em relação à dupla leitura por IA."
                ),
                recommended_action="Configure GEMINI_API_KEY e OPENAI_API_KEY no arquivo .env para ativar a dupla leitura completa.",
            )
        )

    payload_a = result_a.payload
    payload_b = result_b.payload

    for field_key, (category, label, is_critical) in FIELD_METADATA.items():
        claim_a: FindingClaim | None = getattr(payload_a, field_key, None) if payload_a else None
        claim_b: FindingClaim | None = getattr(payload_b, field_key, None) if payload_b else None

        ver_a = verify_citation(claim_a, pages, doc_ocr_used=doc_ocr_used) if claim_a else None
        ver_b = verify_citation(claim_b, pages, doc_ocr_used=doc_ocr_used) if claim_b else None

        val_a = _norm_val(claim_a.value if claim_a else None)
        val_b = _norm_val(claim_b.value if claim_b else None)

        ser_a = _serialize_model_claim(result_a.model_name, claim_a, ver_a)
        ser_b = _serialize_model_claim(result_b.model_name, claim_b, ver_b)

        # Caso 1: ambos não encontraram
        if val_a == NOT_FOUND_VALUE and val_b == NOT_FOUND_VALUE:
            findings.append(
                ReconciledFinding(
                    category=category,
                    field_key=field_key,
                    label=label,
                    normalized_value=NOT_FOUND_VALUE,
                    verification_status="NOT_FOUND",
                    quote_exact=None,
                    page_number=None,
                    clause_ref=None,
                    char_start=None,
                    char_end=None,
                    match_score=0,
                    model_a_payload=ser_a,
                    model_b_payload=ser_b,
                )
            )
            if is_critical:
                missing_items.append(
                    MissingInfoDraft(
                        severity="medium" if field_key != "occupation_status" else "high",
                        code=f"NOT_FOUND_{field_key.upper()}",
                        title=f"{label}: não informado nos documentos",
                        description="Nenhum trecho literal confiável foi encontrado nos PDFs enviados.",
                        recommended_action=f"Verifique '{label}' diretamente no edital completo, matrícula ou com o leiloeiro.",
                    )
                )
            continue

        # Caso 2: apenas 1 modelo respondeu (modo degradado ou demo)
        if payload_a is None or payload_b is None or dual_read_mode == "heuristic_demo":
            active_claim = claim_a if payload_a is not None else claim_b
            active_ver = ver_a if payload_a is not None else ver_b
            active_val = _norm_val(active_claim.value if active_claim else None)
            status = active_ver.status if active_ver else "UNVERIFIED"
            findings.append(
                ReconciledFinding(
                    category=category,
                    field_key=field_key,
                    label=label,
                    normalized_value=active_val if _is_verified_status(status) else NOT_FOUND_VALUE,
                    verification_status=status,
                    quote_exact=active_ver.matched_quote if active_ver and _is_verified_status(status) else (active_claim.quote_exact if active_claim else None),
                    page_number=active_ver.verified_page_number if active_ver else None,
                    clause_ref=active_claim.clause_ref if active_claim else None,
                    char_start=active_ver.char_start if active_ver else None,
                    char_end=active_ver.char_end if active_ver else None,
                    match_score=active_ver.match_score if active_ver else 0,
                    model_a_payload=ser_a,
                    model_b_payload=ser_b,
                )
            )
            if status == "UNVERIFIED":
                missing_items.append(
                    MissingInfoDraft(
                        severity="high",
                        code=f"UNVERIFIED_{field_key.upper()}",
                        title=f"Citação não confirmada para: {label}",
                        description="O modelo apontou um valor, mas o verificador de código não encontrou o trecho literal no PDF.",
                        recommended_action="Desconsidere a inferência da IA e confira a cláusula manualmente no documento original.",
                    )
                )
            continue

        # Caso 3: Dupla leitura real — ambos concordam no valor
        if val_a == val_b:
            best_claim, best_ver = (claim_a, ver_a)
            if ver_a and ver_b and not _is_verified_status(ver_a.status) and _is_verified_status(ver_b.status):
                best_claim, best_ver = (claim_b, ver_b)

            status = best_ver.status if best_ver else "UNVERIFIED"
            findings.append(
                ReconciledFinding(
                    category=category,
                    field_key=field_key,
                    label=label,
                    normalized_value=val_a if _is_verified_status(status) else NOT_FOUND_VALUE,
                    verification_status=status,
                    quote_exact=best_ver.matched_quote if best_ver and _is_verified_status(status) else (best_claim.quote_exact if best_claim else None),
                    page_number=best_ver.verified_page_number if best_ver else None,
                    clause_ref=best_claim.clause_ref if best_claim else None,
                    char_start=best_ver.char_start if best_ver else None,
                    char_end=best_ver.char_end if best_ver else None,
                    match_score=best_ver.match_score if best_ver else 0,
                    model_a_payload=ser_a,
                    model_b_payload=ser_b,
                )
            )
            if status == "UNVERIFIED":
                missing_items.append(
                    MissingInfoDraft(
                        severity="high",
                        code=f"UNVERIFIED_{field_key.upper()}",
                        title=f"Citação não confirmada para: {label}",
                        description="Os modelos responderam um valor sem citação literal verificável no PDF. O campo foi bloqueado por segurança.",
                        recommended_action="Confira o documento original manualmente antes de precificar o lance.",
                    )
                )
            continue

        # Caso 4: Divergência entre os dois modelos -> SEMPRE gera alerta de revisão humana!
        chosen_claim, chosen_ver = (claim_a, ver_a)
        if ver_b and _is_verified_status(ver_b.status) and not (ver_a and _is_verified_status(ver_a.status)):
            chosen_claim, chosen_ver = (claim_b, ver_b)

        findings.append(
            ReconciledFinding(
                category=category,
                field_key=field_key,
                label=label,
                normalized_value=f"divergencia ({val_a} vs {val_b})",
                verification_status="CONFLICT_NEEDS_REVIEW",
                quote_exact=chosen_ver.matched_quote if chosen_ver and chosen_ver.matched_quote else (chosen_claim.quote_exact if chosen_claim else None),
                page_number=chosen_ver.verified_page_number if chosen_ver else None,
                clause_ref=chosen_claim.clause_ref if chosen_claim else None,
                char_start=chosen_ver.char_start if chosen_ver else None,
                char_end=chosen_ver.char_end if chosen_ver else None,
                match_score=chosen_ver.match_score if chosen_ver else 0,
                model_a_payload=ser_a,
                model_b_payload=ser_b,
            )
        )
        missing_items.append(
            MissingInfoDraft(
                severity="high",
                code=f"CONFLICT_{field_key.upper()}",
                title=f"Divergência entre IAs em: {label}",
                description=(
                    f"Leitura A ({result_a.model_name}) extraiu '{val_a}', enquanto "
                    f"Leitura B ({result_b.model_name}) extraiu '{val_b}'."
                ),
                recommended_action="Compare as duas citações destacadas no relatório e valide diretamente no PDF.",
            )
        )

    return findings, missing_items
