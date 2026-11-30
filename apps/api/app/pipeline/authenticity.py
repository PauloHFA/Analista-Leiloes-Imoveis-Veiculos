"""Verificador de autenticidade de domínios oficiais e credenciamento de leiloeiros (anti-fraude)."""

import re
from dataclasses import dataclass
from urllib.parse import urlparse

OFFICIAL_GOV_SUFFIXES = (
    ".gov.br",
    ".jus.br",
)

OFFICIAL_VERIFIED_DOMAINS = {
    "venda-imoveis.caixa.gov.br",
    "caixa.gov.br",
    "www.caixa.gov.br",
    "licitacoes-e.com.br",
    "www.licitacoes-e.com.br",
    "comprei.pgfn.gov.br",
    "www.bb.com.br",
    "imoveis.santander.com.br",
    "imoveis.itau.com.br",
    "banco.bradesco",
}

SUSPICIOUS_TLDS = (
    ".xyz",
    ".top",
    ".site",
    ".click",
    ".online",
    ".shop",
    ".vip",
    ".store",
    ".icu",
)

BRAND_IMPERSONATION_KEYWORDS = (
    "caixa",
    "detran",
    "receita",
    "bb-",
    "bradesco",
    "santander",
    "itau",
    "governo",
    "justica",
)


@dataclass(frozen=True)
class AuthenticityCheckResult:
    status: str  # verified_official | unverified | suspicious | not_provided
    domain: str | None
    is_https: bool
    warnings: list[str]
    recommendations: list[str]

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "domain": self.domain,
            "is_https": self.is_https,
            "warnings": self.warnings,
            "recommendations": self.recommendations,
        }


def verify_auction_authenticity(
    *,
    auction_url: str | None,
    auctioneer_name: str | None = None,
    auctioneer_registry: str | None = None,
) -> AuthenticityCheckResult:
    """Avalia indícios de fraude em domínios falsos e ausência de matrícula do leiloeiro."""
    warnings: list[str] = []
    recommendations: list[str] = []

    if auctioneer_name and not auctioneer_registry:
        warnings.append("Nome do leiloeiro informado sem número de matrícula na Junta Comercial.")
        recommendations.append(
            "Confirme o nome, matrícula e site oficial do leiloeiro diretamente na Junta Comercial do estado (ex.: JUCESP, JUCERJA, JUCEMG)."
        )

    if not auction_url or not auction_url.strip():
        return AuthenticityCheckResult(
            status="not_provided",
            domain=None,
            is_https=False,
            warnings=warnings,
            recommendations=recommendations
            + ["Informe a URL oficial do leilão para checagem anti-fraude de domínio."],
        )

    parsed = urlparse(auction_url.strip())
    host = (parsed.hostname or "").lower().strip(".")
    is_https = parsed.scheme.lower() == "https"

    if not host:
        return AuthenticityCheckResult(
            status="suspicious",
            domain=None,
            is_https=False,
            warnings=["URL malformada ou sem domínio identificável."] + warnings,
            recommendations=["Não efetue depósitos nem cadastros antes de validar o endereço oficial."],
        )

    if not is_https:
        warnings.append("Conexão sem HTTPS — risco elevado para plataformas de leilão.")

    # Domínio oficial governamental, judicial ou allowlist bancária
    is_official = host in OFFICIAL_VERIFIED_DOMAINS or any(
        host.endswith(suffix) for suffix in OFFICIAL_GOV_SUFFIXES
    )
    if is_official and is_https:
        return AuthenticityCheckResult(
            status="verified_official",
            domain=host,
            is_https=is_https,
            warnings=warnings,
            recommendations=recommendations
            + ["Mesmo em portais oficiais, confira o beneficiário (CNPJ/CPF) no boleto antes de pagar."],
        )

    # Detecção de sinais clássicos de sites falsos de leilão
    suspicious_reasons: list[str] = []
    if any(host.endswith(tld) for tld in SUSPICIOUS_TLDS):
        suspicious_reasons.append(f"TLD atípico para leiloeiro oficial no Brasil ({host}).")

    if not host.endswith(".com.br") and not host.endswith(".br"):
        if any(kw in host for kw in BRAND_IMPERSONATION_KEYWORDS):
            suspicious_reasons.append(
                f"Domínio contém nome de instituição pública/banco ('{host}') fora de domínio oficial '.br'."
            )

    if "caixa" in host and not host.endswith("caixa.gov.br"):
        suspicious_reasons.append(
            "Possível imitação (typosquatting) da Caixa Econômica Federal fora de 'caixa.gov.br'."
        )

    if re.search(r"leil[ao]e?s?.*(oficial|gov|br|sp|rj|mg)\.", host) and not host.endswith(".br"):
        suspicious_reasons.append("Padrão de domínio frequentemente associado a sites falsos de leilão.")

    if suspicious_reasons:
        return AuthenticityCheckResult(
            status="suspicious",
            domain=host,
            is_https=is_https,
            warnings=suspicious_reasons + warnings,
            recommendations=[
                "ALERTA DE POSSÍVEL FRAUDE: não transfira valores nem envie documentos neste domínio.",
                "Verifique o domínio oficial do leiloeiro no site da Junta Comercial do estado e no portal do banco/tribunal.",
            ],
        )

    return AuthenticityCheckResult(
        status="unverified",
        domain=host,
        is_https=is_https,
        warnings=warnings
        + ["Domínio não consta na allowlist automática de portais oficiais (pode ser leiloeiro privado legítimo)."],
        recommendations=recommendations
        + [
            "Confirme se este domínio consta no cadastro oficial da Junta Comercial do estado e no edital do banco/tribunal.",
            "Valide o CNPJ do leiloeiro ou da conta judicial antes de qualquer pagamento.",
        ],
    )
