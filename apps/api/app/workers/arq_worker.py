"""Worker assíncrono ARQ (Redis) para executar análises de leilão em segundo plano."""

from arq.connections import RedisSettings

from app.core.config import get_settings
from app.db.models import AnalysisRun, AuctionLot
from app.db.session import AsyncSessionLocal
from app.pipeline.orchestrator import execute_analysis_run


async def run_analysis_job(ctx: dict, run_id: str, lot_id: str, user_id: str | None = None) -> dict:
    async with AsyncSessionLocal() as db:
        run = await db.get(AnalysisRun, run_id)
        lot = await db.get(AuctionLot, lot_id)
        if not run or not lot:
            return {"status": "not_found"}
        await execute_analysis_run(db, run=run, lot=lot, user_id=user_id)
        return {"status": run.status, "run_id": run.id, "risk_level": run.risk_level}


class WorkerSettings:
    functions = [run_analysis_job]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
