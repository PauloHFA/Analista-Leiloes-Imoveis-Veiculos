"""Gestão do Workspace SaaS: configurações LGPD, planos/cotas e membros (RBAC)."""

import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import PLAN_LIMITS
from app.core.deps import TenantContext, get_current_tenant, require_roles
from app.core.security import hash_password
from app.db.models import AuditLog, Membership, User
from app.db.session import get_db

router = APIRouter(prefix="/org", tags=["organization"])


class UpdateOrgSettingsRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    data_retention_days: int | None = Field(default=None, ge=7, le=365)


class InviteMemberRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=160)
    role: Literal["owner", "analyst", "viewer"] = "analyst"


class UpdateMemberRoleRequest(BaseModel):
    role: Literal["owner", "analyst", "viewer"]


@router.get("")
async def get_organization_overview(
    ctx: TenantContext = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == ctx.organization.id)
        .order_by(Membership.created_at.asc())
    )
    rows = list((await db.execute(stmt)).all())
    plan_info = PLAN_LIMITS.get(ctx.organization.plan_tier, PLAN_LIMITS["free"])

    return {
        "organization": {
            "id": ctx.organization.id,
            "name": ctx.organization.name,
            "slug": ctx.organization.slug,
            "plan_tier": ctx.organization.plan_tier,
            "monthly_analysis_limit": ctx.organization.monthly_analysis_limit,
            "data_retention_days": ctx.organization.data_retention_days,
            "max_members": plan_info["max_members"],
            "max_pdf_pages": plan_info["max_pdf_pages"],
            "created_at": ctx.organization.created_at.isoformat(),
        },
        "current_user_role": ctx.role,
        "members": [
            {
                "membership_id": m.id,
                "user_id": u.id,
                "email": u.email,
                "full_name": u.full_name,
                "role": m.role,
                "created_at": m.created_at.isoformat(),
            }
            for m, u in rows
        ],
    }


@router.patch("")
async def update_organization_settings(
    payload: UpdateOrgSettingsRequest,
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    changes: dict = {}
    if payload.name is not None:
        ctx.organization.name = payload.name.strip()
        changes["name"] = ctx.organization.name
    if payload.data_retention_days is not None:
        ctx.organization.data_retention_days = payload.data_retention_days
        changes["data_retention_days"] = payload.data_retention_days

    if changes:
        db.add(
            AuditLog(
                organization_id=ctx.organization.id,
                user_id=ctx.user.id,
                action="org_settings_updated",
                resource_type="organization",
                resource_id=ctx.organization.id,
                metadata_json=changes,
            )
        )
        await db.commit()
        await db.refresh(ctx.organization)

    return {
        "id": ctx.organization.id,
        "name": ctx.organization.name,
        "data_retention_days": ctx.organization.data_retention_days,
        "plan_tier": ctx.organization.plan_tier,
    }


@router.post("/members", status_code=status.HTTP_201_CREATED)
async def invite_member(
    payload: InviteMemberRequest,
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    plan_info = PLAN_LIMITS.get(ctx.organization.plan_tier, PLAN_LIMITS["free"])
    current_count = int(
        (
            await db.execute(
                select(func.count(Membership.id)).where(
                    Membership.organization_id == ctx.organization.id
                )
            )
        ).scalar_one()
        or 0
    )
    if current_count >= plan_info["max_members"]:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                f"Limite de membros do plano '{ctx.organization.plan_tier}' atingido "
                f"({current_count}/{plan_info['max_members']}). Faça upgrade para adicionar mais membros."
            ),
        )

    email_norm = payload.email.lower().strip()
    user = (await db.execute(select(User).where(User.email == email_norm))).scalar_one_or_none()
    temp_password: str | None = None

    if user is None:
        temp_password = f"Temp!{secrets.token_urlsafe(8)}"
        user = User(
            email=email_norm,
            full_name=payload.full_name.strip(),
            password_hash=hash_password(temp_password),
        )
        db.add(user)
        await db.flush()

    existing_membership = (
        await db.execute(
            select(Membership).where(
                Membership.user_id == user.id,
                Membership.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if existing_membership:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Este usuário já faz parte do workspace.",
        )

    membership = Membership(
        user_id=user.id,
        organization_id=ctx.organization.id,
        role=payload.role,
    )
    db.add(membership)
    db.add(
        AuditLog(
            organization_id=ctx.organization.id,
            user_id=ctx.user.id,
            action="member_added",
            resource_type="membership",
            resource_id=membership.id,
            metadata_json={"invited_email": email_norm, "role": payload.role},
        )
    )
    await db.commit()
    await db.refresh(membership)

    return {
        "membership_id": membership.id,
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": membership.role,
        "temporary_password": temp_password,
    }


@router.patch("/members/{membership_id}")
async def update_member_role(
    membership_id: str,
    payload: UpdateMemberRoleRequest,
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    membership = (
        await db.execute(
            select(Membership).where(
                Membership.id == membership_id,
                Membership.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(status_code=404, detail="Membro não encontrado neste workspace.")

    if membership.role == "owner" and payload.role != "owner":
        owners_count = int(
            (
                await db.execute(
                    select(func.count(Membership.id)).where(
                        Membership.organization_id == ctx.organization.id,
                        Membership.role == "owner",
                    )
                )
            ).scalar_one()
            or 0
        )
        if owners_count <= 1:
            raise HTTPException(
                status_code=400,
                detail="Não é possível rebaixar o único proprietário (owner) do workspace.",
            )

    membership.role = payload.role
    await db.commit()
    return {"membership_id": membership.id, "role": membership.role}


@router.delete("/members/{membership_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    membership_id: str,
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    membership = (
        await db.execute(
            select(Membership).where(
                Membership.id == membership_id,
                Membership.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(status_code=404, detail="Membro não encontrado neste workspace.")

    if membership.role == "owner":
        owners_count = int(
            (
                await db.execute(
                    select(func.count(Membership.id)).where(
                        Membership.organization_id == ctx.organization.id,
                        Membership.role == "owner",
                    )
                )
            ).scalar_one()
            or 0
        )
        if owners_count <= 1:
            raise HTTPException(
                status_code=400,
                detail="Não é possível remover o único proprietário (owner) do workspace.",
            )

    await db.delete(membership)
    db.add(
        AuditLog(
            organization_id=ctx.organization.id,
            user_id=ctx.user.id,
            action="member_removed",
            resource_type="membership",
            resource_id=membership_id,
        )
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
