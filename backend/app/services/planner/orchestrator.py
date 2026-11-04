import logging
import os
import re
import ast
from typing import Optional, Dict, Any
from langchain_core.messages import SystemMessage, HumanMessage

from app.core.config import settings
from app.core.llm import LLMFactory, get_llm
from app.schemas.plan import GeneratePlanRequest, GeneratePlanResponse
from app.services.bpmn.diff_engine import diff_bpmn, delta_to_spec_format
from app.services.rag.retriever import retriever, BPMNContextRetriever
from app.services.planner.prompts import MASTER_SYSTEM_PROMPT, build_planner_prompt

logger = logging.getLogger(__name__)


def extract_text_content(content: Any) -> str:
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            elif hasattr(item, "text"):
                parts.append(str(item.text))
        return "".join(parts)
    elif isinstance(content, str):
        s = content.strip()
        if (s.startswith("[{'type': 'text'") or s.startswith('[{"type": "text"')) and s.endswith("]"):
            try:
                import json
                parsed = json.loads(s)
                if isinstance(parsed, list) and len(parsed) > 0 and isinstance(parsed[0], dict) and "text" in parsed[0]:
                    return "".join(p.get("text", "") for p in parsed)
            except Exception:
                pass
            try:
                import ast
                parsed = ast.literal_eval(s)
                if isinstance(parsed, list) and len(parsed) > 0 and isinstance(parsed[0], dict) and "text" in parsed[0]:
                    return "".join(p.get("text", "") for p in parsed)
            except Exception:
                pass
        return content
    return str(content)


class PlannerOrchestrator:
    def __init__(self, context_retriever: Optional[BPMNContextRetriever] = None):
        self.retriever = context_retriever or retriever

    def _truncate_xml_for_context(self, xml_str: str, max_lines: int = 35) -> str:
        lines = xml_str.strip().split("\n")
        if len(lines) <= max_lines:
            return xml_str.strip()
        half = max_lines // 2
        return "\n".join(lines[:half]) + f"\n... [{len(lines) - max_lines} lines omitted; see Computed Process Delta below] ...\n" + "\n".join(lines[-half:])

    def _get_codebase_metadata(self) -> Dict[str, Any]:
        meta = {
            "Architecture Pattern": "Clean / Hexagonal Architecture (domain, application, adapter/postgres, adapter/http)",
            "Backend Framework": "Go 1.22+, Chi Router, pgxpool PostgreSQL driver",
            "Frontend Framework": "Next.js 14 App Router, React 18, React Query, Zod",
            "Styling System": "Plain CSS with design tokens defined in frontend/app/operations.css and globals.css",
            "Maker-Checker Policy": "Strictly enforced: Creator cannot approve or validate their own transaction (ErrMakerChecker)",
        }

        mig_dir = os.path.join(settings.SIMPLE_ERP_PATH, "backend", "migrations")
        if os.path.isdir(mig_dir):
            sql_files = sorted([f for f in os.listdir(mig_dir) if f.endswith(".sql")])
            if sql_files:
                last_mig = sql_files[-1]
                m = re.match(r"^(\d+)_", last_mig)
                if m:
                    next_seq = int(m.group(1)) + 1
                    meta["Database Migrations"] = (
                        f"Latest existing migration in simple-erp is '{last_mig}'. "
                        f"The next migration file MUST use prefix '{next_seq:06d}_<descriptive_name>.up.sql' (and corresponding .down.sql)."
                    )
                else:
                    meta["Database Migrations"] = f"Latest existing migration in simple-erp is '{last_mig}'."
        return meta

    async def generate_plan(self, request: GeneratePlanRequest) -> GeneratePlanResponse:
        logger.info("Executing BPMN Diff...")
        delta = diff_bpmn(request.old_bpmn_xml, request.new_bpmn_xml)
        delta_spec = delta_to_spec_format(delta)

        logger.info("Retrieving codebase context via RAG...")
        rag_context = self.retriever.retrieve_for_delta(delta, top_k_per_layer=2)

        old_xml_preview = self._truncate_xml_for_context(request.old_bpmn_xml)
        new_xml_preview = self._truncate_xml_for_context(request.new_bpmn_xml)

        codebase_metadata = self._get_codebase_metadata()

        user_prompt = build_planner_prompt(
            old_bpmn_summary=old_xml_preview,
            new_bpmn_summary=new_xml_preview,
            delta_spec=delta_spec,
            context=rag_context,
            custom_instructions=request.custom_instructions,
            codebase_metadata=codebase_metadata,
        )

        messages = [
            SystemMessage(content=MASTER_SYSTEM_PROMPT),
            HumanMessage(content=user_prompt),
        ]

        if request.temperature is not None or request.max_tokens is not None:
            llm = LLMFactory.create_llm(
                temperature=request.temperature,
                max_tokens=request.max_tokens or settings.LLM_MAX_TOKENS,
            )
        else:
            llm = get_llm()

        logger.info(f"Invoking LLM planner using {settings.LLM_PROVIDER}:{settings.LLM_MODEL}...")
        response = await llm.ainvoke(messages)

        metadata: Dict[str, Any] = getattr(response, "response_metadata", {}) or {}
        clean_markdown = extract_text_content(response.content)

        # Fallback: If content was empty due to reasoning tokens or streaming
        if not clean_markdown.strip():
            additional_kwargs = getattr(response, "additional_kwargs", {}) or {}
            reasoning = additional_kwargs.get("reasoning_content") or additional_kwargs.get("reasoning")
            if reasoning and isinstance(reasoning, str):
                logger.warning("Main content was empty; falling back to reasoning_content.")
                clean_markdown = reasoning.strip()

        if not clean_markdown.strip():
            finish_reason = metadata.get("finish_reason") or "unknown"
            raise RuntimeError(
                f"LLM ({settings.LLM_PROVIDER}:{settings.LLM_MODEL}) produced 0 characters of output (finish_reason: '{finish_reason}'). "
                f"If using a reasoning model, increase LLM_MAX_TOKENS or set OPENROUTER_REASONING_MAX_TOKENS."
            )

        return GeneratePlanResponse(
            plan_markdown=clean_markdown,
            delta_summary=delta_spec.get("summary", {}),
            retrieved_chunks_count=rag_context.total_retrieved,
            provider=settings.LLM_PROVIDER,
            model=settings.LLM_MODEL,
            metadata=metadata,
        )


planner_orchestrator = PlannerOrchestrator()
