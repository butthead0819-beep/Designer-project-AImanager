"""環境變數設定（pydantic-settings，讀取 .env）。"""
import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_TUNNEL_URL_FILE = Path("~/Library/Logs/DesignTrust/web_tunnel_url.txt").expanduser()


def resolve_web_base_url() -> str:
    """Return the web base URL for setup-wizard links.

    Priority: WEB_BASE_URL env var → settings.web_base_url → tunnel URL file.
    Raises RuntimeError if none resolves to a non-empty value — never falls back
    to localhost or silently returns an empty string.
    """
    # env var takes precedence over pydantic field (avoids lru_cache stale reads)
    from_env = os.environ.get("WEB_BASE_URL", "").strip()
    if from_env:
        return from_env.rstrip("/")
    from_settings = settings.web_base_url.strip()
    if from_settings:
        return from_settings.rstrip("/")
    if _TUNNEL_URL_FILE.exists():
        from_file = _TUNNEL_URL_FILE.read_text().strip()
        if from_file:
            return from_file.rstrip("/")
    raise RuntimeError(
        "web_base_url 未設定：請設環境變數 WEB_BASE_URL 或在 "
        f"{_TUNNEL_URL_FILE} 寫入 Cloudflare tunnel 網址後重試。"
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- App ---
    app_env: str = "development"
    api_base_url: str = "http://localhost:8000"
    # 前台公開網址（業主追蹤頁、變更單確認連結用）；空字串時推播不附連結。
    web_base_url: str = ""
    cors_origins: str = "http://localhost:3000"

    # --- Database ---
    database_url: str = "postgresql+asyncpg://design_trust:design_trust_dev@localhost:5432/design_trust"
    redis_url: str = "redis://localhost:6379/0"

    # --- Gemini（Google AI Studio）---
    # AI Studio 的 API key（generativelanguage），不需 GCP 專案 / Vertex 配額。
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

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
    supabase_jwt_secret: str = ""  # 保留(目前改用 REST 驗證,不需此值)
    supabase_anon_key: str = ""    # publishable / anon key，後端驗 token 當 apikey 用

    # --- RBAC ---
    # False(預設)保留 demo passthrough；True 且 staff 未對應帳號時回 403。
    # 上線前先用 scripts/seed_staff_emails.py 對齊 email，再將此開關打開。
    rbac_enforce: bool = False

    # --- Owner message sanitizer ---
    # Rewrite outbound owner text through Gemini company-voice prompt (實際/專業/誠信).
    # Set SANITIZE_OWNER_MESSAGES=false for crew E2E tests or when Gemini key is absent.
    sanitize_owner_messages: bool = True

    # --- Fragment merge ---
    # Silence window (seconds) before buffered fragments are processed as one combined message.
    fragment_merge_seconds: float = 8.0

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
