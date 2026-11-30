"""Clientes paralelos de dupla leitura independente (Google Gemini + OpenAI) + tracking de tokens."""

import asyncio
import re
from dataclasses import dataclass
from decimal import Decimal

from google import genai
from google.genai import types as genai_types
from openai import AsyncOpenAI

from app.core.config import get_settings
from app.pipeline.pdf_parser import ExtractedPage, extract_cnj_numbers
from app.pipeline.prompts import SYSTEM_PROMPT_VERIFIABLE_EXTRACTION, build_document_prompt
from app.pipeline.schemas import DocumentExtractionPayload, FindingClaim

# Tabela de referência aproximada (USD por 1M tokens) — atualizável conforme preços vigentes
MODEL_PRICING_PER_1M: dict[str, tuple[Decimal, Decimal]] = {
    # model_prefix: (input_usd_per_1m, output_usd_per_1m)
    "gemini-2.5-flash": (Decimal("0.15"), Decimal("0.60")),
    "gemini-2.5-pro": (Decimal("1.25"), Decimal("10.00")),
    "gpt-4.1-mini": (Decimal("0.40"), Decimal("1.60")),
    "gpt-4.1": (Decimal("2.00"), Decimal("8.00")),
    "gpt-4o-mini": (Decimal("0.15"), Decimal("0.60")),
}


def estimate_cost_usd(model_name: str, input_tokens: int, output_tokens: int) -> Decimal:
    for prefix, (in_rate, out_rate) in MODEL_PRICING_PER_1M.items():
        if model_name.startswith(prefix):
            in_cost = (Decimal(input_tokens) / Decimal("1000000")) * in_rate
            out_cost = (Decimal(output_tokens) / Decimal("1000000")) * out_rate
            return (in_cost + out_cost).quantize(Decimal("0.000001"))
    return Decimal("0.000000")


@dataclass(frozen=True)
class ModelReadResult:
    provider: str  # gemini | openai | heuristic_demo
    model_name: str
    payload: DocumentExtractionPayload | None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal("0.000000")
    error: str | None = None


async def read_with_gemini(
    *,
    doc_type: str,
    filename: str,
    pages: list[ExtractedPage],
) -> ModelReadResult:
    settings = get_settings()
    model_name = settings.gemini_model
    if not settings.gemini_api_key:
        return ModelReadResult(
            provider="gemini",
            model_name=model_name,
            payload=None,
            error="GEMINI_API_KEY não configurada.",
        )

    user_prompt = build_document_prompt(doc_type=doc_type, filename=filename, pages=pages)

    def _sync_call() -> ModelReadResult:
        client = genai.Client(api_key=settings.gemini_api_key)
        response = client.models.generate_content(
            model=model_name,
            contents=user_prompt,
            config=genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT_VERIFIABLE_EXTRACTION,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=DocumentExtractionPayload,
            ),
        )
        raw_text = response.text or "{}"
        payload = DocumentExtractionPayload.model_validate_json(raw_text)
        usage = getattr(response, "usage_metadata", None)
        in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        return ModelReadResult(
            provider="gemini",
            model_name=model_name,
            payload=payload,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=estimate_cost_usd(model_name, in_tok, out_tok),
        )

    try:
        return await asyncio.to_thread(_sync_call)
    except Exception as exc:  # noqa: BLE001
        return ModelReadResult(
            provider="gemini",
            model_name=model_name,
            payload=None,
            error=f"Falha na chamada Gemini: {exc}",
        )


async def read_with_openai(
    *,
    doc_type: str,
    filename: str,
    pages: list[ExtractedPage],
) -> ModelReadResult:
    settings = get_settings()
    model_name = settings.openai_model
    if not settings.openai_api_key:
        return ModelReadResult(
            provider="openai",
            model_name=model_name,
            payload=None,
            error="OPENAI_API_KEY não configurada.",
        )

    user_prompt = build_document_prompt(doc_type=doc_type, filename=filename, pages=pages)

    try:
        client = AsyncOpenAI(api_key=settings.openai_api_key)
        completion = await client.beta.chat.completions.parse(
            model=model_name,
            temperature=0.0,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT_VERIFIABLE_EXTRACTION},
                {"role": "user", "content": user_prompt},
            ],
            response_format=DocumentExtractionPayload,
        )
        parsed = completion.choices[0].message.parsed
        usage = completion.usage
        in_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        out_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        return ModelReadResult(
            provider="openai",
            model_name=model_name,
            payload=parsed,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=estimate_cost_usd(model_name, in_tok, out_tok),
        )
    except Exception as exc:  # noqa: BLE001
        return ModelReadResult(
            provider="openai",
            model_name=model_name,
            payload=None,
            error=f"Falha na chamada OpenAI: {exc}",
        )


def _find_literal_snippet(
    pages: list[ExtractedPage],
    pattern: re.Pattern[str],
) -> tuple[str, int] | None:
    for page in pages:
        match = pattern.search(page.text)
        if match:
            start = max(0, match.start() - 35)
            end = min(len(page.text), match.end() + 95)
            snippet = page.text[start:end].strip()
            return snippet, page.page_number
    return None


def heuristic_local_extract(pages: list[ExtractedPage]) -> ModelReadResult:
    """
    Extrator local baseado em regex estritamente citável para modo desenvolvimento/demo
    quando nenhuma chave de API (Gemini/OpenAI) está configurada.
    """
    payload = DocumentExtractionPayload()
    all_text = "\n".join(p.text for p in pages)
    payload.cnj_process_numbers = extract_cnj_numbers(all_text)

    def _set_if_match(
        field_name: str,
        value: str,
        regex_str: str,
        clause_hint: str | None = None,
    ) -> None:
        hit = _find_literal_snippet(pages, re.compile(regex_str, re.IGNORECASE))
        if hit:
            snippet, page_num = hit
            setattr(
                payload,
                field_name,
                FindingClaim(
                    value=value,
                    quote_exact=snippet,
                    page_number=page_num,
                    clause_ref=clause_hint,
                ),
            )

    _set_if_match("occupation_status", "ocupado", r"\b(im[oó]vel\s+ocupado|encontra-se\s+ocupado|ocupado\s+por\s+terceiros)\b")
    if payload.occupation_status.value == "nao_encontrado":
        _set_if_match("occupation_status", "desocupado", r"\b(im[oó]vel\s+desocupado|encontra-se\s+desocupado|livre\s+de\s+pessoas)\b")

    _set_if_match(
        "condo_debt_responsibility",
        "arrematante",
        r"(condom[ií]nio.{0,90}(responsabilidade\s+do\s+arrematante|cargo\s+do\s+arrematante|por\s+conta\s+do\s+comprador))",
    )
    if payload.condo_debt_responsibility.value == "nao_encontrado":
        _set_if_match(
            "condo_debt_responsibility",
            "vendedor_ou_limitado",
            r"(condom[ií]nio.{0,90}(limitad[oa]\s+a\s+10%|arcad[oa]s?\s+pela\s+caixa|quitad[oa]s?\s+pelo\s+vendedor))",
        )

    _set_if_match(
        "iptu_debt_responsibility",
        "arrematante",
        r"(iptu.{0,90}(responsabilidade\s+do\s+arrematante|cargo\s+do\s+arrematante|por\s+conta\s+do\s+comprador))",
    )
    if payload.iptu_debt_responsibility.value == "nao_encontrado":
        _set_if_match(
            "iptu_debt_responsibility",
            "vendedor_ou_subrogado",
            r"(iptu.{0,90}(sub-rogad[oa]|art\.?\s*130|quitad[oa]s?\s+pela\s+caixa))",
        )

    _set_if_match(
        "matricula_encumbrances",
        "usufruto_ou_gravame_grave",
        r"\b(usufruto\s+vital[ií]cio|cl[aá]usula\s+de\s+inalienabilidade|indisponibilidade\s+de\s+bens)\b",
    )
    if payload.matricula_encumbrances.value == "nao_encontrado":
        _set_if_match(
            "matricula_encumbrances",
            "penhora_ou_indisponibilidade",
            r"\b(penhora\s+registrada|auto\s+de\s+penhora|averba[cç][aã]o\s+de\s+penhora)\b",
        )

    _set_if_match("auction_modality", "alienacao_fiduciaria_9514", r"\b(9\.?514/97|aliena[cç][aã]o\s+fiduci[aá]ria)\b")
    _set_if_match("financing_allowed", "nao", r"(n[aã]o\s+admite\s+financiamento|vedado\s+o\s+financiamento|somente\s+[aà]\s+vista)")
    if payload.financing_allowed.value == "nao_encontrado":
        _set_if_match("financing_allowed", "sim", r"(admite\s+financiamento|permite\s+financiamento)")

    _set_if_match("fgts_allowed", "nao", r"(n[aã]o\s+permite\s+(?:uso\s+de\s+)?fgts|vedado\s+o\s+uso\s+de\s+fgts)")
    if payload.fgts_allowed.value == "nao_encontrado":
        _set_if_match("fgts_allowed", "sim", r"(permite\s+(?:uso\s+de\s+|utiliza[cç][aã]o\s+do\s+)?fgts)")

    comm_hit = _find_literal_snippet(pages, re.compile(r"comiss[aã]o.{0,45}(\d+(?:[.,]\d+)?)\s*%", re.IGNORECASE))
    if comm_hit:
        snippet, page_num = comm_hit
        pct_match = re.search(r"(\d+(?:[.,]\d+)?)\s*%", snippet)
        if pct_match:
            payload.auctioneer_commission_pct = FindingClaim(
                value=pct_match.group(1).replace(",", "."),
                quote_exact=snippet,
                page_number=page_num,
            )

    return ModelReadResult(
        provider="heuristic_demo",
        model_name="regex-local-fallback",
        payload=payload,
        input_tokens=0,
        output_tokens=0,
        cost_usd=Decimal("0.000000"),
    )


async def run_dual_independent_reading(
    *,
    doc_type: str,
    filename: str,
    pages: list[ExtractedPage],
) -> tuple[ModelReadResult, ModelReadResult, str]:
    """
    Executa leitura dupla independente (Gemini + OpenAI) em paralelo.
    Retorna (result_a, result_b, dual_read_mode).
    """
    settings = get_settings()
    has_gemini = bool(settings.gemini_api_key)
    has_openai = bool(settings.openai_api_key)

    if not has_gemini and not has_openai:
        demo_res = heuristic_local_extract(pages)
        return demo_res, demo_res, "heuristic_demo"

    res_a, res_b = await asyncio.gather(
        read_with_gemini(doc_type=doc_type, filename=filename, pages=pages),
        read_with_openai(doc_type=doc_type, filename=filename, pages=pages),
    )

    if res_a.payload is not None and res_b.payload is not None:
        return res_a, res_b, "dual"
    if res_a.payload is not None or res_b.payload is not None:
        return res_a, res_b, "single_degraded"
    return res_a, res_b, "failed"
