"""Testes das 5 entregas de fechamento do MVP: OCR Vision, modo assíncrono, RBAC/Org e Alembic."""

from pathlib import Path

import pymupdf
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.pipeline.citation_verifier import verify_citation
from app.pipeline.pdf_parser import parse_pdf_bytes, run_ocr_on_low_text_pages
from app.pipeline.schemas import FindingClaim


def _make_blank_scanned_pdf() -> bytes:
    """Simula uma matrícula digitalizada como imagem (sem camada de texto selecionável)."""
    doc = pymupdf.open()
    page = doc.new_page()
    # Desenha um retângulo simulando conteúdo visual sem texto selecionável
    page.draw_rect(pymupdf.Rect(40, 40, 500, 700))
    data = doc.tobytes()
    doc.close()
    return data


def _make_text_edital_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (50, 60),
        (
            "EDITAL CAIXA - Alienacao fiduciaria Lei 9.514/97.\n"
            "Clausula 3.1: O imovel encontra-se ocupado por terceiros.\n"
            "Clausula 5.2: Debitos de condominio por responsabilidade do arrematante.\n"
            "Processo vinculado 1004521-88.2024.8.26.0100."
        ),
    )
    data = doc.tobytes()
    doc.close()
    return data


@pytest.mark.asyncio
async def test_ocr_fallback_transcribes_scanned_matricula_and_enables_verification():
    scanned_pdf = _make_blank_scanned_pdf()
    parsed = parse_pdf_bytes(scanned_pdf)
    assert parsed.page_count == 1
    assert parsed.low_text_pages == [1]
    assert parsed.ocr_used is False

    def fake_vision_transcriber(png_bytes: bytes, page_num: int) -> str:
        assert png_bytes.startswith(b"\x89PNG")
        assert page_num == 1
        return (
            "MATRICULA 45.120 - AV.5: Consta penhora registrada nos autos do processo "
            "1009999-11.2024.8.26.0100 da 4a Vara Civel de Sao Paulo."
        )

    after_ocr = await run_ocr_on_low_text_pages(
        scanned_pdf,
        parsed,
        transcriber=fake_vision_transcriber,
    )
    assert after_ocr.ocr_used is True
    assert after_ocr.low_text_pages == []
    assert "1009999-11.2024.8.26.0100" in after_ocr.cnj_numbers

    # Citação sobre texto transcrito por OCR com leve variação de acentuação deve passar como VERIFIED_OCR
    claim = FindingClaim(
        value="penhora_ou_indisponibilidade",
        quote_exact="Consta penhora registrada nos autos do processo 1009999-11.2024.8.26.0100",
        page_number=1,
        clause_ref="AV.5",
    )
    ver = verify_citation(claim, after_ocr.pages, doc_ocr_used=after_ocr.ocr_used)
    assert ver.status in ("VERIFIED", "VERIFIED_OCR")
    assert ver.verified_page_number == 1


@pytest.mark.asyncio
async def test_async_analysis_and_workspace_rbac_management(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "mvp_closure.db"
    storage_dir = tmp_path / "storage"

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(storage_dir))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("DATAJUD_API_KEY", "")

    from app.core.config import get_settings

    get_settings.cache_clear()

    from app.db import session as db_session_mod
    from app.db.session import Base

    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    test_session_maker = async_sessionmaker(
        bind=test_engine, class_=AsyncSession, expire_on_commit=False
    )
    monkeypatch.setattr(db_session_mod, "engine", test_engine)
    monkeypatch.setattr(db_session_mod, "AsyncSessionLocal", test_session_maker)

    from app.main import create_app

    app = create_app()
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Cria owner do workspace
        reg = await client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Owner Principal",
                "email": "owner@workspace.com",
                "password": "Password123!",
                "organization_name": "Escritorio Leiloes",
            },
        )
        assert reg.status_code == 201
        owner_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        # 2. Owner atualiza retenção LGPD e nome do workspace
        patch_org = await client.patch(
            "/api/v1/org",
            headers=owner_headers,
            json={"name": "Escritorio Leiloes Pro", "data_retention_days": 30},
        )
        assert patch_org.status_code == 200
        assert patch_org.json()["data_retention_days"] == 30

        # 3. Owner convida um analista (plano free permite até 2 membros)
        invite = await client.post(
            "/api/v1/org/members",
            headers=owner_headers,
            json={
                "full_name": "Analista Juridico",
                "email": "analista@workspace.com",
                "role": "analyst",
            },
        )
        assert invite.status_code == 201
        analyst_membership_id = invite.json()["membership_id"]
        temp_pwd = invite.json()["temporary_password"]
        assert temp_pwd is not None

        # 3º membro no plano free deve ser bloqueado (402)
        invite_overflow = await client.post(
            "/api/v1/org/members",
            headers=owner_headers,
            json={
                "full_name": "Terceiro Membro",
                "email": "terceiro@workspace.com",
                "role": "viewer",
            },
        )
        assert invite_overflow.status_code == 402

        # 4. Analista faz login com senha provisória e NÃO pode alterar configurações do workspace (RBAC 403)
        login_analyst = await client.post(
            "/api/v1/auth/login",
            json={"email": "analista@workspace.com", "password": temp_pwd},
        )
        assert login_analyst.status_code == 200
        analyst_headers = {"Authorization": f"Bearer {login_analyst.json()['access_token']}"}

        forbidden = await client.patch(
            "/api/v1/org",
            headers=analyst_headers,
            json={"data_retention_days": 15},
        )
        assert forbidden.status_code == 403

        # 5. Owner remove analista (204), mas não pode remover a si mesmo se for o único owner (400)
        org_info = (await client.get("/api/v1/org", headers=owner_headers)).json()
        owner_membership_id = next(
            m["membership_id"] for m in org_info["members"] if m["role"] == "owner"
        )
        assert (
            await client.delete(f"/api/v1/org/members/{owner_membership_id}", headers=owner_headers)
        ).status_code == 400
        assert (
            await client.delete(
                f"/api/v1/org/members/{analyst_membership_id}", headers=owner_headers
            )
        ).status_code == 204

        # 6. Testa análise em modo assíncrono (async_mode=True) + polling GET /analysis/{id}
        lot_res = await client.post(
            "/api/v1/lots",
            headers=owner_headers,
            json={"title": "Lote Assincrono Teste", "uf": "SP", "city": "São Paulo"},
        )
        lot_id = lot_res.json()["id"]

        up_res = await client.post(
            f"/api/v1/lots/{lot_id}/documents",
            headers=owner_headers,
            data={"doc_type": "edital"},
            files={"file": ("edital.pdf", _make_text_edital_pdf(), "application/pdf")},
        )
        assert up_res.status_code == 201

        async_run = await client.post(
            f"/api/v1/lots/{lot_id}/analyze",
            headers=owner_headers,
            json={"async_mode": True, "override_bid_amount": 200000},
        )
        assert async_run.status_code == 201
        run_id = async_run.json()["analysis"]["id"]

        # Com ASGITransport, BackgroundTasks conclui ao finalizar a resposta; polling retorna completed
        polled = await client.get(f"/api/v1/analysis/{run_id}", headers=owner_headers)
        assert polled.status_code == 200
        assert polled.json()["analysis"]["status"] == "completed"
        assert len(polled.json()["financial_scenarios"]) == 2

    await test_engine.dispose()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_alembic_initial_migration_creates_all_tables(tmp_path: Path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    db_file = tmp_path / "alembic_check.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    from app.core.config import get_settings

    get_settings.cache_clear()

    api_root = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(api_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(api_root / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    # Executa upgrade head em thread separada (evita conflito de event loop)
    import asyncio

    await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

    check_engine = create_async_engine(db_url)
    async with check_engine.connect() as conn:
        tables = await conn.run_sync(lambda sync_conn: set(inspect(sync_conn).get_table_names()))
    await check_engine.dispose()
    get_settings.cache_clear()

    expected_tables = {
        "organizations",
        "users",
        "memberships",
        "caixa_catalog_items",
        "auction_lots",
        "documents",
        "analysis_runs",
        "extracted_findings",
        "judicial_processes",
        "financial_scenarios",
        "missing_info_items",
        "usage_ledger",
        "audit_logs",
    }
    assert expected_tables.issubset(tables)
