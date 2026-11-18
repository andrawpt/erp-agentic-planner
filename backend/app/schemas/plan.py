from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field


class GeneratePlanRequest(BaseModel):
    old_bpmn_xml: str
    new_bpmn_xml: str
    custom_instructions: Optional[str] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None


class GeneratePlanResponse(BaseModel):
    plan_markdown: str
    execution_spec: Optional[Dict[str, Any]] = None
    delta_summary: Dict[str, Any]
    retrieved_chunks_count: int
    provider: str
    model: str
    metadata: Dict[str, Any] = Field(default_factory=dict)

