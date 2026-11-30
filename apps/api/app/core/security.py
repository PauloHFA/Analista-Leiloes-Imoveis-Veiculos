import re
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from app.core.config import get_settings

CPF_REGEX = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_REGEX = re.compile(r"(?:\+?55\s?)?(?:\(?\d{2}\)?\s?)(?:9\d{4}|\d{4})-?\d{4}")


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(
    *,
    user_id: str,
    organization_id: str,
    role: str,
    expires_delta: timedelta | None = None,
) -> str:
    settings = get_settings()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.jwt_access_token_expire_minutes)
    )
    payload: dict[str, Any] = {
        "sub": user_id,
        "org": organization_id,
        "role": role,
        "type": "access",
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def create_share_token(
    *,
    organization_id: str,
    analysis_run_id: str,
    anonymize_pii: bool = True,
    expires_hours: int = 72,
) -> str:
    settings = get_settings()
    expire = datetime.now(timezone.utc) + timedelta(hours=expires_hours)
    payload: dict[str, Any] = {
        "type": "report_share",
        "org": organization_id,
        "run_id": analysis_run_id,
        "anonymize_pii": anonymize_pii,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
    )


def redact_pii_text(text: str) -> str:
    """Mascara dados pessoais comuns (CPF, e-mail, telefone) para exportação LGPD."""
    if not text:
        return text
    redacted = CPF_REGEX.sub("[CPF-OCULTADO-LGPD]", text)
    redacted = EMAIL_REGEX.sub("[EMAIL-OCULTADO-LGPD]", redacted)
    redacted = PHONE_REGEX.sub("[TELEFONE-OCULTADO-LGPD]", redacted)
    return redacted
