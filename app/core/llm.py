import logging
from typing import Optional
from langchain_core.language_models.chat_models import BaseChatModel

from app.core.config import settings

logger = logging.getLogger(__name__)


class LLMFactory:
    @staticmethod
    def create_llm(
        provider: Optional[str] = None,
        model_name: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> BaseChatModel:
        active_provider = (provider or settings.LLM_PROVIDER).lower()
        active_model = model_name or settings.LLM_MODEL
        active_temperature = (
            temperature if temperature is not None else settings.LLM_TEMPERATURE
        )
        active_max_tokens = (
            max_tokens if max_tokens is not None else settings.LLM_MAX_TOKENS
        )

        logger.info(
            f"Initializing LLM: provider={active_provider}, model={active_model}, "
            f"temperature={active_temperature}"
        )

        if active_provider == "google":
            if not settings.GOOGLE_API_KEY:
                raise ValueError(
                    "GOOGLE_API_KEY is not set. Please set it in your environment or .env file."
                )
            try:
                from langchain_google_genai import ChatGoogleGenerativeAI

                return ChatGoogleGenerativeAI(
                    model=active_model,
                    google_api_key=settings.GOOGLE_API_KEY,
                    temperature=active_temperature,
                    max_output_tokens=active_max_tokens,
                )
            except ImportError as e:
                raise ImportError(
                    "langchain-google-genai is required for Google provider. "
                    "Install it via `pip install langchain-google-genai`."
                ) from e

        elif active_provider == "openai":
            if not settings.OPENAI_API_KEY:
                raise ValueError(
                    "OPENAI_API_KEY is not set. Please set it in your environment or .env file."
                )
            try:
                from langchain_openai import ChatOpenAI

                return ChatOpenAI(
                    model=active_model,
                    api_key=settings.OPENAI_API_KEY,
                    temperature=active_temperature,
                    max_tokens=active_max_tokens,
                )
            except ImportError as e:
                raise ImportError(
                    "langchain-openai is required for OpenAI provider. "
                    "Install it via `pip install langchain-openai`."
                ) from e

        elif active_provider == "groq":
            if not settings.GROQ_API_KEY:
                raise ValueError(
                    "GROQ_API_KEY is not set. Please set it in your environment or .env file."
                )
            try:
                from langchain_groq import ChatGroq

                return ChatGroq(
                    model=active_model,
                    api_key=settings.GROQ_API_KEY,
                    temperature=active_temperature,
                    max_tokens=active_max_tokens,
                )
            except ImportError:
                try:
                    from langchain_openai import ChatOpenAI

                    return ChatOpenAI(
                        model=active_model,
                        api_key=settings.GROQ_API_KEY,
                        base_url=settings.GROQ_BASE_URL,
                        temperature=active_temperature,
                        max_tokens=active_max_tokens,
                    )
                except ImportError as e:
                    raise ImportError(
                        "langchain-groq or langchain-openai is required for Groq provider. "
                        "Install via `pip install langchain-groq` or `pip install langchain-openai`."
                    ) from e

        elif active_provider == "ollama":
            try:
                from langchain_community.chat_models import ChatOllama

                return ChatOllama(
                    model=active_model,
                    base_url=settings.OLLAMA_BASE_URL,
                    temperature=active_temperature,
                )
            except ImportError as e:
                raise ImportError(
                    "langchain-community is required for Ollama provider. "
                    "Install it via `pip install langchain-community`."
                ) from e

        else:
            raise ValueError(
                f"Unsupported LLM provider '{active_provider}'. Supported: 'google', 'openai', 'ollama'."
            )


_cached_llm: Optional[BaseChatModel] = None


def get_llm(reload: bool = False) -> BaseChatModel:
    global _cached_llm
    if _cached_llm is None or reload:
        _cached_llm = LLMFactory.create_llm()
    return _cached_llm
