import os
from typing import List, Literal, Optional
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def resolve_simple_erp_path() -> str:
    env_val = os.getenv("SIMPLE_ERP_PATH")
    if env_val and os.path.exists(env_val):
        return env_val
    for cand in ["../../Simple-ERP", "../Simple-ERP", "Simple-ERP"]:
        if os.path.isdir(os.path.abspath(cand)):
            return os.path.abspath(cand)
    return os.path.abspath("../../Simple-ERP")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    PROJECT_NAME: str = "ERP Agentic Planner"
    ENVIRONMENT: str = "development"
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    API_V1_PREFIX: str = "/api/v1"
    CORS_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]

    LLM_PROVIDER: str = "groq"
    LLM_MODEL: str = "llama-3.3-70b-versatile"
    LLM_TEMPERATURE: float = 0.2
    LLM_MAX_TOKENS: Optional[int] = 24576

    GOOGLE_API_KEY: Optional[str] = Field(default=None)
    OPENAI_API_KEY: Optional[str] = Field(default=None)
    GROQ_API_KEY: Optional[str] = Field(default=None)
    OPENROUTER_API_KEY: Optional[str] = Field(default=None)

    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    OPENROUTER_REASONING_MAX_TOKENS: Optional[int] = 2048

    SIMPLE_ERP_PATH: str = resolve_simple_erp_path()
    RAG_DATA_DIR: str = os.getenv("RAG_DATA_DIR", "data")


settings = Settings()
