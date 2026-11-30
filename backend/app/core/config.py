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
    simulated_mode_banner: bool = True
    jwt_expire_minutes: int = 60 * 24

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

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
