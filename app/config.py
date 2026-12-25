from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application configuration loaded from environment variables or `.env`."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    LLM_PROVIDER: str = "mock"

    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"

    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_MODEL: str = "gpt-4o-mini"

    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL: str = "claude-sonnet-4-5"

    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "qwen2.5:7b"

    DB_PATH: str = "data/enterprise_demo.db"
    SQL_DIALECT: str = "sqlite"
    SQL_MAX_ROWS: int = 100

    RAG_DB_PATH: str = "data/rag_index.db"
    EMBEDDING_PROVIDER: str = "local"
    RAG_CHUNK_SIZE: int = 450
    RAG_CHUNK_OVERLAP: int = 80

    ADMIN_API_KEY: str = ""

    @property
    def db_file_path(self) -> Path:
        """Resolve `DB_PATH` relative to the project root."""
        p = Path(self.DB_PATH)
        return p if p.is_absolute() else (PROJECT_ROOT / p)

    @property
    def rag_db_file_path(self) -> Path:
        """Resolve `RAG_DB_PATH` relative to the project root."""
        p = Path(self.RAG_DB_PATH)
        return p if p.is_absolute() else (PROJECT_ROOT / p)

    @property
    def active_provider(self) -> str:
        """Return normalized active LLM provider name."""
        provider = (self.LLM_PROVIDER or "mock").strip().lower()
        if provider == "gemini" and self.GEMINI_API_KEY.strip():
            return "gemini"
        if provider == "openai" and self.OPENAI_API_KEY.strip():
            return "openai"
        if provider == "anthropic" and self.ANTHROPIC_API_KEY.strip():
            return "anthropic"
        if provider == "ollama":
            return "ollama"
        return "mock"


settings = Settings()
