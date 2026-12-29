"""证据归档对象存储：优先 S3 兼容对象存储，未配置时落本地 data/objects。"""
from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any


class ObjectStore:
    def __init__(self, base_dir: str | Path | None = None) -> None:
        self.base_dir = Path(base_dir or os.environ.get("PITSENTINEL_OBJECT_DIR") or (Path(__file__).resolve().parent.parent / "data" / "objects"))
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.bucket = os.environ.get("PITSENTINEL_S3_BUCKET", "").strip()
        self.endpoint = os.environ.get("PITSENTINEL_S3_ENDPOINT", "").strip()
        self.access_key = os.environ.get("PITSENTINEL_S3_ACCESS_KEY", "").strip()
        self.secret_key = os.environ.get("PITSENTINEL_S3_SECRET_KEY", "").strip()
        self.region = os.environ.get("PITSENTINEL_S3_REGION", "us-east-1").strip() or "us-east-1"
        self.backend = "s3" if (self.bucket and self.endpoint) else "local"
        self._client = None
        self._error = ""

    @staticmethod
    def _safe_key(key: str) -> str:
        key = str(key).strip().lstrip("/")
        if not key or ".." in Path(key).parts:
            raise ValueError("非法对象键")
        return key

    def _get_client(self):
        if self._client is not None:
            return self._client
        import boto3
        from botocore.config import Config
        self._client = boto3.client(
            "s3", endpoint_url=self.endpoint or None,
            aws_access_key_id=self.access_key or None,
            aws_secret_access_key=self.secret_key or None,
            region_name=self.region,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}, connect_timeout=3, read_timeout=8),
        )
        return self._client

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> dict[str, Any]:
        key = self._safe_key(key)
        digest = hashlib.sha256(data).hexdigest()
        if self.backend == "s3":
            self._get_client().put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        else:
            path = self.base_dir / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return {
            "backend": self.backend, "key": key, "size": len(data), "sha256": digest,
            "content_type": content_type, "created_at": time.time(),
        }

    def get(self, key: str) -> bytes:
        key = self._safe_key(key)
        if self.backend == "s3":
            obj = self._get_client().get_object(Bucket=self.bucket, Key=key)
            return obj["Body"].read()
        return (self.base_dir / key).read_bytes()

    def list(self, prefix: str = "") -> list[dict[str, Any]]:
        prefix = str(prefix or "").lstrip("/")
        out: list[dict[str, Any]] = []
        if self.backend == "s3":
            paginator = self._get_client().get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                for obj in page.get("Contents", []):
                    lm = obj.get("LastModified")
                    out.append({
                        "backend": "s3", "key": obj["Key"], "size": int(obj.get("Size") or 0),
                        "last_modified": lm.timestamp() if lm is not None else 0.0,
                        "etag": str(obj.get("ETag") or "").strip('"'),
                    })
        else:
            base = self.base_dir
            for path in base.rglob("*"):
                if not path.is_file():
                    continue
                rel = path.relative_to(base).as_posix()
                if prefix and not rel.startswith(prefix):
                    continue
                st = path.stat()
                out.append({"backend": "local", "key": rel, "size": st.st_size, "last_modified": st.st_mtime, "etag": ""})
        out.sort(key=lambda x: x.get("last_modified") or 0, reverse=True)
        return out

    def status(self) -> dict[str, Any]:
        if self.backend == "s3":
            try:
                self._get_client().head_bucket(Bucket=self.bucket)
                ok, err = True, ""
            except Exception as exc:  # noqa: BLE001
                ok, err = False, f"{type(exc).__name__}: {exc}"[:200]
            return {"ok": ok, "backend": "s3", "bucket": self.bucket, "endpoint": self.endpoint, "error": err}
        return {"ok": self.base_dir.is_dir(), "backend": "local", "base_dir": str(self.base_dir), "error": self._error}
