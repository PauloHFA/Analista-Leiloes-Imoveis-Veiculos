"""Parser de PDF indexado por página (PyMuPDF) com fallback de OCR via Vision para páginas escaneadas."""

import asyncio
import re
from dataclasses import asdict, dataclass

import pymupdf
from google import genai
from google.genai import types as genai_types

from app.core.config import get_settings

# Padrão oficial CNJ: NNNNNNN-DD.AAAA.J.TR.OOOO
CNJ_REGEX = re.compile(r"\b\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}\b")

# Páginas com menos caracteres úteis que este limiar são sinalizadas como escaneadas/baixa densidade
LOW_TEXT_CHAR_THRESHOLD = 40

OCR_PROMPT = (
    "Você é um transcritor fiel de documentos cartorários e editais de leilão brasileiros. "
    "Transcreva LITERALMENTE todo o texto visível nesta imagem de página, preservando "
    "números de cláusulas, registros (R.X), averbações (AV.X), valores e números de processos. "
    "NÃO resuma, NÃO interprete e NÃO invente palavras. "
    "Se algum trecho estiver ilegível, escreva [ILEGÍVEL]."
)


@dataclass(frozen=True)
class ExtractedPage:
    page_number: int
    text: str
    char_count: int
    needs_ocr: bool


@dataclass(frozen=True)
class ParsedPDFResult:
    page_count: int
    pages: list[ExtractedPage]
    low_text_pages: list[int]
    ocr_used: bool
    cnj_numbers: list[str]

    def to_pages_json(self) -> list[dict]:
        return [asdict(p) for p in self.pages]


def extract_cnj_numbers(text: str) -> list[str]:
    """Extrai números de processo no padrão único do CNJ mantendo ordem e unicidade."""
    seen: set[str] = set()
    ordered: list[str] = []
    for match in CNJ_REGEX.findall(text):
        if match not in seen:
            seen.add(match)
            ordered.append(match)
    return ordered


def parse_pdf_bytes(pdf_bytes: bytes) -> ParsedPDFResult:
    """Lê um PDF página a página preservando numeração exata (1-based) e sinalizando OCR."""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    pages: list[ExtractedPage] = []
    low_text_pages: list[int] = []
    all_text_parts: list[str] = []

    try:
        for idx in range(len(doc)):
            page_num = idx + 1
            page = doc[idx]
            text = (page.get_text("text") or "").strip()
            char_count = len(re.sub(r"\s+", "", text))
            needs_ocr = char_count < LOW_TEXT_CHAR_THRESHOLD
            if needs_ocr:
                low_text_pages.append(page_num)
            pages.append(
                ExtractedPage(
                    page_number=page_num,
                    text=text,
                    char_count=char_count,
                    needs_ocr=needs_ocr,
                )
            )
            all_text_parts.append(text)
    finally:
        doc.close()

    full_text = "\n".join(all_text_parts)
    cnj_numbers = extract_cnj_numbers(full_text)

    return ParsedPDFResult(
        page_count=len(pages),
        pages=pages,
        low_text_pages=low_text_pages,
        ocr_used=False,
        cnj_numbers=cnj_numbers,
    )


def render_pdf_page_png(pdf_bytes: bytes, page_number: int, dpi: int = 180) -> bytes:
    """Renderiza uma página específica (base 1) do PDF em PNG para transcrição OCR."""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        if page_number < 1 or page_number > len(doc):
            raise ValueError(f"Página {page_number} fora do intervalo (1..{len(doc)}).")
        page = doc[page_number - 1]
        pix = page.get_pixmap(dpi=dpi)
        return pix.tobytes("png")
    finally:
        doc.close()


def _transcribe_png_with_gemini_vision(png_bytes: bytes, api_key: str, model_name: str) -> str:
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model_name,
        contents=[
            genai_types.Part.from_bytes(data=png_bytes, mime_type="image/png"),
            OCR_PROMPT,
        ],
        config=genai_types.GenerateContentConfig(temperature=0.0),
    )
    return (response.text or "").strip()


async def run_ocr_on_low_text_pages(
    pdf_bytes: bytes,
    parsed: ParsedPDFResult,
    *,
    max_ocr_pages: int = 20,
    transcriber=None,
) -> ParsedPDFResult:
    """
    Executa OCR via Gemini Vision apenas nas páginas escaneadas/com baixo texto.
    Se GEMINI_API_KEY não estiver configurada (e nenhum transcriber injetado), mantém as
    páginas marcadas em `low_text_pages` para alerta no painel 'O que não sabemos'.
    """
    if not parsed.low_text_pages:
        return parsed

    settings = get_settings()
    if transcriber is None and not settings.gemini_api_key:
        return parsed

    target_pages = set(parsed.low_text_pages[:max_ocr_pages])
    updated_pages: list[ExtractedPage] = []
    remaining_low_text: list[int] = []
    ocr_succeeded_any = False

    for page in parsed.pages:
        if page.page_number not in target_pages:
            updated_pages.append(page)
            if page.needs_ocr:
                remaining_low_text.append(page.page_number)
            continue

        try:
            png_bytes = await asyncio.to_thread(render_pdf_page_png, pdf_bytes, page.page_number)
            if transcriber is not None:
                ocr_text = await asyncio.to_thread(transcriber, png_bytes, page.page_number)
            else:
                ocr_text = await asyncio.to_thread(
                    _transcribe_png_with_gemini_vision,
                    png_bytes,
                    settings.gemini_api_key,
                    settings.gemini_model,
                )
        except Exception:  # noqa: BLE001
            updated_pages.append(page)
            remaining_low_text.append(page.page_number)
            continue

        combined_text = ocr_text.strip() if len(ocr_text.strip()) > len(page.text) else page.text
        char_count = len(re.sub(r"\s+", "", combined_text))
        still_low = char_count < LOW_TEXT_CHAR_THRESHOLD
        if not still_low:
            ocr_succeeded_any = True
        else:
            remaining_low_text.append(page.page_number)

        updated_pages.append(
            ExtractedPage(
                page_number=page.page_number,
                text=combined_text,
                char_count=char_count,
                needs_ocr=True,  # Preserva sinalização de que passou por OCR (ativa tolerância controlada)
            )
        )

    full_text = "\n".join(p.text for p in updated_pages)
    cnj_numbers = extract_cnj_numbers(full_text)

    return ParsedPDFResult(
        page_count=len(updated_pages),
        pages=updated_pages,
        low_text_pages=remaining_low_text,
        ocr_used=parsed.ocr_used or ocr_succeeded_any,
        cnj_numbers=cnj_numbers,
    )
