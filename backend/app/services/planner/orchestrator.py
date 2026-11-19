import logging
import os
import time
from typing import Optional, Dict, Any, List

from app.core.config import settings
from app.core.llm import LLMFactory, get_llm
from app.schemas.plan import GeneratePlanRequest, GeneratePlanResponse, PlanItem
from app.services.bpmn.diff_engine import (
    diff_bpmn,
    delta_to_spec_format,
    split_delta_into_change_units,
)
from app.services.planner.strategies.base import (
    get_codebase_metadata,
    truncate_xml_for_context,
)
from app.services.planner.strategies import (
    run_single_no_rag,
    run_single_rag,
    run_multi_rag,
)
from app.services.rag.retriever import retriever, BPMNContextRetriever
from app.services.rag.vectorstore import rag_store

logger = logging.getLogger(__name__)


class PlannerOrchestrator:
    def __init__(self, context_retriever: Optional[BPMNContextRetriever] = None):
        self.retriever = context_retriever or retriever

    def _resolve_active_repo_path(self, requested_path: Optional[str] = None) -> str:
        raw = (requested_path or "").strip() or rag_store.indexed_repo_path or settings.SIMPLE_ERP_PATH
        if not raw:
            return ""
        expanded = os.path.expanduser(raw)
        if os.path.isabs(expanded) and os.path.isdir(expanded):
            return os.path.abspath(expanded)
        for cand in [expanded, os.path.join("..", expanded), os.path.join("..", "..", expanded)]:
            abs_cand = os.path.abspath(cand)
            if os.path.isdir(abs_cand):
                return abs_cand
        return os.path.abspath(expanded)

    async def generate_plan(self, request: GeneratePlanRequest) -> GeneratePlanResponse:
        total_started = time.perf_counter()
        mode = request.mode or "single_rag"

        logger.info(f"Executing BPMN Diff (mode={mode})...")
        full_delta = diff_bpmn(request.old_bpmn_xml, request.new_bpmn_xml)
        full_delta_spec = delta_to_spec_format(full_delta)

        change_units = split_delta_into_change_units(full_delta)
        if not change_units:
            raise ValueError(
                "No BPMN differences detected between baseline and target XML. "
                "Please edit or upload a modified target BPMN before generating a plan."
            )

        active_repo_path = self._resolve_active_repo_path(request.target_repo_path)
        target_repo_name = (
            os.path.basename(active_repo_path) if active_repo_path else "Target ERP Repository"
        )
        codebase_metadata = (
            {} if mode == "single_no_rag" else get_codebase_metadata(repo_path=active_repo_path)
        )

        old_xml_preview = truncate_xml_for_context(request.old_bpmn_xml)
        new_xml_preview = truncate_xml_for_context(request.new_bpmn_xml)

        if request.temperature is not None or request.max_tokens is not None:
            llm = LLMFactory.create_llm(
                temperature=request.temperature,
                max_tokens=request.max_tokens or settings.LLM_MAX_TOKENS,
            )
        else:
            llm = get_llm()

        plan_items: List[PlanItem] = []
        total_retrieved_chunks = 0
        total_llm_calls = 0
        last_metadata: Dict[str, Any] = {}

        for idx, unit in enumerate(change_units, 1):
            plan_scope_note = None
            if len(change_units) > 1:
                plan_scope_note = (
                    f"This is Plan {idx} of {len(change_units)} (`{unit.unit_id}` — {unit.title}). "
                    f"Focus EXCLUSIVELY on this single BPMN change unit (primary nodes: {', '.join(unit.primary_node_ids)}). "
                    f"Do NOT implement or mix changes from other separate BPMN change units."
                )

            if mode == "single_no_rag":
                item, meta = await run_single_no_rag(
                    llm=llm,
                    unit=unit,
                    old_xml_preview=old_xml_preview,
                    new_xml_preview=new_xml_preview,
                    target_repo_name=target_repo_name,
                    custom_instructions=request.custom_instructions,
                    plan_scope_note=plan_scope_note,
                )
            elif mode == "multi_rag":
                item, meta = await run_multi_rag(
                    llm=llm,
                    retriever=self.retriever,
                    unit=unit,
                    old_xml_preview=old_xml_preview,
                    new_xml_preview=new_xml_preview,
                    active_repo_path=active_repo_path,
                    codebase_metadata=codebase_metadata,
                    target_repo_name=target_repo_name,
                    custom_instructions=request.custom_instructions,
                    plan_scope_note=plan_scope_note,
                    max_revisions=request.max_revisions,
                )
            else:
                item, meta = await run_single_rag(
                    llm=llm,
                    retriever=self.retriever,
                    unit=unit,
                    old_xml_preview=old_xml_preview,
                    new_xml_preview=new_xml_preview,
                    codebase_metadata=codebase_metadata,
                    target_repo_name=target_repo_name,
                    custom_instructions=request.custom_instructions,
                    plan_scope_note=plan_scope_note,
                )

            plan_items.append(item)
            total_retrieved_chunks += item.retrieved_chunks_count
            total_llm_calls += item.llm_calls
            last_metadata = meta

        total_latency_ms = int((time.perf_counter() - total_started) * 1000)
        first_plan = plan_items[0]

        return GeneratePlanResponse(
            plan_markdown=first_plan.plan_markdown,
            execution_spec=first_plan.execution_spec,
            plans=plan_items,
            total_plans=len(plan_items),
            mode=mode,
            target_repo_name=target_repo_name,
            delta_summary=full_delta_spec.get("summary", {}),
            retrieved_chunks_count=total_retrieved_chunks,
            latency_ms=total_latency_ms,
            llm_calls=total_llm_calls,
            provider=settings.LLM_PROVIDER,
            model=settings.LLM_MODEL,
            metadata=last_metadata,
        )


planner_orchestrator = PlannerOrchestrator()
