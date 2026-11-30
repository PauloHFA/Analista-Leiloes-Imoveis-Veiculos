import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    plan_tier: Mapped[str] = mapped_column(String(32), default="free", nullable=False)
    monthly_analysis_limit: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    data_retention_days: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )
    lots: Mapped[list["AuctionLot"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("user_id", "organization_id", name="uq_membership_user_org"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(32), default="owner", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    user: Mapped["User"] = relationship(back_populates="memberships")
    organization: Mapped["Organization"] = relationship(back_populates="memberships")


class CaixaCatalogItem(Base):
    """Catálogo público oficial de imóveis da Caixa (sem PII, compartilhado entre tenants)."""

    __tablename__ = "caixa_catalog_items"
    __table_args__ = (
        Index("ix_caixa_uf_city_active", "uf", "city", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    caixa_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    uf: Mapped[str] = mapped_column(String(2), index=True, nullable=False)
    city: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    neighborhood: Mapped[str | None] = mapped_column(String(160), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    property_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    appraisal_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    min_bid: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    discount_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    modality: Mapped[str | None] = mapped_column(String(120), nullable=True)
    auction_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    edital_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    matricula_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class AuctionLot(Base):
    """Lote de leilão no escopo privado de uma organização (multi-tenant)."""

    __tablename__ = "auction_lots"
    __table_args__ = (Index("ix_lots_org_created", "organization_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    source_type: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    asset_type: Mapped[str] = mapped_column(String(32), default="imovel", nullable=False)
    caixa_item_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("caixa_catalog_items.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    uf: Mapped[str | None] = mapped_column(String(2), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    auction_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    auctioneer_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    auctioneer_registry: Mapped[str | None] = mapped_column(String(80), nullable=True)
    domain_trust_status: Mapped[str] = mapped_column(String(32), default="not_provided")
    domain_trust_details: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    organization: Mapped["Organization"] = relationship(back_populates="lots")
    documents: Mapped[list["Document"]] = relationship(
        back_populates="lot", cascade="all, delete-orphan"
    )
    analysis_runs: Mapped[list["AnalysisRun"]] = relationship(
        back_populates="lot", cascade="all, delete-orphan"
    )


class Document(Base):
    """Documento privado (edital ou matrícula) vinculado a um lote e organização."""

    __tablename__ = "documents"
    __table_args__ = (Index("ix_docs_org_lot", "organization_id", "lot_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lot_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("auction_lots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)  # edital | matricula | outros
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ocr_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    low_text_pages: Mapped[list[int] | None] = mapped_column(JSONType, nullable=True)
    extracted_pages: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType, nullable=True)
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    lot: Mapped["AuctionLot"] = relationship(back_populates="documents")


class AnalysisRun(Base):
    """Execução versionada e auditável do pipeline verificável."""

    __tablename__ = "analysis_runs"
    __table_args__ = (Index("ix_runs_org_lot", "organization_id", "lot_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lot_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("auction_lots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), default="v1.0", nullable=False)
    model_a: Mapped[str | None] = mapped_column(String(80), nullable=True)
    model_b: Mapped[str | None] = mapped_column(String(80), nullable=True)
    dual_read_mode: Mapped[str] = mapped_column(String(32), default="dual", nullable=False)
    risk_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    risk_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    risk_breakdown: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType, nullable=True)
    total_input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=Decimal("0"))
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    lot: Mapped["AuctionLot"] = relationship(back_populates="analysis_runs")
    findings: Mapped[list["ExtractedFinding"]] = relationship(
        back_populates="analysis_run", cascade="all, delete-orphan"
    )
    processes: Mapped[list["JudicialProcess"]] = relationship(
        back_populates="analysis_run", cascade="all, delete-orphan"
    )
    financial_scenarios: Mapped[list["FinancialScenario"]] = relationship(
        back_populates="analysis_run", cascade="all, delete-orphan"
    )
    missing_items: Mapped[list["MissingInfoItem"]] = relationship(
        back_populates="analysis_run", cascade="all, delete-orphan"
    )


class ExtractedFinding(Base):
    """Achado extraído com citação literal verificada e status de reconciliação."""

    __tablename__ = "extracted_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    field_key: Mapped[str] = mapped_column(String(80), nullable=False)
    label: Mapped[str] = mapped_column(String(160), nullable=False)
    normalized_value: Mapped[str] = mapped_column(Text, nullable=False)
    # VERIFIED | VERIFIED_OCR | CONFLICT_NEEDS_REVIEW | UNVERIFIED | NOT_FOUND
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False)
    quote_exact: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    clause_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    char_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    match_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model_a_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    model_b_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)

    analysis_run: Mapped["AnalysisRun"] = relationship(back_populates="findings")


class JudicialProcess(Base):
    """Metadados processuais consultados via API pública DataJud (CNJ)."""

    __tablename__ = "judicial_processes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cnj_number: Mapped[str] = mapped_column(String(32), nullable=False)
    tribunal: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # found | not_found_or_sealed | key_missing | error
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    classe: Mapped[str | None] = mapped_column(String(200), nullable=True)
    assuntos: Mapped[list[str] | None] = mapped_column(JSONType, nullable=True)
    orgao_julgador: Mapped[str | None] = mapped_column(String(200), nullable=True)
    filing_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    movements: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType, nullable=True)
    source_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    analysis_run: Mapped["AnalysisRun"] = relationship(back_populates="processes")


class FinancialScenario(Base):
    """Cálculo financeiro 100% determinístico com entradas e saídas auditáveis."""

    __tablename__ = "financial_scenarios"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scenario_name: Mapped[str] = mapped_column(String(48), nullable=False)
    inputs_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    outputs_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    analysis_run: Mapped["AnalysisRun"] = relationship(back_populates="financial_scenarios")


class MissingInfoItem(Base):
    """Itens explícitos do painel 'O que não sabemos'."""

    __tablename__ = "missing_info_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    severity: Mapped[str] = mapped_column(String(16), nullable=False)  # high | medium | low
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)

    analysis_run: Mapped["AnalysisRun"] = relationship(back_populates="missing_items")


class UsageLedger(Base):
    """Registro de consumo de análises e tokens por organização (cotas e billing)."""

    __tablename__ = "usage_ledger"
    __table_args__ = (Index("ix_usage_org_created", "organization_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    analysis_run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=Decimal("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AuditLog(Base):
    """Trilha de auditoria LGPD (acessos, exportações, exclusões de documentos)."""

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
