import hashlib
from pathlib import Path
from typing import Protocol

import boto3
from botocore.exceptions import ClientError

from app.core.config import get_settings


class PrivateStorageBackend(Protocol):
    def put_bytes(self, key: str, data: bytes, content_type: str = "application/pdf") -> str: ...
    def get_bytes(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def exists(self, key: str) -> bool: ...


class LocalPrivateStorage:
    """Armazenamento local isolado por tenant (desenvolvimento/testes sem Docker)."""

    def __init__(self, base_dir: str) -> None:
        self.base_path = Path(base_dir).resolve()
        self.base_path.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, key: str) -> Path:
        clean = key.lstrip("/").replace("\\", "/")
        target = (self.base_path / clean).resolve()
        if not str(target).startswith(str(self.base_path)):
            raise ValueError("Chave de storage inválida (path traversal bloqueado).")
        return target

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/pdf") -> str:
        path = self._safe_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def get_bytes(self, key: str) -> bytes:
        path = self._safe_path(key)
        if not path.exists():
            raise FileNotFoundError(f"Arquivo não encontrado no storage: {key}")
        return path.read_bytes()

    def delete(self, key: str) -> None:
        path = self._safe_path(key)
        if path.exists():
            path.unlink()

    def exists(self, key: str) -> bool:
        return self._safe_path(key).exists()


class S3PrivateStorage:
    """Armazenamento privado S3 / MinIO / Cloudflare R2 para produção e Docker."""

    def __init__(self) -> None:
        settings = get_settings()
        self.bucket = settings.s3_bucket_name
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url or None,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
        )

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/pdf") -> str:
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )
        return key

    def get_bytes(self, key: str) -> bytes:
        response = self.client.get_object(Bucket=self.bucket, Key=key)
        return response["Body"].read()

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_tenant_storage_key(organization_id: str, lot_id: str, doc_id: str, filename: str) -> str:
    safe_name = "".join(c if c.isalnum() or c in "._-" else "_" for c in filename)[:120]
    return f"tenants/{organization_id}/lots/{lot_id}/{doc_id}_{safe_name}"


def get_storage_backend() -> PrivateStorageBackend:
    settings = get_settings()
    if settings.storage_backend == "s3":
        return S3PrivateStorage()
    return LocalPrivateStorage(settings.local_storage_dir)
