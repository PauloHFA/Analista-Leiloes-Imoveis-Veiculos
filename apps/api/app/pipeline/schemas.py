"""Schemas estritos para extração estruturada com citação obrigatória."""

from pydantic import BaseModel, Field

NOT_FOUND_VALUE = "nao_encontrado"


class FindingClaim(BaseModel):
    """Afirmação extraída com localização obrigatória no documento original."""

    value: str = Field(
        default=NOT_FOUND_VALUE,
        description="Valor normalizado encontrado, ou 'nao_encontrado' se não constar literalmente.",
    )
    quote_exact: str | None = Field(
        default=None,
        description="Trecho LITERAL copiado exatamente do texto do documento. Nulo se não encontrado.",
    )
    page_number: int | None = Field(
        default=None,
        ge=1,
        description="Número da página (base 1) onde o trecho literal aparece.",
    )
    clause_ref: str | None = Field(
        default=None,
        description="Cláusula, item, matrícula ou averbação (ex.: 'Cláusula 4.2', 'AV.5').",
    )


class DocumentExtractionPayload(BaseModel):
    """Conjunto de campos críticos extraídos de um edital e/ou matrícula."""

    occupation_status: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Valores aceitos: 'desocupado', 'ocupado', 'nao_encontrado'.",
    )
    condo_debt_responsibility: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Quem paga dívida de condomínio: 'arrematante', 'vendedor_ou_limitado', 'nao_encontrado'.",
    )
    condo_debt_amount_brl: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Valor numérico em reais da dívida de condomínio se explícito, ou 'nao_encontrado'.",
    )
    iptu_debt_responsibility: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Quem paga dívida de IPTU/tributos: 'arrematante', 'vendedor_ou_subrogado', 'nao_encontrado'.",
    )
    iptu_debt_amount_brl: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Valor numérico em reais da dívida de IPTU se explícito, ou 'nao_encontrado'.",
    )
    utility_debts_responsibility: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Contas de consumo (água/luz/gás): 'arrematante', 'vendedor', 'nao_encontrado'.",
    )
    matricula_encumbrances: FindingClaim = Field(
        default_factory=FindingClaim,
        description=(
            "Ônus e gravames na matrícula: 'nenhum_impeditivo', 'penhora_ou_indisponibilidade', "
            "'hipoteca_ou_alienacao', 'usufruto_ou_gravame_grave', 'nao_encontrado'."
        ),
    )
    auction_modality: FindingClaim = Field(
        default_factory=FindingClaim,
        description=(
            "Modalidade legal: 'alienacao_fiduciaria_9514', 'judicial', "
            "'venda_direta_ou_online', 'outro', 'nao_encontrado'."
        ),
    )
    financing_allowed: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Permite financiamento habitacional? 'sim', 'nao', 'nao_encontrado'.",
    )
    fgts_allowed: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Permite uso de FGTS? 'sim', 'nao', 'nao_encontrado'.",
    )
    auctioneer_commission_pct: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Percentual de comissão do leiloeiro (ex.: '5.0') ou 'nao_encontrado'.",
    )
    first_auction_min_bid_brl: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Lance mínimo no 1º leilão em reais (ex.: '320000.00') ou 'nao_encontrado'.",
    )
    second_auction_min_bid_brl: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Lance mínimo no 2º leilão em reais (ex.: '195000.00') ou 'nao_encontrado'.",
    )
    key_deadlines: FindingClaim = Field(
        default_factory=FindingClaim,
        description="Datas/prazos principais de leilão e pagamento ou 'nao_encontrado'.",
    )
    cnj_process_numbers: list[str] = Field(
        default_factory=list,
        description="Lista de números de processos judiciais no formato CNJ encontrados nos documentos.",
    )


FIELD_METADATA: dict[str, tuple[str, str, bool]] = {
    # field_key: (category, label_pt, is_critical)
    "occupation_status": ("occupation", "Situação de ocupação do imóvel", True),
    "condo_debt_responsibility": ("debts", "Responsabilidade por dívidas de condomínio", True),
    "condo_debt_amount_brl": ("debts", "Valor explícito de dívida de condomínio", False),
    "iptu_debt_responsibility": ("debts", "Responsabilidade por dívidas de IPTU/tributos", True),
    "iptu_debt_amount_brl": ("debts", "Valor explícito de dívida de IPTU", False),
    "utility_debts_responsibility": ("debts", "Responsabilidade por contas de consumo", False),
    "matricula_encumbrances": ("encumbrances", "Ônus e gravames na matrícula", True),
    "auction_modality": ("payment", "Modalidade e base legal do leilão", True),
    "financing_allowed": ("payment", "Permite financiamento", True),
    "fgts_allowed": ("payment", "Permite uso de FGTS", True),
    "auctioneer_commission_pct": ("payment", "Comissão do leiloeiro (%)", False),
    "first_auction_min_bid_brl": ("payment", "Lance mínimo — 1º leilão", False),
    "second_auction_min_bid_brl": ("payment", "Lance mínimo — 2º leilão", False),
    "key_deadlines": ("deadlines", "Prazos e datas críticas", False),
}
