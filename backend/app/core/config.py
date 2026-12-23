"""Application configuration settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(ROOT_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "CrossBorder Copilot"
    app_secret_key: str = "dev-insecure-secret-change-in-production-32chars"
    login_rate_limit_max_attempts: int = 5
    login_rate_limit_window_seconds: int = 300
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Storage
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'crossborder.db').as_posix()}"
    redis_url: str = "redis://localhost:6379/0"
    skills_dir: str = str(ROOT_DIR / "skills")
    uploads_dir: str = str(BACKEND_DIR / "data" / "uploads")
    exports_dir: str = str(BACKEND_DIR / "data" / "exports")

    # Unified LLM Gateway defaults
    default_llm_provider: str = "ollama"
    default_llm_model: str = "qwen2.5:7b"
    default_embedding_provider: str = "ollama"
    default_embedding_model: str = "bge-m3:latest"
    llm_timeout_seconds: float = 45.0
    llm_max_retries: int = 2

    ollama_base_url: str = "http://localhost:11434"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    gemini_api_key: str = ""
    openai_compat_api_key: str = ""
    openai_compat_base_url: str = ""

    # Operational policies
    daily_report_cron: str = "0 8 * * *"
    cs_confidence_threshold: float = 0.72
    cs_auto_refund_max_usd: float = 0.0
    # Grounding gate: share of fact-bearing sentences in a reply that must be supported by
    # the cited chunks. Below this, the draft is escalated instead of delivered.
    cs_grounding_threshold: float = 0.7
    # Reply delivery retry (exponential backoff, no external queue dependency).
    cs_delivery_retry_base_seconds: int = 30
    cs_delivery_retry_max_seconds: int = 3600
    cs_delivery_max_attempts: int = 6
    cs_delivery_retry_interval_seconds: int = 60
    # Daily report webhook dispatch (outbound POST to DingTalk/Feishu/Slack).
    report_dispatch_retry_base_seconds: int = 60
    report_dispatch_retry_max_seconds: int = 3600
    report_dispatch_max_attempts: int = 5
    # Only https is allowed outbound by default; enable http for local test receivers.
    webhook_allow_http: bool = False
    # Outbound SSRF policy for custom LLM endpoints:
    # - fake-ip proxy range (198.18.0.0/15) is allowed ONLY for allowlisted cloud hosts when
    #   this flag is true (or in dev/test/local APP_ENV).
    # - MODEL_OUTBOUND_ALLOWED_HOSTS adds comma-separated hostnames (or leading-dot suffixes).
    outbound_allow_fake_ip_proxy: bool = False
    model_outbound_allowed_hosts: str = ""
    # ---------------- Marketplace listing publish ----------------
    # Empty string == NOT_CONFIGURED. A channel with any missing credential is refused before a
    # request is built, so no code path can "pretend to publish".
    publish_http_timeout_seconds: float = 20.0
    # Shopify Admin API
    shopify_shop_domain: str = ""  # e.g. acme-store.myshopify.com
    shopify_access_token: str = ""
    shopify_api_version: str = "2024-10"
    # Amazon SP-API
    sp_api_access_token: str = ""
    sp_api_seller_id: str = ""
    sp_api_marketplace_id: str = "ATVPDKIKX0DER"  # US marketplace
    sp_api_endpoint: str = "https://sellingpartnerapi-na.amazon.com"
    sp_api_product_type: str = "PRODUCT"
    # TikTok Shop
    tiktok_access_token: str = ""
    tiktok_shop_endpoint: str = "https://open-api.tiktokglobalshop.com"
    tiktok_category_id: str = ""
    tiktok_warehouse_id: str = ""
    # eBay
    ebay_access_token: str = ""
    ebay_endpoint: str = "https://api.ebay.com"
    ebay_content_language: str = "en-US"
    simulated_mode_banner: bool = True
    jwt_expire_minutes: int = 60 * 24

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def model_outbound_allowed_host_set(self) -> set[str]:
        return {h.strip().lower() for h in self.model_outbound_allowed_hosts.split(",") if h.strip()}

    @property
    def resolved_skills_dir(self) -> Path:
        p = Path(self.skills_dir)
        return p if p.is_absolute() else (ROOT_DIR / p).resolve()

    @property
    def resolved_uploads_dir(self) -> Path:
        p = Path(self.uploads_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def resolved_exports_dir(self) -> Path:
        p = Path(self.exports_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()
