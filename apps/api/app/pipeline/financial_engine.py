"""Motor financeiro 100% determinístico em Decimal (ZERO cálculo por IA)."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel, Field, model_validator

TWO_PLACES = Decimal("0.01")


def _q(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


class FinancialInputs(BaseModel):
    """Parâmetros 100% visíveis e editáveis por município e edital."""

    bid_amount: Decimal = Field(..., ge=Decimal("0"), description="Valor do lance (R$)")
    auctioneer_commission_pct: Decimal = Field(default=Decimal("5.0"), ge=Decimal("0"), le=Decimal("20"))
    itbi_pct: Decimal = Field(default=Decimal("3.0"), ge=Decimal("0"), le=Decimal("10"))
    registry_and_deed_cost: Decimal = Field(default=Decimal("4500.00"), ge=Decimal("0"))
    condo_debt: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    iptu_debt: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    utility_debt: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    eviction_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    renovation_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    monthly_condo: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    monthly_iptu: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    holding_months: int = Field(default=6, ge=0, le=120)
    monthly_opportunity_rate_pct: Decimal = Field(default=Decimal("0.85"), ge=Decimal("0"), le=Decimal("5"))
    selling_brokerage_pct: Decimal = Field(default=Decimal("6.0"), ge=Decimal("0"), le=Decimal("15"))
    capital_gains_tax_pct: Decimal = Field(default=Decimal("15.0"), ge=Decimal("0"), le=Decimal("30"))
    market_value_min: Decimal = Field(..., ge=Decimal("0"))
    market_value_base: Decimal = Field(..., ge=Decimal("0"))
    market_value_max: Decimal = Field(..., ge=Decimal("0"))
    market_value_source: str = Field(
        default="Estimativa informada pelo usuário (não há fonte oficial aberta)"
    )

    @model_validator(mode="after")
    def validate_market_range(self) -> "FinancialInputs":
        if not (self.market_value_min <= self.market_value_base <= self.market_value_max):
            raise ValueError(
                "A faixa de valor de mercado deve obedecer: market_value_min <= market_value_base <= market_value_max."
            )
        return self


def _compute_return_for_sale_price(
    *,
    sale_price: Decimal,
    total_invested: Decimal,
    acquisition_plus_improvements: Decimal,
    selling_brokerage_pct: Decimal,
    capital_gains_tax_pct: Decimal,
    holding_months: int,
) -> dict[str, str]:
    brokerage = _q(sale_price * selling_brokerage_pct / Decimal("100"))
    gross_gain_tax_base = max(Decimal("0"), sale_price - brokerage - acquisition_plus_improvements)
    capital_gains_tax = _q(gross_gain_tax_base * capital_gains_tax_pct / Decimal("100"))
    net_sale_proceeds = _q(sale_price - brokerage - capital_gains_tax)
    net_profit = _q(net_sale_proceeds - total_invested)

    if total_invested > 0:
        roi_pct = _q((net_profit / total_invested) * Decimal("100"))
    else:
        roi_pct = Decimal("0.00")

    if holding_months > 0 and total_invested > 0:
        annualized_roi_pct = _q(roi_pct * Decimal("12") / Decimal(holding_months))
    else:
        annualized_roi_pct = roi_pct

    return {
        "sale_price": str(_q(sale_price)),
        "selling_brokerage": str(brokerage),
        "capital_gains_tax_est": str(capital_gains_tax),
        "net_sale_proceeds": str(net_sale_proceeds),
        "net_profit": str(net_profit),
        "roi_pct": str(roi_pct),
        "annualized_roi_pct": str(annualized_roi_pct),
    }


def calculate_financial_scenario(inputs: FinancialInputs) -> dict[str, Any]:
    """Calcula custo total e retorno estimado por faixa de preço de mercado de forma determinística."""
    commission = _q(inputs.bid_amount * inputs.auctioneer_commission_pct / Decimal("100"))
    itbi = _q(inputs.bid_amount * inputs.itbi_pct / Decimal("100"))
    registry = _q(inputs.registry_and_deed_cost)
    debts_total = _q(inputs.condo_debt + inputs.iptu_debt + inputs.utility_debt)
    eviction = _q(inputs.eviction_cost)
    renovation = _q(inputs.renovation_cost)

    upfront_cash = _q(
        inputs.bid_amount + commission + itbi + registry + debts_total + eviction + renovation
    )
    monthly_carry_direct = _q(inputs.monthly_condo + inputs.monthly_iptu)
    holding_direct_cost = _q(monthly_carry_direct * Decimal(inputs.holding_months))
    opportunity_cost = _q(
        upfront_cash
        * (inputs.monthly_opportunity_rate_pct / Decimal("100"))
        * Decimal(inputs.holding_months)
    )
    total_cost_without_opportunity = _q(upfront_cash + holding_direct_cost)
    total_economic_cost = _q(total_cost_without_opportunity + opportunity_cost)

    # Base tributária aproximada de ganho de capital (lance + custos de aquisição + reforma comprovada)
    tax_basis = _q(inputs.bid_amount + commission + itbi + registry + renovation)

    returns_by_band = {
        "min": _compute_return_for_sale_price(
            sale_price=inputs.market_value_min,
            total_invested=total_cost_without_opportunity,
            acquisition_plus_improvements=tax_basis,
            selling_brokerage_pct=inputs.selling_brokerage_pct,
            capital_gains_tax_pct=inputs.capital_gains_tax_pct,
            holding_months=inputs.holding_months,
        ),
        "base": _compute_return_for_sale_price(
            sale_price=inputs.market_value_base,
            total_invested=total_cost_without_opportunity,
            acquisition_plus_improvements=tax_basis,
            selling_brokerage_pct=inputs.selling_brokerage_pct,
            capital_gains_tax_pct=inputs.capital_gains_tax_pct,
            holding_months=inputs.holding_months,
        ),
        "max": _compute_return_for_sale_price(
            sale_price=inputs.market_value_max,
            total_invested=total_cost_without_opportunity,
            acquisition_plus_improvements=tax_basis,
            selling_brokerage_pct=inputs.selling_brokerage_pct,
            capital_gains_tax_pct=inputs.capital_gains_tax_pct,
            holding_months=inputs.holding_months,
        ),
    }

    return {
        "cost_breakdown": {
            "bid_amount": str(_q(inputs.bid_amount)),
            "auctioneer_commission": str(commission),
            "itbi": str(itbi),
            "registry_and_deed": str(registry),
            "debts_total": str(debts_total),
            "eviction_cost": str(eviction),
            "renovation_cost": str(renovation),
            "holding_direct_cost": str(holding_direct_cost),
            "opportunity_cost": str(opportunity_cost),
        },
        "total_cash_cost": str(total_cost_without_opportunity),
        "total_economic_cost": str(total_economic_cost),
        "market_value_source": inputs.market_value_source,
        "returns_by_market_band": returns_by_band,
    }


def build_default_scenarios(
    *,
    bid_amount: Decimal,
    appraisal_value: Decimal | None,
    is_occupied: bool | None,
    commission_pct: Decimal = Decimal("5.0"),
    condo_debt: Decimal = Decimal("0.00"),
    iptu_debt: Decimal = Decimal("0.00"),
) -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
    """Gera os dois cenários padrão exigidos pelo plano: desocupação rápida vs. demorada."""
    base_market = appraisal_value if (appraisal_value and appraisal_value > 0) else _q(bid_amount * Decimal("1.35"))
    min_market = _q(base_market * Decimal("0.90"))
    max_market = _q(base_market * Decimal("1.10"))
    source_label = (
        "Faixa ±10% sobre valor de avaliação do edital/Caixa (estimativa — valide com comparáveis locais)"
        if appraisal_value
        else "Estimativa provisória sem avaliação — preencha comparáveis de mercado"
    )

    # Se ocupação desconhecida (None), adota postura prudente assumindo possível desocupação
    needs_eviction = is_occupied is not False
    eviction_fast = Decimal("8000.00") if needs_eviction else Decimal("0.00")
    eviction_slow = Decimal("18000.00") if needs_eviction else Decimal("4000.00")
    renovation_base = _q(base_market * Decimal("0.05"))
    renovation_slow = _q(base_market * Decimal("0.08"))

    fast_inputs = FinancialInputs(
        bid_amount=bid_amount,
        auctioneer_commission_pct=commission_pct,
        itbi_pct=Decimal("3.0"),
        registry_and_deed_cost=Decimal("4500.00"),
        condo_debt=condo_debt,
        iptu_debt=iptu_debt,
        eviction_cost=eviction_fast,
        renovation_cost=renovation_base,
        monthly_condo=Decimal("600.00"),
        monthly_iptu=Decimal("180.00"),
        holding_months=5 if needs_eviction else 3,
        market_value_min=min_market,
        market_value_base=base_market,
        market_value_max=max_market,
        market_value_source=source_label,
    )

    slow_inputs = fast_inputs.model_copy(
        update={
            "eviction_cost": eviction_slow,
            "renovation_cost": renovation_slow,
            "holding_months": 14 if needs_eviction else 8,
        }
    )

    return [
        ("base_fast", fast_inputs.model_dump(mode="json"), calculate_financial_scenario(fast_inputs)),
        ("conservative_slow", slow_inputs.model_dump(mode="json"), calculate_financial_scenario(slow_inputs)),
    ]
