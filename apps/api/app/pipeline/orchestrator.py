"""Orquestrador ponta a ponta do pipeline verificável de análise de leilões."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AnalysisRun,
    AuctionLot,
    AuditLog,
    CaixaCatalogItem,
    Document,
    ExtractedFinding,
    FinancialScenario,
    JudicialProcess,
    MissingInfoItem,
    UsageLedger,
)
from app.pipeline.authenticity import verify_auction_authenticity
from app.pipeline.datajud_client import query_datajud_process
from app.pipeline.financial_engine import build_default_scenarios
from app.pipeline.llm_clients import run_dual_independent_reading
from app.pipeline.pdf_parser import ExtractedPage, extract_cnj_numbers
from app.pipeline.prompts import PROMPT_VERSION
from app.pipeline.reconciler import MissingInfoDraft, reconcile_dual_readings
from app.pipeline.risk_scorer import compute_explainable_risk_score


def _parse_decimal_safe(raw: str | None) -> Decimal | None:
    if not raw or raw == "nao_encontrado":
        return None
    try:
        cleaned = raw.replace("R$", "").replace("%", "").strip().replace(",", ".")
        return Decimal(cleaned)
    except InvalidOperation:
        return None


async def execute_analysis_run(
    db: AsyncSession,
    *,
    run: AnalysisRun,
    lot: AuctionLot,
    user_id: str | None = None,
    override_bid_amount: Decimal | None = None,
    override_appraisal_value: Decimal | None = None,
) -> AnalysisRun:
    """Executa o pipeline completo para um AnalysisRun já criado e persiste todos os artefatos."""
    run.status = "processing"
    run.prompt_version = PROMPT_VERSION
    await db.flush()

    try:
        docs_stmt = (
            select(Document)
            .where(
                Document.lot_id == lot.id,
                Document.organization_id == lot.organization_id,
            )
            .order_by(Document.created_at.asc())
        )
        documents = list((await db.execute(docs_stmt)).scalars().all())
        if not documents:
            raise ValueError("Nenhum PDF anexado ao lote. Envie ao menos o edital antes de analisar.")

        has_matricula_doc = any(d.doc_type == "matricula" for d in documents)

        # Consolida páginas preservando numeração por documento (MVP analisa documento principal ou concatena com índice claro)
        combined_pages: list[ExtractedPage] = []
        low_text_pages: list[int] = []
        any_ocr_used = False
        cnj_set: list[str] = []
        primary_doc = documents[0]

        page_offset = 0
        for doc in documents:
            if doc.ocr_used:
                any_ocr_used = True
            raw_pages = doc.extracted_pages or []
            for p in raw_pages:
                p_num = int(p["page_number"]) + page_offset
                p_text = str(p.get("text") or "")
                needs_ocr = bool(p.get("needs_ocr", False))
                if needs_ocr:
                    low_text_pages.append(p_num)
                combined_pages.append(
                    ExtractedPage(
                        page_number=p_num,
                        text=p_text,
                        char_count=int(p.get("char_count", len(p_text))),
                        needs_ocr=needs_ocr,
                    )
                )
                for cnj in extract_cnj_numbers(p_text):
                    if cnj not in cnj_set:
                        cnj_set.append(cnj)
            page_offset += len(raw_pages)

        # 1. Dupla leitura independente (Gemini + OpenAI)
        res_a, res_b, dual_mode = await run_dual_independent_reading(
            doc_type="edital+matricula" if len(documents) > 1 else primary_doc.doc_type,
            filename=", ".join(d.filename for d in documents),
            pages=combined_pages,
        )

        run.model_a = res_a.model_name
        run.model_b = res_b.model_name
        run.dual_read_mode = dual_mode
        run.total_input_tokens = res_a.input_tokens + res_b.input_tokens
        run.total_output_tokens = res_a.output_tokens + res_b.output_tokens
        run.estimated_cost_usd = res_a.cost_usd + res_b.cost_usd

        # Registra telemetria no UsageLedger (SaaS billing / benchmark de tokens)
        for res in (res_a, res_b):
            if res.provider in ("gemini", "openai") and (res.input_tokens > 0 or res.output_tokens > 0):
                db.add(
                    UsageLedger(
                        organization_id=lot.organization_id,
                        analysis_run_id=run.id,
                        event_type="llm_extraction",
                        provider=res.provider,
                        model_name=res.model_name,
                        input_tokens=res.input_tokens,
                        output_tokens=res.output_tokens,
                        cost_usd=res.cost_usd,
                    )
                )

        # Combina números CNJ encontrados pelo parser determinístico e pelos LLMs
        for res in (res_a, res_b):
            if res.payload:
                for cnj in res.payload.cnj_process_numbers:
                    if cnj not in cnj_set:
                        cnj_set.append(cnj)

        # 2. Verificador determinístico de citações + Reconciliador + "O que não sabemos"
        reconciled, missing_drafts = reconcile_dual_readings(
            result_a=res_a,
            result_b=res_b,
            dual_read_mode=dual_mode,
            pages=combined_pages,
            doc_ocr_used=any_ocr_used,
            has_matricula_doc=has_matricula_doc,
            low_text_pages=low_text_pages,
        )

        for f in reconciled:
            db.add(
                ExtractedFinding(
                    analysis_run_id=run.id,
                    document_id=primary_doc.id,
                    category=f.category,
                    field_key=f.field_key,
                    label=f.label,
                    normalized_value=f.normalized_value,
                    verification_status=f.verification_status,
                    quote_exact=f.quote_exact,
                    page_number=f.page_number,
                    clause_ref=f.clause_ref,
                    char_start=f.char_start,
                    char_end=f.char_end,
                    match_score=f.match_score,
                    model_a_payload=f.model_a_payload,
                    model_b_payload=f.model_b_payload,
                )
            )

        # 3. Autenticidade de domínio/leiloeiro (anti-fraude)
        auth_check = verify_auction_authenticity(
            auction_url=lot.auction_url,
            auctioneer_name=lot.auctioneer_name,
            auctioneer_registry=lot.auctioneer_registry,
        )
        lot.domain_trust_status = auth_check.status
        lot.domain_trust_details = auth_check.to_dict()

        if auth_check.status == "not_provided":
            missing_drafts.append(
                MissingInfoDraft(
                    severity="low",
                    code="AUCTION_URL_NOT_PROVIDED",
                    title="URL oficial do leilão não informada",
                    description="Sem a URL do portal, não foi possível executar a checagem anti-fraude de domínio oficial.",
                    recommended_action="Informe a URL do anúncio para validar se pertence a portal oficial ou leiloeiro credenciado.",
                )
            )

        # 4. Consulta de processos judiciais via DataJud (CNJ)
        for cnj in cnj_set[:10]:
            dj = await query_datajud_process(cnj)
            db.add(
                JudicialProcess(
                    analysis_run_id=run.id,
                    cnj_number=dj.cnj_number,
                    tribunal=dj.tribunal,
                    status=dj.status,
                    classe=dj.classe,
                    assuntos=dj.assuntos,
                    orgao_julgador=dj.orgao_julgador,
                    filing_date=dj.filing_date,
                    movements=dj.movements,
                    source_note=dj.source_note,
                    checked_at=dj.checked_at,
                )
            )
            if dj.status in ("not_found_or_sealed", "key_missing", "error"):
                missing_drafts.append(
                    MissingInfoDraft(
                        severity="medium",
                        code=f"DATAJUD_{dj.status.upper()}",
                        title=f"Processo {dj.cnj_number}: consulta DataJud incompleta",
                        description=dj.source_note,
                        recommended_action="Consulte o número diretamente no portal do tribunal (e-SAJ/PJe/Projudi) com apoio jurídico.",
                    )
                )

        # 5. Motor Financeiro Determinístico (2 cenários padrão: rápido vs. demorado)
        caixa_item: CaixaCatalogItem | None = None
        if lot.caixa_item_id:
            caixa_item = await db.get(CaixaCatalogItem, lot.caixa_item_id)

        by_key = {f.field_key: f for f in reconciled}
        extracted_second_bid = _parse_decimal_safe(
            by_key["second_auction_min_bid_brl"].normalized_value
            if "second_auction_min_bid_brl" in by_key
            and by_key["second_auction_min_bid_brl"].verification_status in ("VERIFIED", "VERIFIED_OCR")
            else None
        )
        extracted_first_bid = _parse_decimal_safe(
            by_key["first_auction_min_bid_brl"].normalized_value
            if "first_auction_min_bid_brl" in by_key
            and by_key["first_auction_min_bid_brl"].verification_status in ("VERIFIED", "VERIFIED_OCR")
            else None
        )

        bid_amount = (
            override_bid_amount
            or (caixa_item.min_bid if caixa_item and caixa_item.min_bid else None)
            or extracted_second_bid
            or extracted_first_bid
            or Decimal("200000.00")
        )
        appraisal_value = (
            override_appraisal_value
            or (caixa_item.appraisal_value if caixa_item and caixa_item.appraisal_value else None)
        )
        if appraisal_value is None:
            missing_drafts.append(
                MissingInfoDraft(
                    severity="medium",
                    code="MARKET_COMPARABLES_MISSING",
                    title="Preço de mercado sem comparáveis informados",
                    description=(
                        "Não há fonte oficial aberta de valor de mercado. O simulador usou "
                        "uma estimativa provisória que precisa ser substituída por comparáveis reais do bairro."
                    ),
                    recommended_action="Atualize a faixa de preço de mercado (mín/base/máx) no simulador financeiro usando anúncios comparáveis ou FipeZap.",
                )
            )

        comm_val = _parse_decimal_safe(
            by_key["auctioneer_commission_pct"].normalized_value
            if "auctioneer_commission_pct" in by_key
            and by_key["auctioneer_commission_pct"].verification_status in ("VERIFIED", "VERIFIED_OCR")
            else None
        ) or Decimal("5.0")

        condo_debt = _parse_decimal_safe(
            by_key["condo_debt_amount_brl"].normalized_value
            if "condo_debt_amount_brl" in by_key
            and by_key["condo_debt_amount_brl"].verification_status in ("VERIFIED", "VERIFIED_OCR")
            else None
        ) or Decimal("0.00")

        iptu_debt = _parse_decimal_safe(
            by_key["iptu_debt_amount_brl"].normalized_value
            if "iptu_debt_amount_brl" in by_key
            and by_key["iptu_debt_amount_brl"].verification_status in ("VERIFIED", "VERIFIED_OCR")
            else None
        ) or Decimal("0.00")

        occ = by_key.get("occupation_status")
        is_occupied: bool | None = None
        if occ and occ.verification_status in ("VERIFIED", "VERIFIED_OCR"):
            if occ.normalized_value == "ocupado":
                is_occupied = True
            elif occ.normalized_value == "desocupado":
                is_occupied = False

        scenarios = build_default_scenarios(
            bid_amount=bid_amount,
            appraisal_value=appraisal_value,
            is_occupied=is_occupied,
            commission_pct=comm_val,
            condo_debt=condo_debt,
            iptu_debt=iptu_debt,
        )
        for name, inputs_json, outputs_json in scenarios:
            db.add(
                FinancialScenario(
                    analysis_run_id=run.id,
                    scenario_name=name,
                    inputs_json=inputs_json,
                    outputs_json=outputs_json,
                )
            )

        # Persiste Painel "O que não sabemos"
        for item in missing_drafts:
            db.add(
                MissingInfoItem(
                    analysis_run_id=run.id,
                    severity=item.severity,
                    code=item.code,
                    title=item.title,
                    description=item.description,
                    recommended_action=item.recommended_action,
                )
            )

        # 6. Nota de risco determinística e explicável
        score, level, breakdown = compute_explainable_risk_score(
            findings=reconciled,
            missing_items=missing_drafts,
            domain_trust_status=auth_check.status,
            judicial_processes_count=len(cnj_set),
        )
        run.risk_score = score
        run.risk_level = level
        run.risk_breakdown = breakdown
        run.status = "completed"
        run.completed_at = datetime.now(timezone.utc)

        db.add(
            AuditLog(
                organization_id=lot.organization_id,
                user_id=user_id,
                action="analysis_completed",
                resource_type="analysis_run",
                resource_id=run.id,
                metadata_json={
                    "dual_read_mode": dual_mode,
                    "risk_score": score,
                    "risk_level": level,
                    "total_tokens": run.total_input_tokens + run.total_output_tokens,
                },
            )
        )

        await db.commit()
        await db.refresh(run)
        return run

    except Exception as exc:  # noqa: BLE001
        run.status = "failed"
        run.error_message = str(exc)
        run.completed_at = datetime.now(timezone.utc)
        await db.commit()
        raise
