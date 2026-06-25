"""環境變數設定（pydantic-settings，讀取 .env）。"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- App ---
    app_env: str = "development"
    api_base_url: str = "http://localhost:8000"
    cors_origins: str = "http://localhost:3000"

    # --- Database ---
    database_url: str = "postgresql+asyncpg://design_trust:design_trust_dev@localhost:5432/design_trust"
    redis_url: str = "redis://localhost:6379/0"

    # --- Claude via Google Vertex AI ---
    # 認證走 GCP Application Default Credentials（gcloud auth application-default login），
    # 不需要 Anthropic API key。模型用裸 ID，與第一方相同。
    gcp_project_id: str = ""
    vertex_region: str = "global"  # global（建議）/ us / europe-west1 …
    claude_intent_model: str = "claude-sonnet-4-6"
    claude_reply_model: str = "claude-sonnet-4-6"

    # --- Line Messaging API ---
    line_channel_access_token: str = ""
    line_channel_secret: str = ""

    # --- Cloudflare R2 (S3 compatible) ---
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = "design-trust"
    r2_public_url: str = ""

    # --- Supabase Auth ---
    supabase_url: str = ""
    supabase_jwt_secret: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
