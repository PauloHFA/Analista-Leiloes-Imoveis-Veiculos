"""Verificador determinístico de citações literais no texto do PDF."""

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from app.pipeline.pdf_parser import ExtractedPage
from app.pipeline.schemas import NOT_FOUND_VALUE, FindingClaim

OCR_FUZZY_THRESHOLD = 92
MIN_QUOTE_LENGTH = 10


@dataclass(frozen=True)
class CitationVerificationResult:
    status: str  # VERIFIED | VERIFIED_OCR | UNVERIFIED | NOT_FOUND
    verified_page_number: int | None
    matched_quote: str | None
    char_start: int | None
    char_end: int | None
    match_score: int


def _normalize_with_map(text: str) -> tuple[str, list[int]]:
    """
    Normaliza whitespace, quebras hifenizadas de PDF e aspas tipográficas,
    retornando (texto_normalizado, mapa_indice_normalizado_para_original).
    """
    out_chars: list[str] = []
    index_map: list[int] = []
    n = len(text)
    i = 0
    last_was_space = True

    replacements = {
        "\u201c": '"',
        "\u201d": '"',
        "\u2018": "'",
        "\u2019": "'",
        "\u2013": "-",
        "\u2014": "-",
        "\u00a0": " ",
    }

    while i < n:
        ch = text[i]
        # Junta quebra de palavra hifenizada típica de PDF ("arrema-\ntante" -> "arrematante")
        if ch == "-" and i + 1 < n and text[i + 1] in ("\n", "\r"):
            i += 2
            while i < n and text[i] in (" ", "\t", "\n", "\r"):
                i += 1
            continue

        ch = replacements.get(ch, ch)
        if ch.isspace():
            if not last_was_space:
                out_chars.append(" ")
                index_map.append(i)
                last_was_space = True
        else:
            out_chars.append(ch.lower())
            index_map.append(i)
            last_was_space = False
        i += 1

    if out_chars and out_chars[-1] == " ":
        out_chars.pop()
        index_map.pop()

    return "".join(out_chars), index_map


def _normalize_quote(quote: str) -> str:
    norm, _ = _normalize_with_map(quote)
    return re.sub(r"\s+", " ", norm).strip()


def _search_in_page(
    page: ExtractedPage,
    norm_quote: str,
    *,
    allow_ocr_fuzzy: bool,
) -> CitationVerificationResult | None:
    if not page.text:
        return None

    norm_page, idx_map = _normalize_with_map(page.text)
    if not norm_page:
        return None

    pos = norm_page.find(norm_quote)
    if pos != -1:
        end_pos = min(pos + len(norm_quote) - 1, len(idx_map) - 1)
        orig_start = idx_map[pos]
        orig_end = idx_map[end_pos] + 1
        return CitationVerificationResult(
            status="VERIFIED",
            verified_page_number=page.page_number,
            matched_quote=page.text[orig_start:orig_end],
            char_start=orig_start,
            char_end=orig_end,
            match_score=100,
        )

    if allow_ocr_fuzzy and len(norm_quote) >= MIN_QUOTE_LENGTH:
        alignment = fuzz.partial_ratio_alignment(norm_quote, norm_page)
        if alignment is not None and alignment.score >= OCR_FUZZY_THRESHOLD:
            dest_start = max(0, alignment.dest_start)
            dest_end = min(len(idx_map) - 1, max(dest_start, alignment.dest_end - 1))
            orig_start = idx_map[dest_start]
            orig_end = idx_map[dest_end] + 1
            return CitationVerificationResult(
                status="VERIFIED_OCR",
                verified_page_number=page.page_number,
                matched_quote=page.text[orig_start:orig_end],
                char_start=orig_start,
                char_end=orig_end,
                match_score=int(round(alignment.score)),
            )

    return None


def verify_citation(
    claim: FindingClaim,
    pages: list[ExtractedPage],
    *,
    doc_ocr_used: bool = False,
) -> CitationVerificationResult:
    """
    Confere de forma 100% determinística se a citação literal existe no documento.
    Se o trecho não existir de fato no texto extraído, retorna UNVERIFIED.
    """
    val = (claim.value or "").strip().lower()
    if not val or val == NOT_FOUND_VALUE:
        return CitationVerificationResult(
            status="NOT_FOUND",
            verified_page_number=None,
            matched_quote=None,
            char_start=None,
            char_end=None,
            match_score=0,
        )

    if not claim.quote_exact or len(claim.quote_exact.strip()) < MIN_QUOTE_LENGTH:
        return CitationVerificationResult(
            status="UNVERIFIED",
            verified_page_number=None,
            matched_quote=None,
            char_start=None,
            char_end=None,
            match_score=0,
        )

    norm_quote = _normalize_quote(claim.quote_exact)
    if len(norm_quote) < MIN_QUOTE_LENGTH:
        return CitationVerificationResult(
            status="UNVERIFIED",
            verified_page_number=None,
            matched_quote=None,
            char_start=None,
            char_end=None,
            match_score=0,
        )

    pages_by_num = {p.page_number: p for p in pages}
    candidate_order: list[ExtractedPage] = []

    if claim.page_number and claim.page_number in pages_by_num:
        candidate_order.append(pages_by_num[claim.page_number])
        for delta in (-1, 1):
            adj = claim.page_number + delta
            if adj in pages_by_num:
                candidate_order.append(pages_by_num[adj])

    seen_nums = {p.page_number for p in candidate_order}
    for p in pages:
        if p.page_number not in seen_nums:
            candidate_order.append(p)

    # Primeiro busca match exato (Nível 1) em toda a ordem priorizada
    for page in candidate_order:
        res = _search_in_page(page, norm_quote, allow_ocr_fuzzy=False)
        if res is not None:
            return res

    # Nível 2: apenas se documento/página envolveu OCR
    if doc_ocr_used or any(p.needs_ocr for p in pages):
        for page in candidate_order:
            if doc_ocr_used or page.needs_ocr:
                res = _search_in_page(page, norm_quote, allow_ocr_fuzzy=True)
                if res is not None:
                    return res

    return CitationVerificationResult(
        status="UNVERIFIED",
        verified_page_number=None,
        matched_quote=None,
        char_start=None,
        char_end=None,
        match_score=0,
    )
