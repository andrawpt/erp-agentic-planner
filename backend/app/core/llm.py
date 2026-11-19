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
            if active_model.startswith("google/"):
                active_model = active_model.split("/", 1)[1]
            if not settings.GOOGLE_API_KEY:
                raise ValueError(
                    "GOOGLE_API_KEY is not set. Please set it in your environment or .env file."
                )
            try:
                from langchain_google_genai import ChatGoogleGenerativeAI

                primary_llm = ChatGoogleGenerativeAI(
                    model=active_model,
                    google_api_key=settings.GOOGLE_API_KEY,
                    temperature=active_temperature,
                    max_output_tokens=active_max_tokens or 8192,
                    max_retries=3,
                )

                # Automatic fallback chain if the primary model encounters 503 UNAVAILABLE / high demand
                candidate_fallbacks = ["gemini-3.6-flash", "gemini-flash-latest", "gemini-3.8-flash"]
                fallback_models = [m for m in candidate_fallbacks if m != active_model]

                fallbacks = [
                    ChatGoogleGenerativeAI(
                        model=fb_model,
                        google_api_key=settings.GOOGLE_API_KEY,
                        temperature=active_temperature,
                        max_output_tokens=active_max_tokens or 16384,
                        max_retries=2,
                    )
                    for fb_model in fallback_models
                ]

                return primary_llm.with_fallbacks(fallbacks)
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
            groq_max_tokens = min(active_max_tokens or 8192, 8192)
            try:
                from langchain_groq import ChatGroq

                return ChatGroq(
                    model=active_model,
                    api_key=settings.GROQ_API_KEY,
                    temperature=active_temperature,
                    max_tokens=groq_max_tokens,
                )
            except ImportError:
                try:
                    from langchain_openai import ChatOpenAI

                    return ChatOpenAI(
                        model=active_model,
                        api_key=settings.GROQ_API_KEY,
                        base_url=settings.GROQ_BASE_URL,
                        temperature=active_temperature,
                        max_tokens=groq_max_tokens,
                    )
                except ImportError as e:
                    raise ImportError(
                        "langchain-groq or langchain-openai is required for Groq provider. "
                        "Install via `pip install langchain-groq` or `pip install langchain-openai`."
                    ) from e

        elif active_provider in ("openrouter", "open_router"):
            if active_model.startswith("gemini-"):
                active_model = f"google/{active_model}"
            api_key = settings.OPENROUTER_API_KEY or settings.OPENAI_API_KEY
            if not api_key:
                raise ValueError(
                    "OPENROUTER_API_KEY is not set. Please set it in your environment or .env file."
                )
            try:
                from langchain_openai import ChatOpenAI

                extra_body = {}
                if settings.OPENROUTER_REASONING_MAX_TOKENS is not None:
                    extra_body["reasoning"] = {
                        "max_tokens": settings.OPENROUTER_REASONING_MAX_TOKENS
                    }

                openrouter_max_tokens = max(active_max_tokens or 24576, 24576)

                return ChatOpenAI(
                    model=active_model,
                    api_key=api_key,
                    base_url=settings.OPENROUTER_BASE_URL,
                    temperature=active_temperature,
                    max_tokens=openrouter_max_tokens,
                    extra_body=extra_body if extra_body else None,
                    default_headers={
                        "HTTP-Referer": "http://localhost:5173",
                        "X-Title": settings.PROJECT_NAME,
                    },
                )
            except ImportError as e:
                raise ImportError(
                    "langchain-openai is required for OpenRouter provider. "
                    "Install via `pip install langchain-openai`."
                ) from e

        elif active_provider in ("nvidia", "nvidia_nim"):
            api_key = settings.NVIDIA_API_KEY
            if not api_key:
                raise ValueError(
                    "NVIDIA_API_KEY is not set. Please set it in your environment or .env file."
                )
            try:
                from langchain_openai import ChatOpenAI

                return ChatOpenAI(
                    model=active_model,
                    api_key=api_key,
                    base_url=settings.NVIDIA_BASE_URL,
                    temperature=active_temperature,
                    max_tokens=active_max_tokens or 16384,
                )
            except ImportError as e:
                raise ImportError(
                    "langchain-openai is required for NVIDIA NIM provider. "
                    "Install via `pip install langchain-openai`."
                ) from e

        elif active_provider == "ollama":
            try:
                from langchain_ollama import ChatOllama

                return ChatOllama(
                    model=active_model,
                    base_url=settings.OLLAMA_BASE_URL,
                    temperature=active_temperature,
                )
            except ImportError:
                try:
                    from langchain_community.chat_models import ChatOllama

                    return ChatOllama(
                        model=active_model,
                        base_url=settings.OLLAMA_BASE_URL,
                        temperature=active_temperature,
                    )
                except ImportError:
                    try:
                        from langchain_openai import ChatOpenAI

                        return ChatOpenAI(
                            model=active_model,
                            api_key="ollama",
                            base_url=f"{settings.OLLAMA_BASE_URL.rstrip('/')}/v1",
                            temperature=active_temperature,
                            max_tokens=active_max_tokens,
                        )
                    except ImportError as e:
                        raise ImportError(
                            "langchain-ollama, langchain-community, or langchain-openai is required for Ollama provider."
                        ) from e

        else:
            raise ValueError(
                f"Unsupported LLM provider '{active_provider}'. Supported: 'nvidia', 'google', 'openai', 'groq', 'openrouter', 'ollama'."
            )


_cached_llm: Optional[BaseChatModel] = None


def get_llm(reload: bool = False) -> BaseChatModel:
    global _cached_llm
    if _cached_llm is None or reload:
        _cached_llm = LLMFactory.create_llm()
    return _cached_llm
