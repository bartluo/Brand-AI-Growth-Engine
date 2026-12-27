"""应用配置：全部来自环境变量，代码中不允许出现任何真实密钥。"""
from __future__ import annotations

import base64
import binascii
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _discover_env_file() -> str:
    """自动查找 .env：优先 CWD，然后父目录（backend 启动时 .env 在项目根目录）。"""
    cwd_env = Path(".env")
    if cwd_env.is_file():
        return str(cwd_env.resolve())
    parent_env = Path("..") / ".env"
    if parent_env.is_file():
        return str(parent_env.resolve())
    return str(cwd_env.resolve())  # 返回路径让 pydantic 报错或用默认


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_discover_env_file(), env_file_encoding="utf-8", extra="ignore")

    app_env: str = "dev"
    log_level: str = "INFO"

    postgres_user: str = "bage"
    postgres_password: str = "bage_dev_password"
    postgres_db: str = "bage"
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432

    redis_url: str = "redis://127.0.0.1:6379"

    upload_dir: str = "./storage/uploads"

    # 仅本地验收允许抓取 127.0.0.1 测试站点；生产环境必须保持 false
    audit_allow_private: bool = False

    embedding_provider: str = "local-hashing"
    embedding_dim: int = 384
    embedding_base_url: str = ""
    embedding_model: str = ""
    embedding_api_key: str = ""

    llm_provider: str = "none"
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def upload_path(self) -> Path:
        p = Path(self.upload_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    # ===== API 鉴权（阶段 9）=====
    # 生产必须 REQUIRE_API_KEY=true；密钥经环境变量注入，逗号分隔多把密钥
    require_api_key: bool = Field(default=False)
    api_keys: str = Field(default="")

    # ===== 阶段 16.1：API Key 收敛策略 =====
    # 启用数据库型 API Key（带 org/brand/permission 作用域，推荐主路径）
    api_key_db_enabled: bool = Field(default=True)
    # 旧的 .env 静态 API Key 是否保留全量品牌访问能力。
    # False（默认，收敛）= 静态 key 不再跨品牌放行，仅作为最小权限降级，生产强制 False。
    env_api_key_full_access: bool = Field(default=False)

    @property
    def valid_api_keys(self) -> list[str]:
        return [k.strip() for k in self.api_keys.split(",") if k.strip()]

    # ===== RBAC 鉴权（阶段 15）=====
    # JWT secret：**必须**在生产注入真实值，默认值仅用于本地开发
    jwt_secret: str = Field(default="dev-insecure-jwt-secret-change-me")
    jwt_algorithm: str = Field(default="HS256")
    jwt_access_token_expire_minutes: int = Field(default=60)
    jwt_refresh_token_expire_days: int = Field(default=30)
    # P1-10E-R1：ARQ 任务签名专用密钥，禁止复用 JWT_SECRET；
    # 生产必须显式注入独立随机值，否则启动校验失败。
    queue_job_signing_secret: str = Field(
        default="dev-insecure-queue-signing-secret-change-me"
    )
    queue_job_ttl_seconds: int = Field(default=1800)
    # RBAC 严格模式：true = 强制 JWT 权限检查；false = 开发宽松模式（允许 API Key / 无鉴权）
    rbac_strict: bool = Field(default=False)

    # ===== P4-M35：系统身份（Ed25519 签发私钥）=====
    # 生产必须注入独立私钥（base64 Ed25519）；Worker 只持数据库公钥验签。
    # 默认空 = 系统身份签发不可用（fail-closed），不提供弱默认值。
    system_identity_private_key: str = Field(default="")
    # 系统任务凭证的默认签发主体（必须已登记为 active SystemIdentity 记录）
    system_identity_subject: str = Field(default="")
    # 系统任务默认操作 scope（逗号分隔；仅当任务未显式指定时使用）
    system_identity_operations: str = Field(default="")

    # ===== P4-M35：JWT 吊销 / jti =====
    # 是否启用 jti + token_version 吊销检查（生产强制 true）
    jwt_revocation_enabled: bool = Field(default=True)

    # ===== P4-M35：n8n webhook 签名 =====
    # n8n 回调专用 HMAC 密钥；生产必须非空，缺失时回调拒绝（fail-closed）
    n8n_webhook_secret: str = Field(default="")
    # n8n 实例地址（后端监控/探活用；仅用于状态展示，不强制要求在线）
    n8n_api_url: str = Field(default="")
    n8n_api_key: str = Field(default="")

    # ===== P4-M07-WP1：WordPress 发布连接器 =====
    # 发布站点凭证（Application Password）的服务端加密密钥；
    # 生产必须显式注入独立随机值，默认值仅用于本地开发。
    publishing_credential_encryption_key: str = Field(
        default="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    )
    # 仅本地验收允许连接 127.0.0.1 测试站点；生产必须保持 false（SSRF 防护）
    publishing_allow_private: bool = Field(default=False)
    publishing_connect_timeout_seconds: float = Field(default=10.0)
    publishing_read_timeout_seconds: float = Field(default=30.0)
    # 真实 WordPress 集成测试入口（默认跳过；凭证不得写入仓库）
    wp_test_site_url: str = Field(default="")
    wp_test_username: str = Field(default="")
    wp_test_application_password: str = Field(default="")

    # ===== P4-M12：Google Search Console / GA4 只读数据接入 =====
    # OAuth 客户端凭证只能由服务端环境变量注入，绝不下发浏览器；
    # 未配置时连接管理与授权流程仍可测试，但会明确标记"生产授权未验证"。
    google_oauth_client_id: str = Field(default="")
    google_oauth_client_secret: str = Field(default="")
    google_oauth_redirect_uri: str = Field(default="")
    google_oauth_authorize_endpoint: str = Field(
        default="https://accounts.google.com/o/oauth2/v2/auth"
    )
    google_oauth_token_endpoint: str = Field(default="https://oauth2.googleapis.com/token")
    # Search Console 站点属性列表 / 搜索分析查询
    google_search_console_endpoint: str = Field(
        default="https://searchconsole.googleapis.com/webmasters/v3"
    )
    # GA4 Data API runReport
    google_analytics_data_endpoint: str = Field(
        default="https://analyticsdata.googleapis.com/v1beta"
    )
    analytics_http_timeout_seconds: float = Field(default=20.0)
    # 单次同步最多翻多少页（防止配额被单次任务吃光）
    analytics_sync_max_pages: int = Field(default=20)
    # Search Console 数据延迟较高：默认回补最近 N 天
    analytics_sync_default_days: int = Field(default=3)
    # 同一同步任务内部最多尝试次数（受控重试，不无限重试）
    analytics_sync_max_attempts: int = Field(default=3)

    @property
    def google_oauth_configured(self) -> bool:
        """OAuth 是否具备真实可用配置（false 时不得声称已完成授权）。"""
        return bool(
            self.google_oauth_client_id
            and self.google_oauth_client_secret
            and self.google_oauth_redirect_uri
        )

    # ===== CORS（阶段 17 生产加固）=====
    # 逗号分隔的允许来源；默认仅本地开发
    cors_origins_raw: str = Field(default="http://localhost:3000,http://127.0.0.1:3000")

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins_raw.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in ("prod", "production")

    @property
    def system_identity_operation_list(self) -> list[str]:
        """解析系统任务默认操作 scope（逗号分隔 → 列表，空返回空列表）。"""
        return [o.strip() for o in self.system_identity_operations.split(",") if o.strip()]

    def _extract_redis_password(self) -> str | None:
        """从 redis_url 提取密码（无密码返回 ''；URL 解析失败返回 None）。

        支持 redis://:password@host:port/db 与 rediss:// 形式。
        """
        try:
            parsed = urlparse(self.redis_url)
            if parsed.username is not None:
                return parsed.password or ""
            # redis://:pass@host 形式：username 为 None 时从 netloc 提取密码
            if parsed.netloc.startswith(":"):
                rest = parsed.netloc[1:]
                pw = rest.split("@", 1)[0]
                return pw if pw else ""
            return ""
        except (ValueError, AttributeError):
            return None

    def validate_production(self) -> list[str]:
        """生产环境启动前校验，返回错误列表（空列表 = 通过）。

        fail-closed 原则：任一安全项不满足（含变量缺失导致的默认宽松）都拒绝启动。
        错误消息故意不输出实际值，避免在日志/响应中泄露敏感信息。
        """
        errors: list[str] = []
        if not self.is_production:
            return errors
        # 必须：JWT_SECRET 不能用默认值
        if self.jwt_secret == "dev-insecure-jwt-secret-change-me":
            errors.append("生产环境必须设置 JWT_SECRET（不能用默认值）")
        # 必须：队列签名密钥独立于 JWT，且不能是默认值
        if (not self.queue_job_signing_secret
                or self.queue_job_signing_secret == "dev-insecure-queue-signing-secret-change-me"):
            errors.append("生产环境必须设置 QUEUE_JOB_SIGNING_SECRET（不能为空或默认值）")
        if self.queue_job_signing_secret == self.jwt_secret:
            errors.append("QUEUE_JOB_SIGNING_SECRET 不得与 JWT_SECRET 相同")
        # 必须：DB 密码不能空、不能用已知开发默认值、不能用弱占位符
        _WEAK_DB_PASSWORDS = frozenset({
            "", "bage_dev_password", "password", "changeme", "changeme123",
            "dev", "development", "test", "testing", "123456", "postgres",
        })
        pw = (self.postgres_password or "").strip()
        if pw == "":
            errors.append("生产环境必须设置非空 POSTGRES_PASSWORD")
        elif pw.lower() in _WEAK_DB_PASSWORDS:
            errors.append("生产环境 POSTGRES_PASSWORD 不能使用已知开发默认值或弱占位符")
        # R1（P1）：Redis 密码必须强制配置——生产 redis_url 必须携带非空、非弱密码。
        # 缺失或默认值一律拒绝启动，防止生产 Redis 无鉴权或弱鉴权。
        redis_pw = self._extract_redis_password()
        if redis_pw is None or redis_pw == "":
            errors.append("生产环境必须设置带密码的 REDIS_URL（redis://:密码@host:port，禁止无鉴权）")
        elif redis_pw.lower() in _WEAK_DB_PASSWORDS:
            errors.append("生产环境 REDIS_URL 密码不能使用已知开发默认值或弱占位符")
        # 必须：REQUIRE_API_KEY=true
        if not self.require_api_key:
            errors.append("生产环境必须 REQUIRE_API_KEY=true")
        # rbac_strict 为布尔字段：变量缺失时默认 False，这里同时拦截"缺失"与"显式 false"
        if self.rbac_strict is not True:
            errors.append("生产环境必须 RBAC_STRICT=true（缺失或 false 均拒绝启动）")
        if self.env_api_key_full_access:
            errors.append("生产环境禁止 ENV_API_KEY_FULL_ACCESS=true（静态 Key 不得跨品牌全量放行）")
        # 必须：发布凭证密钥为非默认、有效的 32 字节 base64url
        key = self.publishing_credential_encryption_key
        try:
            decoded = base64.b64decode(key.translate(str.maketrans('-_', '+/')), validate=True)
            valid_key = len(decoded) == 32 and base64.urlsafe_b64encode(decoded).decode() == key
        except (ValueError, binascii.Error):
            valid_key = False
        if not valid_key or key == "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=":
            errors.append("生产环境必须设置有效的 32 字节 base64url PUBLISHING_CREDENTIAL_ENCRYPTION_KEY（禁止默认值）")
        if self.publishing_allow_private:
            errors.append("生产环境禁止 PUBLISHING_ALLOW_PRIVATE=true（SSRF 防护必须开启）")
        if "*" in self.cors_origins:
            errors.append("生产环境 CORS 不允许通配符 *")
        if "http://localhost" in self.cors_origins_raw or "http://127.0.0.1" in self.cors_origins_raw:
            errors.append("生产环境 CORS 不应包含 localhost")
        # 必须：系统身份私钥非空（Ed25519，base64）
        if not self.system_identity_private_key:
            errors.append("生产环境必须设置 SYSTEM_IDENTITY_PRIVATE_KEY（系统身份签发私钥）")
        # 必须：系统身份签发主体非空（凭证 subject 不可由任意字符串决定）
        if not self.system_identity_subject:
            errors.append("生产环境必须设置 SYSTEM_IDENTITY_SUBJECT（系统任务签发主体）")
        # 必须：系统身份操作 scope 非空（scope 默认拒绝）
        if not self.system_identity_operation_list:
            errors.append("生产环境必须设置 SYSTEM_IDENTITY_OPERATIONS（系统任务操作 scope 非空）")
        # 必须：JWT 吊销启用
        if not self.jwt_revocation_enabled:
            errors.append("生产环境必须 JWT_REVOCATION_ENABLED=true")
        # 必须：n8n webhook 签名密钥非空
        if not self.n8n_webhook_secret:
            errors.append("生产环境必须设置 N8N_WEBHOOK_SECRET（n8n 回调签名密钥）")
        return errors


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
