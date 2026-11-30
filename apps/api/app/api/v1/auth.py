import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import LEGAL_DISCLAIMER, PLAN_LIMITS, get_settings
from app.core.deps import TenantContext, get_current_tenant
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import AnalysisRun, Membership, Organization, UsageLedger, User
from app.db.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=160)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    organization_name: str = Field(..., min_length=2, max_length=160)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict
    organization: dict
    legal_disclaimer: str = LEGAL_DISCLAIMER


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "workspace"
    return f"{base}-{secrets.token_hex(3)}"


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, db: AsyncSession = Depends(get_db)):
    email_norm = payload.email.lower().strip()
    existing = (await db.execute(select(User).where(User.email == email_norm))).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe uma conta cadastrada com este e-mail.",
        )

    settings = get_settings()
    user = User(
        email=email_norm,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
    )
    org = Organization(
        name=payload.organization_name.strip(),
        slug=_slugify(payload.organization_name),
        plan_tier="free",
        monthly_analysis_limit=PLAN_LIMITS["free"]["monthly_analyses"],
        data_retention_days=settings.default_data_retention_days,
    )
    db.add(user)
    db.add(org)
    await db.flush()

    membership = Membership(user_id=user.id, organization_id=org.id, role="owner")
    db.add(membership)
    await db.commit()

    token = create_access_token(user_id=user.id, organization_id=org.id, role=membership.role)
    return AuthResponse(
        access_token=token,
        user={"id": user.id, "email": user.email, "full_name": user.full_name, "role": membership.role},
        organization={
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "plan_tier": org.plan_tier,
            "monthly_analysis_limit": org.monthly_analysis_limit,
        },
    )


@router.post("/login", response_model=AuthResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    email_norm = payload.email.lower().strip()
    user = (await db.execute(select(User).where(User.email == email_norm))).scalar_one_or_none()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="E-mail ou senha inválidos.",
        )

    stmt = (
        select(Membership, Organization)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(Membership.user_id == user.id)
        .order_by(Membership.created_at.asc())
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Usuário sem workspace vinculado.",
        )

    membership, org = row
    token = create_access_token(user_id=user.id, organization_id=org.id, role=membership.role)
    return AuthResponse(
        access_token=token,
        user={"id": user.id, "email": user.email, "full_name": user.full_name, "role": membership.role},
        organization={
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "plan_tier": org.plan_tier,
            "monthly_analysis_limit": org.monthly_analysis_limit,
        },
    )


@router.get("/me")
async def me(
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    used_analyses = int(
        (
            await db.execute(
                select(func.count(AnalysisRun.id)).where(
                    AnalysisRun.organization_id == ctx.organization.id,
                    AnalysisRun.started_at >= month_start,
                    AnalysisRun.status != "failed",
                )
            )
        ).scalar_one()
        or 0
    )

    tokens_row = (
        await db.execute(
            select(
                func.coalesce(func.sum(UsageLedger.input_tokens + UsageLedger.output_tokens), 0),
                func.coalesce(func.sum(UsageLedger.cost_usd), Decimal("0")),
            ).where(
                UsageLedger.organization_id == ctx.organization.id,
                UsageLedger.created_at >= month_start,
            )
        )
    ).first()

    total_tokens = int(tokens_row[0]) if tokens_row else 0
    total_cost = str(tokens_row[1]) if tokens_row else "0.000000"

    return {
        "user": {
            "id": ctx.user.id,
            "email": ctx.user.email,
            "full_name": ctx.user.full_name,
            "role": ctx.role,
        },
        "organization": {
            "id": ctx.organization.id,
            "name": ctx.organization.name,
            "slug": ctx.organization.slug,
            "plan_tier": ctx.organization.plan_tier,
            "monthly_analysis_limit": ctx.organization.monthly_analysis_limit,
            "data_retention_days": ctx.organization.data_retention_days,
        },
        "usage_this_month": {
            "analyses_used": used_analyses,
            "analyses_limit": ctx.organization.monthly_analysis_limit,
            "total_tokens": total_tokens,
            "estimated_cost_usd": total_cost,
        },
        "legal_disclaimer": LEGAL_DISCLAIMER,
    }
