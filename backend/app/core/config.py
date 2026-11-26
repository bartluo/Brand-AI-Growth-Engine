"""应用配置：全部来自环境变量，代码中不允许出现任何真实密钥。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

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

    @property
    def valid_api_keys(self) -> list[str]:
        return [k.strip() for k in self.api_keys.split(",") if k.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
