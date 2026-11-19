import json
import logging
import os
import re
import ast
from typing import Optional, Dict, Any, List
from langchain_core.messages import SystemMessage, HumanMessage

from app.core.config import settings
from app.core.llm import LLMFactory, get_llm
from app.schemas.plan import GeneratePlanRequest, GeneratePlanResponse, PlanItem
from app.services.bpmn.diff_engine import (
    diff_bpmn,
    delta_to_spec_format,
    split_delta_into_change_units,
)
from app.services.rag.indexer import CodebaseIndexer
from app.services.rag.retriever import retriever, BPMNContextRetriever
from app.services.rag.vectorstore import rag_store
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
                parsed = json.loads(s)
                if isinstance(parsed, list) and len(parsed) > 0 and isinstance(parsed[0], dict) and "text" in parsed[0]:
                    return "".join(p.get("text", "") for p in parsed)
            except Exception:
                pass
            try:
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

    def _truncate_xml_for_context(self, xml_str: str, max_lines: int = 100) -> str:
        # Strip verbose <bpmndi:BPMNDiagram> coordinate blocks while auditing missing visual shapes
        bpmndi_match = re.search(r"<bpmndi:BPMNDiagram[\s\S]*?</bpmndi:BPMNDiagram>", xml_str)
        missing_di_Note = ""
        if bpmndi_match:
            di_block = bpmndi_match.group(0)
            process_Ids = re.findall(
                r"<bpmn:(?:userTask|serviceTask|exclusiveGateway|parallelGateway|startEvent|endEvent)\s+id=\"([^\"]+)\"",
                xml_str,
            )
            missing_shapes = [
                nid for nid in process_Ids if f'bpmnElement="{nid}"' not in di_block
            ]
            if missing_shapes:
                missing_di_Note = (
                    f"\n  <!-- [BPMNDI AUDIT: Visual <bpmndi:BPMNShape> coordinates are MISSING for node IDs: "
                    f"{', '.join(missing_shapes)}] -->\n"
                )
            semantic_xml = (
                xml_str[: bpmndi_match.start()].rstrip()
                + missing_di_Note
                + "\n  <!-- [<bpmndi:BPMNDiagram> coordinate block omitted for brevity] -->\n</bpmn:definitions>"
            )
        else:
            semantic_xml = xml_str.strip()

        lines = semantic_xml.strip().split("\n")
        if len(lines) <= max_lines:
            return semantic_xml.strip()
        half = max_lines // 2
        return (
            "\n".join(lines[:half])
            + f"\n... [{len(lines) - max_lines} lines omitted; see Computed Process Delta below] ...\n"
            + "\n".join(lines[-half:])
        )

    def _get_codebase_metadata(self, repo_path: Optional[str] = None) -> Dict[str, Any]:
        target_root = repo_path or settings.SIMPLE_ERP_PATH
        meta: Dict[str, Any] = {}

        if not target_root or not os.path.isdir(target_root):
            meta["Repository Status"] = "Target repository path not found on disk; rely strictly on retrieved RAG context."
            return meta

        top_dirs = sorted(
            d for d in os.listdir(target_root)
            if os.path.isdir(os.path.join(target_root, d)) and not d.startswith(".")
        )
        if top_dirs:
            meta["Repository Top-Level Directories (VERIFIED)"] = ", ".join(top_dirs)

        # Compact inventory of real files in target repository to prevent path hallucination
        file_inventory: List[str] = []
        for root, dirs, files in os.walk(target_root):
            dirs[:] = sorted(
                d for d in dirs
                if d not in CodebaseIndexer.IGNORED_DIRS and not d.startswith(".")
            )
            for fname in sorted(files):
                if fname.startswith("."):
                    continue
                rel = os.path.relpath(os.path.join(root, fname), target_root).replace("\\", "/")
                file_inventory.append(rel)
                if len(file_inventory) >= 80:
                    break
            if len(file_inventory) >= 80:
                break
        if file_inventory:
            meta["Verified Repository File Paths (sample up to 80)"] = ", ".join(file_inventory)

        # 1. Detect Go modules
        for rel_path in ["go.mod", os.path.join("backend", "go.mod")]:
            gomod_path = os.path.join(target_root, rel_path)
            if os.path.isfile(gomod_path):
                try:
                    with open(gomod_path, "r", encoding="utf-8") as f:
                        gomod_content = f.read()
                    go_ver_match = re.search(r"^go\s+([0-9.]+)", gomod_content, re.MULTILINE)
                    go_ver = go_ver_match.group(1) if go_ver_match else "unknown"
                    deps = re.findall(r"^\s*([a-zA-Z0-9_.\-/]+)\s+v[0-9.]+", gomod_content, re.MULTILINE)
                    meta[f"Go Environment (VERIFIED from {rel_path})"] = (
                        f"Go {go_ver}; direct dependencies: {', '.join(deps[:10])}"
                    )
                except Exception:
                    pass

        # 2. Detect Node.js / JS / TS packages
        for rel_path in [
            "package.json",
            os.path.join("frontend", "package.json"),
            os.path.join("backend", "package.json"),
            os.path.join("web", "package.json"),
        ]:
            pkg_path = os.path.join(target_root, rel_path)
            if os.path.isfile(pkg_path):
                try:
                    with open(pkg_path, "r", encoding="utf-8") as f:
                        pkg_data = json.load(f)
                    deps = list((pkg_data.get("dependencies") or {}).keys())
                    if deps:
                        meta[f"Node Dependencies (VERIFIED from {rel_path})"] = (
                            f"Installed dependencies: {', '.join(deps)}. "
                            f"Use ONLY dependencies verified here; do not assume unlisted libraries."
                        )
                except Exception:
                    pass

        # 3. Detect Python dependencies
        for rel_path in [
            "requirements.txt",
            os.path.join("backend", "requirements.txt"),
            "pyproject.toml",
            os.path.join("backend", "pyproject.toml"),
        ]:
            py_path = os.path.join(target_root, rel_path)
            if os.path.isfile(py_path):
                try:
                    with open(py_path, "r", encoding="utf-8") as f:
                        lines = [
                            ln.strip() for ln in f.readlines()
                            if ln.strip() and not ln.strip().startswith("#")
                        ]
                    if lines:
                        meta[f"Python Manifest (VERIFIED from {rel_path})"] = (
                            f"Detected entries: {', '.join(lines[:10])}"
                        )
                except Exception:
                    pass

        # 4. Detect PHP / Java manifests
        for rel_path in ["composer.json", os.path.join("backend", "composer.json"), "pom.xml", "build.gradle"]:
            manifest_path = os.path.join(target_root, rel_path)
            if os.path.isfile(manifest_path):
                meta[f"Detected Manifest (VERIFIED)"] = rel_path

        # 5. Detect Database Migrations across common ERP layouts
        migration_candidates = [
            os.path.join("backend", "migrations"),
            "migrations",
            os.path.join("db", "migrate"),
            os.path.join("alembic", "versions"),
            os.path.join("prisma", "migrations"),
        ]
        for rel_mig_dir in migration_candidates:
            mig_dir = os.path.join(target_root, rel_mig_dir)
            if os.path.isdir(mig_dir):
                all_entries = sorted(
                    f for f in os.listdir(mig_dir) if not f.startswith(".")
                )
                up_files = [f for f in all_entries if f.endswith(".up.sql")]
                if up_files:
                    last_mig = up_files[-1]
                    m = re.match(r"^(\d+)_", last_mig)
                    if m:
                        next_seq = int(m.group(1)) + 1
                        width = len(m.group(1))
                        meta[f"Database Migrations (VERIFIED from {rel_mig_dir}/)"] = (
                            f"Existing up-migrations: {', '.join(up_files)}. "
                            f"Latest migration is '{last_mig}'. "
                            f"Next migration prefix MUST be '{next_seq:0{width}d}_<descriptive_name>.up.sql' "
                            f"and '{next_seq:0{width}d}_<descriptive_name>.down.sql'."
                        )
                    else:
                        meta[f"Database Migrations (VERIFIED from {rel_mig_dir}/)"] = (
                            f"Existing up-migrations: {', '.join(up_files)}."
                        )
                elif all_entries:
                    meta[f"Database Migrations (VERIFIED from {rel_mig_dir}/)"] = (
                        f"Detected migration entries (latest 5): {', '.join(all_entries[-5:])}."
                    )

        return meta

    def _build_execution_spec(
        self,
        clean_markdown: str,
        delta_spec: Dict[str, Any],
        rag_context: Any,
    ) -> Dict[str, Any]:
        # Extract plan status
        status_match = re.search(
            r"Plan Status:\*\*\s*`?(READY|BLOCKED_BY_OPEN_QUESTIONS|DRAFT)`?",
            clean_markdown,
            re.IGNORECASE,
        )
        plan_status = status_match.group(1).upper() if status_match else "BLOCKED_BY_OPEN_QUESTIONS"

        # Extract unified diff blocks for agent execution
        diff_blocks: List[Dict[str, str]] = []
        for idx, match in enumerate(re.finditer(r"```diff\n([\s\S]*?)```", clean_markdown), 1):
            patch_text = match.group(1).strip()
            file_match = re.search(r"^\+\+\+\s+b/([^\s\n]+)", patch_text, re.MULTILINE)
            target_file = file_match.group(1) if file_match else f"patch_{idx}"
            diff_blocks.append(
                {
                    "step_id": f"PATCH-{idx:02d}",
                    "file_path": target_file,
                    "operation": "PATCH",
                    "unified_diff": patch_text,
                }
            )

        # Extract SQL migration blocks
        sql_blocks: List[Dict[str, str]] = []
        for idx, match in enumerate(re.finditer(r"```sql\n([\s\S]*?)```", clean_markdown), 1):
            sql_blocks.append(
                {
                    "migration_block_index": idx,
                    "sql": match.group(1).strip(),
                }
            )

        # Extract self-check statuses
        self_check_items: List[Dict[str, Any]] = []
        for row_match in re.finditer(
            r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*`?(PASS|FAIL|BLOCKED)`?\s*\|\s*([^|]+?)\s*\|",
            clean_markdown,
            re.MULTILINE,
        ):
            self_check_items.append(
                {
                    "criterion_id": int(row_match.group(1)),
                    "criterion": row_match.group(2).strip(),
                    "status": row_match.group(3).strip(),
                    "notes": row_match.group(4).strip(),
                }
            )

        return {
            "schema_version": "1.0.0",
            "plan_status": plan_status,
            "bpmn_delta": delta_spec,
            "codebase_evidence_sources": [
                {
                    "id": c.id,
                    "source_path": c.source_path,
                    "layer": c.layer,
                    "domain": c.domain,
                    "status": "VERIFIED",
                }
                for c in (rag_context.chunks or [])
            ],
            "migrations": sql_blocks,
            "code_modifications": diff_blocks,
            "self_check": self_check_items,
        }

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
        logger.info("Executing BPMN Diff...")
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
        codebase_metadata = self._get_codebase_metadata(repo_path=active_repo_path)

        old_xml_preview = self._truncate_xml_for_context(request.old_bpmn_xml)
        new_xml_preview = self._truncate_xml_for_context(request.new_bpmn_xml)

        if request.temperature is not None or request.max_tokens is not None:
            llm = LLMFactory.create_llm(
                temperature=request.temperature,
                max_tokens=request.max_tokens or settings.LLM_MAX_TOKENS,
            )
        else:
            llm = get_llm()

        plan_items: List[PlanItem] = []
        total_retrieved_chunks = 0
        last_metadata: Dict[str, Any] = {}

        for idx, unit in enumerate(change_units, 1):
            unit_delta_spec = delta_to_spec_format(unit.delta)
            logger.info(
                f"[{idx}/{len(change_units)}] Retrieving RAG context for {unit.unit_id} ({unit.title})..."
            )
            rag_context = self.retriever.retrieve_for_delta(unit.delta, top_k_per_layer=8)
            total_retrieved_chunks += rag_context.total_retrieved

            plan_scope_note = None
            if len(change_units) > 1:
                plan_scope_note = (
                    f"This is Plan {idx} of {len(change_units)} (`{unit.unit_id}` — {unit.title}). "
                    f"Focus EXCLUSIVELY on this single BPMN change unit (primary nodes: {', '.join(unit.primary_node_ids)}). "
                    f"Do NOT implement or mix changes from other separate BPMN change units."
                )

            user_prompt = build_planner_prompt(
                old_bpmn_summary=old_xml_preview,
                new_bpmn_summary=new_xml_preview,
                delta_spec=unit_delta_spec,
                context=rag_context,
                custom_instructions=request.custom_instructions,
                codebase_metadata=codebase_metadata,
                target_repo_name=target_repo_name,
                plan_scope_note=plan_scope_note,
            )

            messages = [
                SystemMessage(content=MASTER_SYSTEM_PROMPT),
                HumanMessage(content=user_prompt),
            ]

            logger.info(
                f"[{idx}/{len(change_units)}] Invoking LLM ({settings.LLM_PROVIDER}:{settings.LLM_MODEL}) for {unit.unit_id}..."
            )
            response = await llm.ainvoke(messages)

            metadata: Dict[str, Any] = getattr(response, "response_metadata", {}) or {}
            last_metadata = metadata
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
                    f"LLM ({settings.LLM_PROVIDER}:{settings.LLM_MODEL}) produced 0 characters of output for {unit.unit_id} "
                    f"(finish_reason: '{finish_reason}')."
                )

            execution_spec = self._build_execution_spec(clean_markdown, unit_delta_spec, rag_context)
            execution_spec["unit_id"] = unit.unit_id
            execution_spec["unit_title"] = unit.title

            plan_items.append(
                PlanItem(
                    unit_id=unit.unit_id,
                    title=unit.title,
                    change_type=unit.change_type,
                    primary_node_ids=unit.primary_node_ids,
                    plan_markdown=clean_markdown,
                    execution_spec=execution_spec,
                    delta_summary=unit_delta_spec.get("summary", {}),
                    retrieved_chunks_count=rag_context.total_retrieved,
                )
            )

        first_plan = plan_items[0]

        return GeneratePlanResponse(
            plan_markdown=first_plan.plan_markdown,
            execution_spec=first_plan.execution_spec,
            plans=plan_items,
            total_plans=len(plan_items),
            target_repo_name=target_repo_name,
            delta_summary=full_delta_spec.get("summary", {}),
            retrieved_chunks_count=total_retrieved_chunks,
            provider=settings.LLM_PROVIDER,
            model=settings.LLM_MODEL,
            metadata=last_metadata,
        )


planner_orchestrator = PlannerOrchestrator()
