from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import analysis, auth, caixa, lots, org
from app.core.config import LEGAL_DISCLAIMER, get_settings
from app.db.session import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description=(
            "API SaaS multi-tenant para análise verificável de editais e matrículas de leilões "
            "(Gemini + OpenAI + Verificador de Citações + DataJud + Motor Financeiro Determinístico)."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    prefix = settings.api_v1_prefix
    app.include_router(auth.router, prefix=prefix)
    app.include_router(org.router, prefix=prefix)
    app.include_router(caixa.router, prefix=prefix)
    app.include_router(lots.router, prefix=prefix)
    app.include_router(analysis.router, prefix=prefix)

    @app.get("/health", tags=["health"])
    async def health():
        return {
            "status": "ok",
            "app": settings.app_name,
            "default_uf": settings.caixa_default_uf,
            "llm_providers": {
                "gemini_configured": bool(settings.gemini_api_key),
                "openai_configured": bool(settings.openai_api_key),
                "gemini_model": settings.gemini_model,
                "openai_model": settings.openai_model,
            },
            "datajud_configured": bool(settings.datajud_api_key),
            "legal_disclaimer": LEGAL_DISCLAIMER,
        }

    return app


app = create_app()
