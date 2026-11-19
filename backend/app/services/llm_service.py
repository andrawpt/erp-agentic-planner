import logging
from typing import Dict, Any
from langchain_core.messages import SystemMessage, HumanMessage

from app.core.config import settings
from app.core.llm import LLMFactory, get_llm
from app.schemas.llm import LLMPromptRequest, LLMPromptResponse, LLMInfoResponse

logger = logging.getLogger(__name__)


class LLMService:
    def get_info(self) -> LLMInfoResponse:
        key_configured = False
        if settings.LLM_PROVIDER in ("nvidia", "nvidia_nim"):
            key_configured = bool(settings.NVIDIA_API_KEY)
        elif settings.LLM_PROVIDER == "google":
            key_configured = bool(settings.GOOGLE_API_KEY)
        elif settings.LLM_PROVIDER == "groq":
            key_configured = bool(settings.GROQ_API_KEY)
        elif settings.LLM_PROVIDER in ("openrouter", "open_router"):
            key_configured = bool(settings.OPENROUTER_API_KEY or settings.OPENAI_API_KEY)
        elif settings.LLM_PROVIDER == "openai":
            key_configured = bool(settings.OPENAI_API_KEY)
        elif settings.LLM_PROVIDER == "ollama":
            key_configured = True

        return LLMInfoResponse(
            provider=settings.LLM_PROVIDER,
            model=settings.LLM_MODEL,
            temperature=settings.LLM_TEMPERATURE,
            max_tokens=settings.LLM_MAX_TOKENS,
            is_api_key_configured=key_configured,
        )

    async def generate_response(self, request: LLMPromptRequest) -> LLMPromptResponse:
        if request.temperature is not None or request.max_tokens is not None:
            llm = LLMFactory.create_llm(
                temperature=request.temperature,
                max_tokens=request.max_tokens,
            )
        else:
            llm = get_llm()

        messages = []
        if request.system_prompt:
            messages.append(SystemMessage(content=request.system_prompt))
        messages.append(HumanMessage(content=request.prompt))

        logger.info(f"Generating LLM response using {settings.LLM_PROVIDER}:{settings.LLM_MODEL}")

        response = await llm.ainvoke(messages)
        metadata: Dict[str, Any] = getattr(response, "response_metadata", {}) or {}

        return LLMPromptResponse(
            provider=settings.LLM_PROVIDER,
            model=settings.LLM_MODEL,
            content=str(response.content),
            metadata=metadata,
        )


llm_service = LLMService()
