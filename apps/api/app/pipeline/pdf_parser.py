"""Parser de PDF indexado por página (PyMuPDF) com detecção de páginas escaneadas."""

import re
from dataclasses import asdict, dataclass

import pymupdf

# Padrão oficial CNJ: NNNNNNN-DD.AAAA.J.TR.OOOO
CNJ_REGEX = re.compile(r"\b\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}\b")

# Páginas com menos caracteres úteis que este limiar são sinalizadas como escaneadas/baixa densidade
LOW_TEXT_CHAR_THRESHOLD = 40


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
