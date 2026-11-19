import logging
import time
from typing import Any, Dict, Optional, Tuple
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import SystemMessage, HumanMessage

from app.schemas.bpmn import BPMNChangeUnit
from app.schemas.plan import AgentStepTrace, PlanItem
from app.schemas.rag import RetrievedContextResponse
from app.services.bpmn.diff_engine import delta_to_spec_format
from app.services.planner.prompts import MASTER_SYSTEM_PROMPT, build_planner_prompt
from app.services.planner.strategies.base import build_execution_spec, invoke_llm_text

logger = logging.getLogger(__name__)


async def run_single_no_rag(
    llm: BaseChatModel,
    unit: BPMNChangeUnit,
    old_xml_preview: str,
    new_xml_preview: str,
    target_repo_name: str,
    custom_instructions: Optional[str] = None,
    plan_scope_note: Optional[str] = None,
) -> Tuple[PlanItem, Dict[str, Any]]:
    """
    Scenario 1: Single Agent WITHOUT RAG.
    Receives ONLY BPMN XML + deterministic BPMN Delta (no codebase RAG chunks, no repo metadata).
    """
    started = time.perf_counter()
    unit_delta_spec = delta_to_spec_format(unit.delta)

    empty_context = RetrievedContextResponse(
        backend_context="RAG DISABLED (Single Agent Without RAG scenario — no codebase context provided).",
        frontend_context="RAG DISABLED (Single Agent Without RAG scenario — no codebase context provided).",
        css_context="RAG DISABLED.",
        docs_context="RAG DISABLED.",
        total_retrieved=0,
        chunks=[],
    )

    no_rag_note = (
        "SCENARIO: Single Agent WITHOUT RAG. No codebase snippets or repository metadata are provided. "
        "Produce the best-effort 10-section implementation plan from the BPMN delta alone, clearly marking "
        "uninspected codebase references as UNVERIFIED or INFERRED."
    )
    combined_scope = f"{plan_scope_note} {no_rag_note}".strip() if plan_scope_note else no_rag_note

    user_prompt = build_planner_prompt(
        old_bpmn_summary=old_xml_preview,
        new_bpmn_summary=new_xml_preview,
        delta_spec=unit_delta_spec,
        context=empty_context,
        custom_instructions=custom_instructions,
        codebase_metadata=None,
        target_repo_name=target_repo_name,
        plan_scope_note=combined_scope,
    )

    messages = [
        SystemMessage(content=MASTER_SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ]

    logger.info(f"[single_no_rag] Invoking LLM for {unit.unit_id} ({unit.title})...")
    clean_markdown, metadata = await invoke_llm_text(llm, messages, label=f"single_no_rag:{unit.unit_id}")
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    execution_spec = build_execution_spec(clean_markdown, unit_delta_spec, empty_context, mode="single_no_rag")
    execution_spec["unit_id"] = unit.unit_id
    execution_spec["unit_title"] = unit.title

    trace = AgentStepTrace(
        agent_name="Single Planner (No RAG)",
        step=1,
        status="DONE",
        duration_ms=elapsed_ms,
        summary="Generated 10-section plan directly from BPMN delta without codebase RAG.",
    )

    item = PlanItem(
        unit_id=unit.unit_id,
        title=unit.title,
        change_type=unit.change_type,
        mode="single_no_rag",
        primary_node_ids=unit.primary_node_ids,
        plan_markdown=clean_markdown,
        execution_spec=execution_spec,
        delta_summary=unit_delta_spec.get("summary", {}),
        retrieved_chunks_count=0,
        latency_ms=elapsed_ms,
        llm_calls=1,
        agent_traces=[trace],
    )
    return item, metadata
