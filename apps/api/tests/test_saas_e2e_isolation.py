import pymupdf
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.db.session import Base, engine
from app.main import create_app


def _make_sample_edital_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    text = (
        "EDITAL DE LEILAO CAIXA - LEI 9.514/97 (ALIENACAO FIDUCIARIA)\n\n"
        "Clausula 3.1: O imovel encontra-se ocupado por terceiros.\n"
        "Clausula 5.2: Debitos de condominio serao de responsabilidade do arrematante.\n"
        "Clausula 7.0: Comissao do leiloeiro de 5% sobre o valor do lance.\n"
        "Clausula 8.0: Nao admite financiamento habitacional.\n"
        "Devedor fiduciante CPF 123.456.789-00. Processo judicial 1004521-88.2024.8.26.0100.\n"
    )
    page.insert_text((50, 72), text)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


@pytest.fixture(autouse=True)
async def reset_db(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("DATAJUD_API_KEY", "")
    get_settings.cache_clear()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_full_saas_flow_and_multi_tenant_isolation():
    app = create_app()
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Registra Tenant A e Tenant B
        reg_a = await client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Investidor A",
                "email": "a@tenant-a.com",
                "password": "password123",
                "organization_name": "Org Alpha",
            },
        )
        assert reg_a.status_code == 201
        token_a = reg_a.json()["access_token"]
        headers_a = {"Authorization": f"Bearer {token_a}"}

        reg_b = await client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Investidor B",
                "email": "b@tenant-b.com",
                "password": "password123",
                "organization_name": "Org Beta",
            },
        )
        assert reg_b.status_code == 201
        token_b = reg_b.json()["access_token"]
        headers_b = {"Authorization": f"Bearer {token_b}"}

        # 2. Tenant A cria lote, sobe PDF real e dispara análise
        lot_res = await client.post(
            "/api/v1/lots",
            headers=headers_a,
            json={
                "title": "Apto Moema Teste",
                "uf": "SP",
                "city": "São Paulo",
                "auction_url": "https://venda-imoveis.caixa.gov.br/sistema/detalhe-imovel.asp?hdnimovel=1",
            },
        )
        assert lot_res.status_code == 201
        lot_id = lot_res.json()["id"]
        assert lot_res.json()["domain_trust_status"] == "verified_official"

        pdf_bytes = _make_sample_edital_pdf()
        up_res = await client.post(
            f"/api/v1/lots/{lot_id}/documents",
            headers=headers_a,
            data={"doc_type": "edital"},
            files={"file": ("edital_moema.pdf", pdf_bytes, "application/pdf")},
        )
        assert up_res.status_code == 201
        doc_id = up_res.json()["id"]
        assert "1004521-88.2024.8.26.0100" in up_res.json()["cnj_numbers_detected"]

        ana_res = await client.post(
            f"/api/v1/lots/{lot_id}/analyze",
            headers=headers_a,
            json={"override_bid_amount": 220000, "override_appraisal_value": 360000},
        )
        assert ana_res.status_code == 201
        report = ana_res.json()
        run_id = report["analysis"]["id"]

        # Valida pilares verificáveis no relatório
        assert "advogado" in report["legal_disclaimer"].lower()
        missing_codes = {m["code"] for m in report["missing_info_panel"]}
        assert "MATRICULA_MISSING" in missing_codes
        assert len(report["judicial_processes"]) == 1
        assert len(report["financial_scenarios"]) == 2

        # 3. Recálculo financeiro determinístico customizado
        sim_res = await client.post(
            f"/api/v1/analysis/{run_id}/simulate",
            headers=headers_a,
            json={
                "bid_amount": "210000.00",
                "auctioneer_commission_pct": "5.0",
                "itbi_pct": "3.0",
                "registry_and_deed_cost": "4500.00",
                "condo_debt": "10000.00",
                "iptu_debt": "2000.00",
                "eviction_cost": "10000.00",
                "renovation_cost": "15000.00",
                "monthly_condo": "600.00",
                "monthly_iptu": "150.00",
                "holding_months": 6,
                "market_value_min": "320000.00",
                "market_value_base": "360000.00",
                "market_value_max": "390000.00",
            },
        )
        assert sim_res.status_code == 200
        assert sim_res.json()["outputs"]["total_cash_cost"] == "272800.00"

        # 4. Compartilhamento LGPD anonimizado
        share_res = await client.post(
            f"/api/v1/analysis/{run_id}/share",
            headers=headers_a,
            json={"anonymize_pii": True, "expires_hours": 24},
        )
        assert share_res.status_code == 200
        share_token = share_res.json()["share_token"]

        shared_get = await client.get(f"/api/v1/reports/shared/{share_token}")
        assert shared_get.status_code == 200
        assert shared_get.json()["anonymized_lgpd"] is True
        assert "123.456.789-00" not in str(shared_get.json())

        # 5. ISOLAMENTO MULTI-TENANT: Tenant B NÃO pode acessar NADA do Tenant A!
        assert (await client.get(f"/api/v1/lots/{lot_id}", headers=headers_b)).status_code == 404
        assert (
            await client.get(f"/api/v1/lots/{lot_id}/documents/{doc_id}/file", headers=headers_b)
        ).status_code == 404
        assert (await client.get(f"/api/v1/analysis/{run_id}", headers=headers_b)).status_code == 404
        assert (
            await client.delete(f"/api/v1/lots/{lot_id}/documents/{doc_id}", headers=headers_b)
        ).status_code == 404

        # 6. Exclusão LGPD pelo proprietário (Tenant A)
        del_res = await client.delete(
            f"/api/v1/lots/{lot_id}/documents/{doc_id}",
            headers=headers_a,
        )
        assert del_res.status_code == 204
        assert (
            await client.get(f"/api/v1/lots/{lot_id}/documents/{doc_id}/file", headers=headers_a)
        ).status_code == 404
