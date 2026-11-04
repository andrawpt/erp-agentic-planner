from typing import Optional, Dict, Any
from pydantic import BaseModel, Field


class LLMPromptRequest(BaseModel):
    prompt: str = Field(..., description="Prompt or user instruction to send to the LLM")
    system_prompt: Optional[str] = Field(
        default="You are an enterprise software architect and business process engineer specialized in ERP systems and BPMN impact mapping.",
        description="Optional system instruction for LLM context",
    )
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(default=None, ge=1)


class LLMPromptResponse(BaseModel):
    provider: str
    model: str
    content: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class LLMInfoResponse(BaseModel):
    provider: str
    model: str
    temperature: float
    max_tokens: Optional[int]
    is_api_key_configured: bool
