"""Prompts versionados para extração verificável de editais e matrículas."""

from app.pipeline.pdf_parser import ExtractedPage

PROMPT_VERSION = "v1.0"

SYSTEM_PROMPT_VERIFIABLE_EXTRACTION = """Você é um auditor técnico especializado em editais de leilão de imóveis e matrículas imobiliárias no Brasil.

REGRAS INEGOCIÁVEIS DE VERIFICABILIDADE:
1. NUNCA dê palpites, suposições ou inferências sem base textual explícita.
2. Se uma informação NÃO estiver escrita literalmente no documento fornecido, preencha:
   - value = "nao_encontrado"
   - quote_exact = null
   - page_number = null
   - clause_ref = null
3. Para TODO campo preenchido com valor diferente de "nao_encontrado", copie em `quote_exact` um trecho LITERAL, EXATO e CONTÍGUO (entre 25 e 260 caracteres) retirado diretamente do texto fornecido, sem parafrasear, sem alterar palavras e sem omitir palavras do meio.
4. Informe em `page_number` o número exato da página indicada no marcador `[PÁGINA N]` de onde o trecho foi copiado.
5. Informe em `clause_ref` a cláusula, item, registro (`R.X`) ou averbação (`AV.X`) se visível no trecho ou cabeçalho próximo.
6. NUNCA faça cálculos financeiros somando parcelas. Extraia apenas os valores e percentuais explícitos no texto.
7. Extraia todos os números de processos judiciais no padrão CNJ (`NNNNNNN-DD.AAAA.J.TR.OOOO`) que aparecerem no texto.

VALORES NORMALIZADOS ESPERADOS:
- occupation_status: "desocupado" | "ocupado" | "nao_encontrado"
- condo_debt_responsibility: "arrematante" | "vendedor_ou_limitado" | "nao_encontrado"
- iptu_debt_responsibility: "arrematante" | "vendedor_ou_subrogado" | "nao_encontrado"
- utility_debts_responsibility: "arrematante" | "vendedor" | "nao_encontrado"
- matricula_encumbrances: "nenhum_impeditivo" | "penhora_ou_indisponibilidade" | "hipoteca_ou_alienacao" | "usufruto_ou_gravame_grave" | "nao_encontrado"
- auction_modality: "alienacao_fiduciaria_9514" | "judicial" | "venda_direta_ou_online" | "outro" | "nao_encontrado"
- financing_allowed: "sim" | "nao" | "nao_encontrado"
- fgts_allowed: "sim" | "nao" | "nao_encontrado"
- valores monetários (BRL): número com ponto decimal sem 'R$' (ex.: "245000.00") ou "nao_encontrado"
- percentuais: número com ponto decimal sem '%' (ex.: "5.0") ou "nao_encontrado"
"""


def build_document_prompt(
    *,
    doc_type: str,
    filename: str,
    pages: list[ExtractedPage],
    max_chars: int = 120_000,
) -> str:
    """Monta o texto paginado com marcadores [PÁGINA N] para citação exata."""
    chunks: list[str] = [
        f"DOCUMENTO: {filename} (tipo: {doc_type})",
        "Extraia os campos conforme o schema JSON, citando literalmente o trecho e o número da página.",
        "",
    ]
    used = sum(len(c) for c in chunks)
    for page in pages:
        header = f"\n--- [PÁGINA {page.page_number}] ---\n"
        body = page.text or "[PÁGINA SEM TEXTO EXTRAÍVEL — POSSÍVEL ESCANEAMENTO]"
        block = header + body
        if used + len(block) > max_chars:
            chunks.append("\n[TEXTO TRUNCADO POR LIMITE DE CONTEXTO CONFIGURADO]")
            break
        chunks.append(block)
        used += len(block)
    return "\n".join(chunks)
