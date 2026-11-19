from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field


class GeneratePlanRequest(BaseModel):
    old_bpmn_xml: str
    new_bpmn_xml: str
    target_repo_path: Optional[str] = None
    custom_instructions: Optional[str] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None


class PlanItem(BaseModel):
    unit_id: str
    title: str
    change_type: str
    primary_node_ids: List[str] = Field(default_factory=list)
    plan_markdown: str
    execution_spec: Optional[Dict[str, Any]] = None
    delta_summary: Dict[str, Any] = Field(default_factory=dict)
    retrieved_chunks_count: int = 0


class GeneratePlanResponse(BaseModel):
    plan_markdown: str
    execution_spec: Optional[Dict[str, Any]] = None
    plans: List[PlanItem] = Field(default_factory=list)
    total_plans: int = 1
    target_repo_name: str = ""
    delta_summary: Dict[str, Any]
    retrieved_chunks_count: int
    provider: str
    model: str
    metadata: Dict[str, Any] = Field(default_factory=dict)

