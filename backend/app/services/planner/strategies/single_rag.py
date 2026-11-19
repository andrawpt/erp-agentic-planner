import logging
import time
from typing import Any, Dict, Optional, Tuple
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import SystemMessage, HumanMessage

from app.schemas.bpmn import BPMNChangeUnit
from app.schemas.plan import AgentStepTrace, PlanItem
from app.services.bpmn.diff_engine import delta_to_spec_format
from app.services.planner.prompts import MASTER_SYSTEM_PROMPT, build_planner_prompt
from app.services.planner.strategies.base import build_execution_spec, invoke_llm_text
from app.services.rag.retriever import BPMNContextRetriever

logger = logging.getLogger(__name__)


async def run_single_rag(
    llm: BaseChatModel,
    retriever: BPMNContextRetriever,
    unit: BPMNChangeUnit,
    old_xml_preview: str,
    new_xml_preview: str,
    codebase_metadata: Dict[str, Any],
    target_repo_name: str,
    custom_instructions: Optional[str] = None,
    plan_scope_note: Optional[str] = None,
) -> Tuple[PlanItem, Dict[str, Any]]:
    """
    Scenario 2: Single Agent WITH RAG.
    Retrieves codebase context via BM25 RAG + repo metadata, then runs 1 LLM call.
    """
    started = time.perf_counter()
    unit_delta_spec = delta_to_spec_format(unit.delta)

    rag_context = retriever.retrieve_for_delta(unit.delta, top_k_per_layer=8)

    user_prompt = build_planner_prompt(
        old_bpmn_summary=old_xml_preview,
        new_bpmn_summary=new_xml_preview,
        delta_spec=unit_delta_spec,
        context=rag_context,
        custom_instructions=custom_instructions,
        codebase_metadata=codebase_metadata,
        target_repo_name=target_repo_name,
        plan_scope_note=plan_scope_note,
    )

    messages = [
        SystemMessage(content=MASTER_SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ]

    logger.info(f"[single_rag] Invoking LLM for {unit.unit_id} ({unit.title})...")
    clean_markdown, metadata = await invoke_llm_text(llm, messages, label=f"single_rag:{unit.unit_id}")
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    execution_spec = build_execution_spec(clean_markdown, unit_delta_spec, rag_context, mode="single_rag")
    execution_spec["unit_id"] = unit.unit_id
    execution_spec["unit_title"] = unit.title

    trace = AgentStepTrace(
        agent_name="Single Planner (With RAG)",
        step=1,
        status="DONE",
        duration_ms=elapsed_ms,
        summary=f"Retrieved {rag_context.total_retrieved} RAG chunks and synthesized 10-section plan in 1 LLM call.",
    )

    item = PlanItem(
        unit_id=unit.unit_id,
        title=unit.title,
        change_type=unit.change_type,
        mode="single_rag",
        primary_node_ids=unit.primary_node_ids,
        plan_markdown=clean_markdown,
        execution_spec=execution_spec,
        delta_summary=unit_delta_spec.get("summary", {}),
        retrieved_chunks_count=rag_context.total_retrieved,
        latency_ms=elapsed_ms,
        llm_calls=1,
        agent_traces=[trace],
    )
    return item, metadata
