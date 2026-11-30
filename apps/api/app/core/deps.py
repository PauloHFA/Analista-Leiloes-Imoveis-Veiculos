from dataclasses import dataclass
from datetime import datetime, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_token
from app.db.models import AnalysisRun, Membership, Organization, User
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class TenantContext:
    user: User
    organization: Organization
    role: str


async def get_current_tenant(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> TenantContext:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticação obrigatória.",
        )

    try:
        payload = decode_token(credentials.credentials)
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido ou expirado.",
        )

    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tipo de token inválido.",
        )

    user_id = payload.get("sub")
    org_id = payload.get("org")
    if not user_id or not org_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token incompleto.",
        )

    stmt = (
        select(User, Organization, Membership.role)
        .join(Membership, Membership.user_id == User.id)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(
            User.id == user_id,
            Organization.id == org_id,
            User.is_active.is_(True),
        )
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão ou organização não autorizada.",
        )

    user, organization, role = row
    return TenantContext(user=user, organization=organization, role=role)


def require_roles(*allowed_roles: str):
    async def _guard(ctx: TenantContext = Depends(get_current_tenant)) -> TenantContext:
        if ctx.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Permissão insuficiente neste workspace.",
            )
        return ctx

    return _guard


async def enforce_monthly_analysis_quota(
    ctx: TenantContext,
    db: AsyncSession,
) -> tuple[int, int]:
    """Valida a cota mensal de análises da organização. Retorna (usadas, limite)."""
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    count_stmt = select(func.count(AnalysisRun.id)).where(
        AnalysisRun.organization_id == ctx.organization.id,
        AnalysisRun.started_at >= month_start,
        AnalysisRun.status != "failed",
    )
    used = int((await db.execute(count_stmt)).scalar_one() or 0)
    limit = ctx.organization.monthly_analysis_limit

    if used >= limit:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                f"Limite mensal do plano '{ctx.organization.plan_tier}' atingido "
                f"({used}/{limit} análises). Faça upgrade para continuar."
            ),
        )
    return used, limit
