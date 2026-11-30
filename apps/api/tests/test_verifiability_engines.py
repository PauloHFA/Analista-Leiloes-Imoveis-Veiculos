from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.collectors.caixa_collector import parse_caixa_csv
from app.pipeline.authenticity import verify_auction_authenticity
from app.pipeline.citation_verifier import verify_citation
from app.pipeline.datajud_client import resolve_datajud_alias
from app.pipeline.financial_engine import FinancialInputs, calculate_financial_scenario
from app.pipeline.llm_clients import ModelReadResult
from app.pipeline.pdf_parser import ExtractedPage
from app.pipeline.reconciler import reconcile_dual_readings
from app.pipeline.schemas import DocumentExtractionPayload, FindingClaim


def test_citation_verifier_exact_and_hyphenated_pdf():
    pages = [
        ExtractedPage(
            page_number=1,
            text=(
                "Cláusula 4.2: Os débitos de condomínio serão de inteira responsa-\n"
                "bilidade do arrematante a partir da data do leilão."
            ),
            char_count=110,
            needs_ocr=False,
        )
    ]

    valid_claim = FindingClaim(
        value="arrematante",
        quote_exact="débitos de condomínio serão de inteira responsabilidade do arrematante",
        page_number=1,
        clause_ref="Cláusula 4.2",
    )
    res = verify_citation(valid_claim, pages)
    assert res.status == "VERIFIED"
    assert res.verified_page_number == 1
    assert res.match_score == 100
    assert res.char_start is not None and res.char_end is not None


def test_citation_verifier_blocks_hallucinated_quote():
    pages = [
        ExtractedPage(
            page_number=1,
            text="Cláusula 3.1: O imóvel encontra-se ocupado por terceiros.",
            char_count=52,
            needs_ocr=False,
        )
    ]

    hallucinated = FindingClaim(
        value="desocupado",
        quote_exact="Cláusula 3.1: O imóvel encontra-se totalmente desocupado e livre de ônus.",
        page_number=1,
    )
    res = verify_citation(hallucinated, pages)
    assert res.status == "UNVERIFIED"
    assert res.verified_page_number is None


def test_citation_verifier_ocr_fuzzy_controlled():
    pages = [
        ExtractedPage(
            page_number=2,
            text="AV.5: Consta penhora registrada nos autos do processo de execucao fiscal.",
            char_count=65,
            needs_ocr=True,
        )
    ]
    claim = FindingClaim(
        value="penhora_ou_indisponibilidade",
        quote_exact="Consta penhora registrada nos autos do processo de execução fiscal",
        page_number=2,
    )
    res = verify_citation(claim, pages, doc_ocr_used=True)
    assert res.status == "VERIFIED_OCR"
    assert res.match_score >= 92


def test_reconciler_flags_conflict_and_missing_matricula():
    pages = [
        ExtractedPage(
            page_number=1,
            text="Cláusula 2.1: O imóvel encontra-se ocupado. Cláusula 5.0: Admite financiamento.",
            char_count=75,
            needs_ocr=False,
        )
    ]
    payload_a = DocumentExtractionPayload(
        occupation_status=FindingClaim(
            value="ocupado",
            quote_exact="O imóvel encontra-se ocupado.",
            page_number=1,
            clause_ref="Cláusula 2.1",
        ),
        financing_allowed=FindingClaim(
            value="sim",
            quote_exact="Admite financiamento.",
            page_number=1,
            clause_ref="Cláusula 5.0",
        ),
    )
    payload_b = DocumentExtractionPayload(
        occupation_status=FindingClaim(
            value="desocupado",
            quote_exact="O imóvel encontra-se ocupado.",
            page_number=1,
            clause_ref="Cláusula 2.1",
        ),
        financing_allowed=FindingClaim(
            value="sim",
            quote_exact="Admite financiamento.",
            page_number=1,
            clause_ref="Cláusula 5.0",
        ),
    )

    findings, missing = reconcile_dual_readings(
        result_a=ModelReadResult(provider="gemini", model_name="gemini-2.5-flash", payload=payload_a),
        result_b=ModelReadResult(provider="openai", model_name="gpt-4.1-mini", payload=payload_b),
        dual_read_mode="dual",
        pages=pages,
        has_matricula_doc=False,
    )

    by_key = {f.field_key: f for f in findings}
    assert by_key["occupation_status"].verification_status == "CONFLICT_NEEDS_REVIEW"
    assert by_key["financing_allowed"].verification_status == "VERIFIED"

    missing_codes = {m.code for m in missing}
    assert "MATRICULA_MISSING" in missing_codes
    assert "CONFLICT_OCCUPATION_STATUS" in missing_codes


def test_financial_engine_deterministic_decimal():
    inputs = FinancialInputs(
        bid_amount=Decimal("200000.00"),
        auctioneer_commission_pct=Decimal("5.0"),  # 10.000
        itbi_pct=Decimal("3.0"),  # 6.000
        registry_and_deed_cost=Decimal("4000.00"),
        condo_debt=Decimal("5000.00"),
        iptu_debt=Decimal("2000.00"),
        eviction_cost=Decimal("8000.00"),
        renovation_cost=Decimal("15000.00"),
        monthly_condo=Decimal("500.00"),
        monthly_iptu=Decimal("100.00"),
        holding_months=6,  # 3.600
        monthly_opportunity_rate_pct=Decimal("1.0"),
        selling_brokerage_pct=Decimal("6.0"),
        capital_gains_tax_pct=Decimal("15.0"),
        market_value_min=Decimal("300000.00"),
        market_value_base=Decimal("350000.00"),
        market_value_max=Decimal("380000.00"),
    )
    out = calculate_financial_scenario(inputs)
    # upfront = 200k + 10k + 6k + 4k + 7k + 8k + 15k = 250.000
    # direct carry = 600 * 6 = 3.600 -> total_cash_cost = 253.600,00
    assert out["total_cash_cost"] == "253600.00"
    assert out["cost_breakdown"]["auctioneer_commission"] == "10000.00"
    assert out["cost_breakdown"]["itbi"] == "6000.00"
    assert Decimal(out["returns_by_market_band"]["base"]["net_profit"]) > Decimal("0")

    with pytest.raises(ValidationError):
        FinancialInputs(
            bid_amount=Decimal("100000"),
            market_value_min=Decimal("400000"),
            market_value_base=Decimal("300000"),
            market_value_max=Decimal("500000"),
        )


def test_authenticity_verifier():
    official = verify_auction_authenticity(
        auction_url="https://venda-imoveis.caixa.gov.br/sistema/detalhe-imovel.asp?hdnimovel=123"
    )
    assert official.status == "verified_official"

    scam = verify_auction_authenticity(
        auction_url="https://caixa-leiloes-imoveis.xyz/oferta/123"
    )
    assert scam.status == "suspicious"

    private_site = verify_auction_authenticity(
        auction_url="https://www.leiloeiroexemplo.com.br/lote/10"
    )
    assert private_site.status == "unverified"


def test_caixa_csv_parser_and_datajud_alias():
    sample_csv = (
        "Lista de Imoveis da Caixa;\n"
        "N° do imóvel;UF;Cidade;Bairro;Endereço;Preço;Valor de avaliação;Desconto;Descrição;Modalidade de venda;Link de acesso\n"
        "8444401234567;SP;SAO PAULO;MOEMA;RUA TESTE, 100;R$ 240.000,00;R$ 400.000,00;40,00;Apartamento, 65m2;Leilão SFI;https://venda-imoveis.caixa.gov.br/x\n"
    ).encode("cp1252")

    rows = parse_caixa_csv(sample_csv, default_uf="SP")
    assert len(rows) == 1
    assert rows[0].caixa_id == "8444401234567"
    assert rows[0].min_bid == Decimal("240000.00")
    assert rows[0].appraisal_value == Decimal("400000.00")
    assert rows[0].discount_pct == Decimal("40.00")

    assert resolve_datajud_alias("1004521-88.2024.8.26.0100") == "tjsp"
    assert resolve_datajud_alias("0001234-56.2023.4.03.6100") == "trf3"
    assert resolve_datajud_alias("0000999-11.2022.5.02.0001") == "trt2"
