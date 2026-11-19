from typing import Dict, Any, Optional, List, Literal
from pydantic import BaseModel, Field

PlanningMode = Literal["single_no_rag", "single_rag", "multi_rag"]


class AgentStepTrace(BaseModel):
    agent_name: str
    step: int
    status: str = "DONE"
    duration_ms: int = 0
    summary: str = ""


class GeneratePlanRequest(BaseModel):
    old_bpmn_xml: str
    new_bpmn_xml: str
    mode: PlanningMode = "single_rag"
    max_revisions: int = Field(default=1, ge=0, le=3)
    target_repo_path: Optional[str] = None
    custom_instructions: Optional[str] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None


class PlanItem(BaseModel):
    unit_id: str
    title: str
    change_type: str
    mode: str = "single_rag"
    primary_node_ids: List[str] = Field(default_factory=list)
    plan_markdown: str
    execution_spec: Optional[Dict[str, Any]] = None
    delta_summary: Dict[str, Any] = Field(default_factory=dict)
    retrieved_chunks_count: int = 0
    latency_ms: int = 0
    llm_calls: int = 1
    agent_traces: List[AgentStepTrace] = Field(default_factory=list)


class GeneratePlanResponse(BaseModel):
    plan_markdown: str
    execution_spec: Optional[Dict[str, Any]] = None
    plans: List[PlanItem] = Field(default_factory=list)
    total_plans: int = 1
    mode: str = "single_rag"
    target_repo_name: str = ""
    delta_summary: Dict[str, Any]
    retrieved_chunks_count: int
    latency_ms: int = 0
    llm_calls: int = 1
    provider: str
    model: str
    metadata: Dict[str, Any] = Field(default_factory=dict)
