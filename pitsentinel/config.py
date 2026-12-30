"""核心运行配置（参考 fastapi-full-stack-template 的 pydantic-settings BaseSettings）。"""
from __future__ import annotations

import os
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class CoreSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PITSENTINEL_", extra="ignore", case_sensitive=False)

    db: str = "pitsentinel.db"
    data_dir: str = "data"
    cors_origins: str = "*"
    evidence_min_interval_s: float = Field(default=2.0, ge=0.0)
    production: bool = False
    allow_open_auth: bool = True
    camera_jpeg_quality: int = Field(default=72, ge=10, le=95)
    clip_fps: float = Field(default=10.0, gt=0.0, le=60.0)
    clip_pre_seconds: float = Field(default=3.0, ge=0.0, le=60.0)
    clip_post_seconds: float = Field(default=5.0, ge=0.0, le=120.0)
    rtsp_reconnect_attempts: int = Field(default=3, ge=0, le=50)
    rtsp_reconnect_delay_s: float = Field(default=2.0, ge=0.0, le=60.0)

    @field_validator("cors_origins")
    @classmethod
    def _clean_origins(cls, value: str) -> str:
        return ",".join(o.strip() for o in str(value or "").split(",") if o.strip()) or "*"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()] or ["*"]

    def resolve(self, path: str, base_dir: Path) -> str:
        p = Path(path)
        return str(p if p.is_absolute() else (base_dir / p).resolve())

    def security_warnings(self, *, open_auth_active: bool) -> list[str]:
        """生产模式下暴露危险默认配置时给出可观测告警（不阻断演示默认）。"""
        if not self.production:
            return []
        warnings: list[str] = []
        if open_auth_active:
            warnings.append("生产模式仍启用匿名管理员（PITSENTINEL_AUTH_MODE=open），请切换为 token/oidc 并设置 PITSENTINEL_ALLOW_OPEN_AUTH=false")
        if "*" in self.cors_origin_list:
            warnings.append("生产模式 CORS 仍为 *，请通过 PITSENTINEL_CORS_ORIGINS 配置明确来源白名单")
        return warnings

    def startup_security_errors(self, *, open_auth_active: bool, auth_error: str = "") -> list[str]:
        """生产模式严格启动检查：返回会阻断启动的安全配置错误（演示默认不启用）。"""
        if not self.production:
            return []
        errors: list[str] = []
        if open_auth_active:
            errors.append("生产模式禁止匿名管理员：请配置 PITSENTINEL_RBAC_KEYS / PITSENTINEL_JWT_SECRET / PITSENTINEL_OIDC_* 之一，并显式配置 PITSENTINEL_ALLOW_OPEN_AUTH=false")
        if "*" in self.cors_origin_list:
            errors.append("生产模式禁止 CORS 通配符 *：请通过 PITSENTINEL_CORS_ORIGINS 配置明确来源白名单（逗号分隔）")
        if auth_error:
            errors.append(f"鉴权配置无效：{auth_error}")
        jwt_secret = os.environ.get("PITSENTINEL_JWT_SECRET", "").strip()
        if jwt_secret and (len(jwt_secret) < 32 or jwt_secret.lower() in {"secret", "changeme", "test", "pitsentinel"}):
            errors.append("PITSENTINEL_JWT_SECRET 过弱：生产模式要求至少 32 个字符的随机密钥")
        return errors
