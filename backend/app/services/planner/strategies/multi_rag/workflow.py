import json
import logging
import time
from typing import Any, Dict, List, Optional, Tuple, TypedDict
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import SystemMessage, HumanMessage

from app.schemas.bpmn import BPMNChangeUnit
from app.schemas.plan import AgentStepTrace, PlanItem
from app.schemas.rag import DocumentChunk, RetrievedContextResponse
from app.services.bpmn.diff_engine import delta_to_spec_format
from app.services.planner.prompts import MASTER_SYSTEM_PROMPT, build_planner_prompt
from app.services.planner.strategies.base import (
    build_execution_spec,
    invoke_llm_text,
    parse_json_block,
    read_repo_file_safe,
)
from app.services.planner.strategies.multi_rag.prompts import (
    BPMN_ANALYST_SYSTEM_PROMPT,
    CODEBASE_RESEARCHER_SYSTEM_PROMPT,
    TECHNICAL_REVIEWER_SYSTEM_PROMPT,
)
from app.services.rag.retriever import BPMNContextRetriever

logger = logging.getLogger(__name__)


class MultiAgentState(TypedDict):
    # Static inputs
    unit_id: str
    unit_title: str
    old_xml_preview: str
    new_xml_preview: str
    unit_delta_spec: Dict[str, Any]
    active_repo_path: str
    target_repo_name: str
    codebase_metadata: Dict[str, Any]
    custom_instructions: Optional[str]
    plan_scope_note: Optional[str]
    max_revisions: int

    # Evolving agent state
    bpmn_analysis: str
    rag_context: RetrievedContextResponse
    extra_evidence_text: str
    inspected_files: List[str]
    draft_plan: str
    review_verdict: str
    review_issues: List[str]
    revision_count: int
    llm_calls: int
    traces: List[AgentStepTrace]
    last_metadata: Dict[str, Any]


async def run_multi_rag(
    llm: BaseChatModel,
    retriever: BPMNContextRetriever,
    unit: BPMNChangeUnit,
    old_xml_preview: str,
    new_xml_preview: str,
    active_repo_path: str,
    codebase_metadata: Dict[str, Any],
    target_repo_name: str,
    custom_instructions: Optional[str] = None,
    plan_scope_note: Optional[str] = None,
    max_revisions: int = 1,
) -> Tuple[PlanItem, Dict[str, Any]]:
    """
    Scenario 3: Multi-Agent WITH RAG orchestrated via LangGraph StateGraph.
    Nodes:
      1. bpmn_analyst          -> audits BPMN delta, lanes, annotations, and process gaps
      2. codebase_researcher   -> runs RAG + inspects additional real files from repo disk
      3. implementation_planner -> synthesizes or revises the 10-section plan & unified diffs
      4. technical_reviewer    -> audits diffs for compile/transaction/dead-code/self-check defects
         -> conditional edge: REVISE (up to max_revisions) back to implementation_planner, else END
    """
    try:
        from langgraph.graph import StateGraph, START, END
    except ImportError as e:
        raise ImportError(
            "langgraph is required for 'multi_rag' mode. "
            "Install it via `pip install langgraph` (already added to backend/requirements.txt)."
        ) from e

    started_total = time.perf_counter()
    unit_delta_spec = delta_to_spec_format(unit.delta)
    initial_rag_context = retriever.retrieve_for_delta(unit.delta, top_k_per_layer=8)

    # --- Node 1: BPMN Analyst Agent ---
    async def bpmn_analyst_node(state: MultiAgentState) -> Dict[str, Any]:
        t0 = time.perf_counter()
        prompt = (
            f"## Change Unit: {state['unit_id']} — {state['unit_title']}\n\n"
            f"### Baseline BPMN XML:\n```xml\n{state['old_xml_preview']}\n```\n\n"
            f"### Target BPMN XML:\n```xml\n{state['new_xml_preview']}\n```\n\n"
            f"### Computed BPMN Delta:\n```json\n{json.dumps(state['unit_delta_spec'], indent=2)}\n```\n"
        )
        text, meta = await invoke_llm_text(
            llm,
            [SystemMessage(content=BPMN_ANALYST_SYSTEM_PROMPT), HumanMessage(content=prompt)],
            label=f"multi_rag:bpmn_analyst:{state['unit_id']}",
        )
        dur = int((time.perf_counter() - t0) * 1000)
        trace = AgentStepTrace(
            agent_name="BPMN Analyst",
            step=len(state["traces"]) + 1,
            status="DONE",
            duration_ms=dur,
            summary="Audited BPMN delta, lanes, annotations, and process gaps.",
        )
        return {
            "bpmn_analysis": text,
            "llm_calls": state["llm_calls"] + 1,
            "traces": state["traces"] + [trace],
            "last_metadata": meta,
        }

    # --- Node 2: Codebase Researcher Agent (RAG + Active File Inspection) ---
    async def codebase_researcher_node(state: MultiAgentState) -> Dict[str, Any]:
        t0 = time.perf_counter()
        rag_ctx = state["rag_context"]
        existing_paths = sorted({c.source_path for c in (rag_ctx.chunks or [])})
        meta_lines = "\n".join(f"- **{k}:** {v}" for k, v in state["codebase_metadata"].items())

        prompt = (
            f"## BPMN Analyst Findings:\n{state['bpmn_analysis']}\n\n"
            f"## Already Retrieved RAG File Paths ({len(existing_paths)}):\n"
            f"{', '.join(existing_paths) if existing_paths else 'None'}\n\n"
            f"## Verified Repository Metadata & File Paths:\n{meta_lines}\n\n"
            f"Identify up to 5 additional or truncated files from Verified Repository File Paths that should be read "
            f"directly from disk to verify exact signatures, frontend UI components, test doubles, or schema details."
        )

        text, meta = await invoke_llm_text(
            llm,
            [SystemMessage(content=CODEBASE_RESEARCHER_SYSTEM_PROMPT), HumanMessage(content=prompt)],
            label=f"multi_rag:researcher:{state['unit_id']}",
        )
        parsed = parse_json_block(text)
        requested_files = parsed.get("files_to_read") or []
        if not isinstance(requested_files, list):
            requested_files = []

        inspected: List[str] = []
        backend_extra_blocks: List[str] = []
        frontend_extra_blocks: List[str] = []
        extra_chunks: List[DocumentChunk] = list(rag_ctx.chunks or [])

        for rel_path in requested_files[:5]:
            if not isinstance(rel_path, str):
                continue
            file_content = read_repo_file_safe(state["active_repo_path"], rel_path, max_lines=300)
            if file_content:
                inspected.append(rel_path)
                block = f"--- [Direct File Inspection] Source: {rel_path} (Status: VERIFIED) ---\n{file_content}\n"
                lower_p = rel_path.lower().replace("\\", "/")
                is_frontend = (
                    lower_p.startswith(("frontend/", "web/", "client/", "ui/"))
                    or lower_p.endswith((".tsx", ".jsx", ".vue", ".svelte", ".css", ".scss"))
                )
                if is_frontend:
                    frontend_extra_blocks.append(block)
                else:
                    backend_extra_blocks.append(block)
                extra_chunks.append(
                    DocumentChunk(
                        id=f"inspected:{rel_path}",
                        content=file_content,
                        source_path=rel_path,
                        layer="frontend" if is_frontend else "backend",
                        type="direct_read",
                        domain="verified",
                        bpmn_ids=[],
                        metadata={"inspected_by": "Codebase Researcher"},
                    )
                )

        all_extra_blocks = backend_extra_blocks + frontend_extra_blocks
        updated_rag_ctx = RetrievedContextResponse(
            backend_context=rag_ctx.backend_context
            + ("\n\n=== DIRECTLY INSPECTED BACKEND/SCHEMA FILES (BY RESEARCHER AGENT) ===\n" + "\n".join(backend_extra_blocks) if backend_extra_blocks else ""),
            frontend_context=rag_ctx.frontend_context
            + ("\n\n=== DIRECTLY INSPECTED FRONTEND FILES (BY RESEARCHER AGENT) ===\n" + "\n".join(frontend_extra_blocks) if frontend_extra_blocks else ""),
            css_context=rag_ctx.css_context,
            docs_context=rag_ctx.docs_context,
            total_retrieved=len(extra_chunks),
            chunks=extra_chunks,
        )

        dur = int((time.perf_counter() - t0) * 1000)
        notes = parsed.get("research_notes") or ""
        summary_msg = (
            f"Initial RAG: {rag_ctx.total_retrieved} chunks; directly inspected {len(inspected)} extra file(s)"
            + (f" ({', '.join(inspected)})" if inspected else "")
            + (f". {notes[:120]}" if notes else ".")
        )
        trace = AgentStepTrace(
            agent_name="Codebase Researcher",
            step=len(state["traces"]) + 1,
            status="DONE",
            duration_ms=dur,
            summary=summary_msg,
        )
        return {
            "rag_context": updated_rag_ctx,
            "extra_evidence_text": "\n".join(all_extra_blocks),
            "inspected_files": inspected,
            "llm_calls": state["llm_calls"] + 1,
            "traces": state["traces"] + [trace],
            "last_metadata": meta,
        }

    # --- Node 3: Implementation Planner Agent ---
    async def implementation_planner_node(state: MultiAgentState) -> Dict[str, Any]:
        t0 = time.perf_counter()
        is_revision = state["revision_count"] > 0 and bool(state["review_issues"])

        extra_directives_parts: List[str] = []
        if state["custom_instructions"]:
            extra_directives_parts.append(state["custom_instructions"].strip())

        extra_directives_parts.append(
            f"### BPMN Analyst Agent Report (Verified Input):\n{state['bpmn_analysis']}"
        )

        if is_revision:
            issues_md = "\n".join(f"- {iss}" for iss in state["review_issues"])
            extra_directives_parts.append(
                f"### MANDATORY REVISION DIRECTIVES FROM TECHNICAL REVIEWER (Revision #{state['revision_count']}):\n"
                f"You MUST fix EVERY technical defect below in your updated 10-section plan:\n{issues_md}\n\n"
                f"### Previous Draft Plan (for reference — fix all defects cleanly):\n{state['draft_plan'][:6000]}"
            )

        user_prompt = build_planner_prompt(
            old_bpmn_summary=state["old_xml_preview"],
            new_bpmn_summary=state["new_xml_preview"],
            delta_spec=state["unit_delta_spec"],
            context=state["rag_context"],
            custom_instructions="\n\n".join(extra_directives_parts),
            codebase_metadata=state["codebase_metadata"],
            target_repo_name=state["target_repo_name"],
            plan_scope_note=state["plan_scope_note"],
        )

        text, meta = await invoke_llm_text(
            llm,
            [SystemMessage(content=MASTER_SYSTEM_PROMPT), HumanMessage(content=user_prompt)],
            label=f"multi_rag:planner_rev{state['revision_count']}:{state['unit_id']}",
        )
        dur = int((time.perf_counter() - t0) * 1000)
        label = (
            f"Implementation Planner (Revision #{state['revision_count']})"
            if is_revision
            else "Implementation Planner"
        )
        trace = AgentStepTrace(
            agent_name=label,
            step=len(state["traces"]) + 1,
            status="DONE",
            duration_ms=dur,
            summary=(
                f"Revised 10-section plan addressing {len(state['review_issues'])} reviewer defect(s)."
                if is_revision
                else "Synthesized initial 10-section implementation plan & unified diffs."
            ),
        )
        return {
            "draft_plan": text,
            "llm_calls": state["llm_calls"] + 1,
            "traces": state["traces"] + [trace],
            "last_metadata": meta,
        }

    # --- Node 4: Technical Reviewer / Critic Agent ---
    async def technical_reviewer_node(state: MultiAgentState) -> Dict[str, Any]:
        t0 = time.perf_counter()
        extra_inspected_section = (
            f"\n\n## Directly Inspected Full Files (by Researcher):\n{state['extra_evidence_text'][:10000]}"
            if state.get("extra_evidence_text")
            else ""
        )
        prompt = (
            f"## BPMN Analyst Report:\n{state['bpmn_analysis']}\n\n"
            f"## Retrieved Codebase Snippets (Backend):\n{state['rag_context'].backend_context[:14000]}\n\n"
            f"## Retrieved Codebase Snippets (Frontend):\n{state['rag_context'].frontend_context[:10000]}"
            f"{extra_inspected_section}\n\n"
            f"## Draft Implementation Plan to Audit:\n{state['draft_plan']}\n"
        )

        text, meta = await invoke_llm_text(
            llm,
            [SystemMessage(content=TECHNICAL_REVIEWER_SYSTEM_PROMPT), HumanMessage(content=prompt)],
            label=f"multi_rag:reviewer:{state['unit_id']}",
        )
        parsed = parse_json_block(text)
        verdict = str(parsed.get("verdict") or "APPROVE").upper()
        issues = parsed.get("critical_issues") or []
        if not isinstance(issues, list):
            issues = []
        issues = [str(x) for x in issues if str(x).strip()]
        summary = str(parsed.get("summary") or "Audit complete.")

        can_revise = verdict == "REVISE" and len(issues) > 0 and state["revision_count"] < state["max_revisions"]
        next_revision = state["revision_count"] + 1 if can_revise else state["revision_count"]

        dur = int((time.perf_counter() - t0) * 1000)
        trace = AgentStepTrace(
            agent_name="Technical Reviewer",
            step=len(state["traces"]) + 1,
            status="REVISION_REQUESTED" if can_revise else "DONE",
            duration_ms=dur,
            summary=(
                f"Requested revision ({len(issues)} issue(s)): {summary}"
                if can_revise
                else f"Verdict: {verdict}. {summary}"
            ),
        )
        return {
            "review_verdict": "REVISE" if can_revise else "APPROVE",
            "review_issues": issues,
            "revision_count": next_revision,
            "llm_calls": state["llm_calls"] + 1,
            "traces": state["traces"] + [trace],
            "last_metadata": meta,
        }

    def route_after_review(state: MultiAgentState) -> str:
        if state["review_verdict"] == "REVISE":
            return "implementation_planner"
        return END

    # Build and compile the LangGraph StateGraph
    graph_builder = StateGraph(MultiAgentState)
    graph_builder.add_node("bpmn_analyst", bpmn_analyst_node)
    graph_builder.add_node("codebase_researcher", codebase_researcher_node)
    graph_builder.add_node("implementation_planner", implementation_planner_node)
    graph_builder.add_node("technical_reviewer", technical_reviewer_node)

    graph_builder.add_edge(START, "bpmn_analyst")
    graph_builder.add_edge("bpmn_analyst", "codebase_researcher")
    graph_builder.add_edge("codebase_researcher", "implementation_planner")
    graph_builder.add_edge("implementation_planner", "technical_reviewer")
    graph_builder.add_conditional_edges(
        "technical_reviewer",
        route_after_review,
        {
            "implementation_planner": "implementation_planner",
            END: END,
        },
    )

    compiled_graph = graph_builder.compile()

    initial_state: MultiAgentState = {
        "unit_id": unit.unit_id,
        "unit_title": unit.title,
        "old_xml_preview": old_xml_preview,
        "new_xml_preview": new_xml_preview,
        "unit_delta_spec": unit_delta_spec,
        "active_repo_path": active_repo_path,
        "target_repo_name": target_repo_name,
        "codebase_metadata": codebase_metadata,
        "custom_instructions": custom_instructions,
        "plan_scope_note": plan_scope_note,
        "max_revisions": max_revisions,
        "bpmn_analysis": "",
        "rag_context": initial_rag_context,
        "extra_evidence_text": "",
        "inspected_files": [],
        "draft_plan": "",
        "review_verdict": "APPROVE",
        "review_issues": [],
        "revision_count": 0,
        "llm_calls": 0,
        "traces": [],
        "last_metadata": {},
    }

    logger.info(f"[multi_rag/LangGraph] Executing 4-agent workflow for {unit.unit_id} ({unit.title})...")
    final_state = await compiled_graph.ainvoke(initial_state)

    elapsed_ms = int((time.perf_counter() - started_total) * 1000)
    clean_markdown = final_state["draft_plan"]
    final_rag_ctx = final_state["rag_context"]

    execution_spec = build_execution_spec(clean_markdown, unit_delta_spec, final_rag_ctx, mode="multi_rag")
    execution_spec["unit_id"] = unit.unit_id
    execution_spec["unit_title"] = unit.title
    execution_spec["inspected_files"] = final_state["inspected_files"]
    execution_spec["revisions_performed"] = final_state["revision_count"]

    item = PlanItem(
        unit_id=unit.unit_id,
        title=unit.title,
        change_type=unit.change_type,
        mode="multi_rag",
        primary_node_ids=unit.primary_node_ids,
        plan_markdown=clean_markdown,
        execution_spec=execution_spec,
        delta_summary=unit_delta_spec.get("summary", {}),
        retrieved_chunks_count=final_rag_ctx.total_retrieved,
        latency_ms=elapsed_ms,
        llm_calls=final_state["llm_calls"],
        agent_traces=final_state["traces"],
    )
    return item, final_state["last_metadata"]
