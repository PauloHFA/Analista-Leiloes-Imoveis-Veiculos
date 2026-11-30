from pathlib import Path

import pymupdf
import pytest
from httpx import ASGITransport, AsyncClient


def _make_sample_edital_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.mark.asyncio
async def test_e2e_verifiable_pipeline_and_multitenant_isolation(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "test_e2e.db"
    storage_dir = tmp_path / "storage"

    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(storage_dir))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("DATAJUD_API_KEY", "")

    # Recarrega settings e engine com o banco temporário isolado
    from app.core.config import get_settings

    get_settings.cache_clear()

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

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
        # 1. Registra Tenant A e Tenant B
        reg_a = await client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Alice Investidora",
                "email": "alice@tenant-a.com",
                "password": "StrongPassword123",
                "organization_name": "Tenant A Capital",
            },
        )
        assert reg_a.status_code == 201
        token_a = reg_a.json()["access_token"]
        headers_a = {"Authorization": f"Bearer {token_a}"}

        reg_b = await client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Bruno Advogado",
                "email": "bruno@tenant-b.com",
                "password": "StrongPassword123",
                "organization_name": "Tenant B Advocacia",
            },
        )
        assert reg_b.status_code == 201
        token_b = reg_b.json()["access_token"]
        headers_b = {"Authorization": f"Bearer {token_b}"}

        # 2. Tenant A cria lote e envia PDF real de edital com CPF (para testar mascaramento LGPD)
        lot_resp = await client.post(
            "/api/v1/lots",
            headers=headers_a,
            json={
                "title": "Apto Moema Teste",
                "uf": "SP",
                "city": "São Paulo",
                "auction_url": "https://venda-imoveis.caixa.gov.br/sistema/detalhe.asp?id=999",
            },
        )
        assert lot_resp.status_code == 201
        lot_id = lot_resp.json()["id"]
        assert lot_resp.json()["domain_trust_status"] == "verified_official"

        edital_text = (
            "EDITAL CAIXA - Alienacao fiduciaria Lei 9.514/97.\n"
            "Clausula 3.1: O imovel encontra-se ocupado por terceiros.\n"
            "Devedor fiduciante CPF 123.456.789-00.\n"
            "Clausula 5.2: Debitos de condominio por responsabilidade do arrematante.\n"
            "Clausula 8.1: Comissao do leiloeiro de 5% sobre o lance.\n"
            "Processo vinculado 1004521-88.2024.8.26.0100."
        )
        pdf_bytes = _make_sample_edital_pdf(edital_text)

        upload_resp = await client.post(
            f"/api/v1/lots/{lot_id}/documents",
            headers=headers_a,
            data={"doc_type": "edital"},
            files={"file": ("edital_moema.pdf", pdf_bytes, "application/pdf")},
        )
        assert upload_resp.status_code == 201
        doc_id = upload_resp.json()["id"]
        assert "1004521-88.2024.8.26.0100" in upload_resp.json()["cnj_numbers_detected"]

        # 3. Dispara análise verificável
        run_resp = await client.post(
            f"/api/v1/lots/{lot_id}/analyze",
            headers=headers_a,
            json={"override_bid_amount": 220000, "override_appraisal_value": 360000},
        )
        assert run_resp.status_code == 201
        report = run_resp.json()
        run_id = report["analysis"]["id"]

        assert "não substitui revisão jurídica" in report["legal_disclaimer"]
        assert len(report["financial_scenarios"]) == 2
        assert any(m["code"] == "MATRICULA_MISSING" for m in report["missing_info_panel"])
        assert len(report["judicial_processes"]) == 1
        assert report["judicial_processes"][0]["tribunal"] == "TJSP"

        # Verifica achado citável confirmado no PDF
        occ_finding = next(f for f in report["findings"] if f["field_key"] == "occupation_status")
        assert occ_finding["normalized_value"] == "ocupado"
        assert occ_finding["verification_status"] == "VERIFIED"
        assert occ_finding["page_number"] == 1

        # 4. ISOLAMENTO MULTI-TENANT: Tenant B NÃO pode acessar lote, PDF nem análise de Tenant A
        assert (await client.get(f"/api/v1/lots/{lot_id}", headers=headers_b)).status_code == 404
        assert (
            await client.get(f"/api/v1/lots/{lot_id}/documents/{doc_id}/file", headers=headers_b)
        ).status_code == 404
        assert (await client.get(f"/api/v1/analysis/{run_id}", headers=headers_b)).status_code == 404

        # 5. Compartilhamento LGPD mascara CPF
        share_resp = await client.post(
            f"/api/v1/analysis/{run_id}/share",
            headers=headers_a,
            json={"anonymize_pii": True, "expires_hours": 24},
        )
        assert share_resp.status_code == 200
        share_token = share_resp.json()["share_token"]

        shared_report = await client.get(f"/api/v1/reports/shared/{share_token}")
        assert shared_report.status_code == 200
        shared_body = shared_report.text
        assert "123.456.789-00" not in shared_body
        assert shared_report.json()["anonymized_lgpd"] is True

        # 6. Exclusão LGPD apaga documento no DB e no storage
        del_resp = await client.delete(
            f"/api/v1/lots/{lot_id}/documents/{doc_id}", headers=headers_a
        )
        assert del_resp.status_code == 204
        assert (
            await client.get(f"/api/v1/lots/{lot_id}/documents/{doc_id}/file", headers=headers_a)
        ).status_code == 404

    await test_engine.dispose()
    get_settings.cache_clear()
