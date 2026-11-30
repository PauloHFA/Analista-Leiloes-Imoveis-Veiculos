from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.collectors.caixa_collector import parse_caixa_csv
from app.pipeline.authenticity import verify_auction_authenticity
from app.pipeline.datajud_client import resolve_datajud_alias
from app.pipeline.financial_engine import FinancialInputs, calculate_financial_scenario


def test_deterministic_financial_calculation_exact_decimals():
    inputs = FinancialInputs(
        bid_amount=Decimal("200000.00"),
        auctioneer_commission_pct=Decimal("5.0"),
        itbi_pct=Decimal("3.0"),
        registry_and_deed_cost=Decimal("4000.00"),
        condo_debt=Decimal("10000.00"),
        iptu_debt=Decimal("2000.00"),
        utility_debt=Decimal("0.00"),
        eviction_cost=Decimal("8000.00"),
        renovation_cost=Decimal("15000.00"),
        monthly_condo=Decimal("600.00"),
        monthly_iptu=Decimal("150.00"),
        holding_months=6,
        monthly_opportunity_rate_pct=Decimal("1.0"),
        selling_brokerage_pct=Decimal("6.0"),
        capital_gains_tax_pct=Decimal("15.0"),
        market_value_min=Decimal("300000.00"),
        market_value_base=Decimal("340000.00"),
        market_value_max=Decimal("380000.00"),
        market_value_source="Comparáveis do bairro",
    )
    out = calculate_financial_scenario(inputs)
    cb = out["cost_breakdown"]

    assert cb["auctioneer_commission"] == "10000.00"
    assert cb["itbi"] == "6000.00"
    assert cb["debts_total"] == "12000.00"
    # upfront = 200k + 10k + 6k + 4k + 12k + 8k + 15k = 255000.00
    # holding direct = (600 + 150) * 6 = 4500.00
    assert cb["holding_direct_cost"] == "4500.00"
    assert out["total_cash_cost"] == "259500.00"

    # Base sale 340k: brokerage 6% = 20400.00; tax_basis = 200k+10k+6k+4k+15k = 235000.00
    # tax gain = 340000 - 20400 - 235000 = 84600; 15% = 12690.00
    # net proceeds = 340000 - 20400 - 12690 = 306910.00
    # net profit = 306910 - 259500 = 47410.00
    base = out["returns_by_market_band"]["base"]
    assert base["selling_brokerage"] == "20400.00"
    assert base["capital_gains_tax_est"] == "12690.00"
    assert base["net_profit"] == "47410.00"


def test_financial_rejects_inverted_market_band():
    with pytest.raises(ValidationError):
        FinancialInputs(
            bid_amount=Decimal("100000.00"),
            market_value_min=Decimal("250000.00"),
            market_value_base=Decimal("200000.00"),
            market_value_max=Decimal("300000.00"),
        )


def test_authenticity_verifier_catches_fake_caixa_domain():
    ok = verify_auction_authenticity(
        auction_url="https://venda-imoveis.caixa.gov.br/sistema/detalhe-imovel.asp?hdnimovel=123"
    )
    assert ok.status == "verified_official"

    scam = verify_auction_authenticity(
        auction_url="https://leilao-caixa-oficial.xyz/imoveis"
    )
    assert scam.status == "suspicious"
    assert len(scam.warnings) >= 1

    private_site = verify_auction_authenticity(
        auction_url="https://www.leiloeiroexemplo.com.br/lote/42",
        auctioneer_name="Fulano Leiloeiro",
    )
    assert private_site.status == "unverified"


def test_caixa_csv_parser_handles_brazilian_format():
    sample_csv = (
        "Lista de Imóveis da Caixa - SP\n"
        "N° do imóvel;UF;Cidade;Bairro;Endereço;Preço;Valor de avaliação;Desconto;Descrição;Modalidade de venda;Link de acesso\n"
        "8444401234567;SP;SAO PAULO;MOEMA;RUA EXEMPLO 100;R$ 240.000,00;R$ 400.000,00;40,00;Apartamento, 65m2, 2 quartos;Venda Online;https://venda-imoveis.caixa.gov.br/imovel/8444401234567\n"
        "8444409876543;SP;CAMPINAS;CAMBUI;AV TESTE 200;R$ 300.000,00;R$ 450.000,00;;Casa, 120m2;Leilão SFI;https://venda-imoveis.caixa.gov.br/imovel/8444409876543\n"
    ).encode("cp1252")

    rows = parse_caixa_csv(sample_csv, default_uf="SP")
    assert len(rows) == 2
    assert rows[0].caixa_id == "8444401234567"
    assert rows[0].min_bid == Decimal("240000.00")
    assert rows[0].appraisal_value == Decimal("400000.00")
    assert rows[0].discount_pct == Decimal("40.00")
    assert rows[1].discount_pct == Decimal("33.33")


def test_datajud_cnj_alias_resolution():
    assert resolve_datajud_alias("1004521-88.2024.8.26.0100") == "tjsp"
    assert resolve_datajud_alias("0012345-67.2023.8.19.0001") == "tjrj"
    assert resolve_datajud_alias("5001234-12.2022.4.03.6100") == "trf3"
    assert resolve_datajud_alias("0000123-45.2024.5.02.0001") == "trt2"
