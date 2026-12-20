#!/usr/bin/env python3
"""
Run Scenario 3 (Multi-Agent + RAG) on the clean baseline `rag_index.json`
using the updated 4-agent workflow (BPMN Analyst -> Codebase Researcher ->
Implementation Planner -> Technical Reviewer + conditional revision loop)
with Rule 5 (Read+Write Symmetry) and Reviewer Hard Gate enabled.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

EVAL_DIR = Path(__file__).resolve().parent
PROJECT_DIR = EVAL_DIR.parent
BACKEND_DIR = PROJECT_DIR / "backend"
SIMPLE_CUTI_DIR = PROJECT_DIR.parent / "Simple-Cuti"

sys.path.insert(0, str(EVAL_DIR))
from evaluate_retrieval import LocalBM25Index, _extract_bpmn_delta_terms  # noqa: E402


def _load_env_file(path: Path) -> Dict[str, str]:
    env: Dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def _extract_prompt_var(path: Path, var_name: str) -> str:
    text = path.read_text(encoding="utf-8")
    m = re.search(rf'{var_name}\s*=\s*"""(.*?)"""', text, flags=re.DOTALL)
    if not m:
        raise RuntimeError(f"Could not extract {var_name} from {path}")
    return m.group(1)


def _parse_json_block(text: str) -> Dict[str, Any]:
    m = re.search(r"```json\s*\n(.*?)```", text, flags=re.DOTALL)
    raw = m.group(1).strip() if m else text.strip()
    try:
        return json.loads(raw)
    except Exception:
        m2 = re.search(r"\{.*\}", raw, flags=re.DOTALL)
        if m2:
            try:
                return json.loads(m2.group(0))
            except Exception:
                pass
    return {}


def _call_openrouter(
    system_prompt: str,
    user_prompt: str,
    api_key: str,
    model: str,
    base_url: str,
    temperature: float = 0.1,
    max_tokens: int = 12000,
) -> Tuple[str, float]:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://erp-agentic-planner.local",
            "X-Title": "ERP Agentic Planner Multi-RAG Run",
        },
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=240) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    msg = data["choices"][0]["message"]
    content = msg.get("content") or msg.get("reasoning_content") or msg.get("reasoning") or ""
    return content.strip(), elapsed_ms


def _materialize_clean_baseline(index: LocalBM25Index, dest_root: Path) -> None:
    """Reconstruct exact clean baseline files from rag_index.json so zero leakage can occur."""
    raw_chunks = index.chunks.values() if isinstance(index.chunks, dict) else index.chunks
    per_file: Dict[str, List[str]] = {}
    for ch in raw_chunks:
        sp = ch.get("source_path")
        if sp:
            per_file.setdefault(sp, []).append(ch.get("content", ""))
    for rel, parts in per_file.items():
        target = dest_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(parts), encoding="utf-8")


def _build_initial_rag_contexts(index: LocalBM25Index, bpmn_ids: List[str], terms: List[str]) -> Tuple[Dict[str, str], List[str], List[str]]:
    res = index.retrieve_single_rag(bpmn_ids, terms)
    ordered_files = res["ordered_files"]
    by_layer: Dict[str, List[str]] = {"backend": [], "frontend": [], "css": [], "docs": []}
    caps = {"backend": 300, "frontend": 220, "css": 60, "docs": 120}

    raw_chunks = index.chunks.values() if isinstance(index.chunks, dict) else index.chunks
    chunks_by_file: Dict[str, List[Dict[str, Any]]] = {}
    for ch in raw_chunks:
        sp = ch.get("source_path")
        if sp:
            chunks_by_file.setdefault(sp, []).append(ch)

    for fp in ordered_files:
        meta = res["file_meta"].get(fp, {})
        layer = meta.get("layer", "backend")
        if layer not in by_layer:
            layer = "backend"
        joined = "\n".join(c.get("content", "") for c in chunks_by_file.get(fp, []))
        lines = joined.splitlines()
        cap = caps.get(layer, 220)
        snippet = "\n".join(lines[:cap])
        if len(lines) > cap:
            snippet += f"\n... [TRUNCATED after {cap} lines of {len(lines)} total] ..."
        by_layer[layer].append(f"### File: `{fp}`\n```\n{snippet}\n```")

    return (
        {k: "\n\n".join(v) for k, v in by_layer.items()},
        ordered_files,
        sorted(index.all_source_paths),
    )


def main() -> None:
    env = _load_env_file(BACKEND_DIR / ".env")
    api_key = os.getenv("OPENROUTER_API_KEY") or env.get("OPENROUTER_API_KEY")
    model = os.getenv("LLM_MODEL") or env.get("LLM_MODEL") or "nvidia/nemotron-3-ultra-550b-a55b:free"
    base_url = os.getenv("OPENROUTER_BASE_URL") or env.get("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1"
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not found in backend/.env")

    planner_prompts_py = BACKEND_DIR / "app" / "services" / "planner" / "prompts.py"
    multi_prompts_py = BACKEND_DIR / "app" / "services" / "planner" / "strategies" / "multi_rag" / "prompts.py"

    master_sys = _extract_prompt_var(planner_prompts_py, "MASTER_SYSTEM_PROMPT")
    analyst_sys = _extract_prompt_var(multi_prompts_py, "BPMN_ANALYST_SYSTEM_PROMPT")
    researcher_sys = _extract_prompt_var(multi_prompts_py, "CODEBASE_RESEARCHER_SYSTEM_PROMPT")
    reviewer_sys = _extract_prompt_var(multi_prompts_py, "TECHNICAL_REVIEWER_SYSTEM_PROMPT")

    old_bpmn_path = SIMPLE_CUTI_DIR / "docs/bpmn/pengajuan-cuti/level-1/l1-pengajuan-cuti.bpmn"
    new_bpmn_path = SIMPLE_CUTI_DIR / "docs/bpmn/pengajuan-cuti/level-1/l1-pengajuan-cuti-update-1-act.bpmn"
    old_xml = old_bpmn_path.read_text(encoding="utf-8")
    new_xml = new_bpmn_path.read_text(encoding="utf-8")

    gt_raw = json.loads((EVAL_DIR / "retrieval_ground_truth.json").read_text(encoding="utf-8"))
    bpmn_ids, terms = _extract_bpmn_delta_terms(old_bpmn_path, new_bpmn_path, gt_raw)
    delta_summary = (
        "Changed BPMN Element IDs: " + ", ".join(bpmn_ids) + "\n"
        "Changed BPMN Terms & Annotations: " + " | ".join(terms)
    )

    index = LocalBM25Index(BACKEND_DIR / "data" / "rag_index.json")
    layer_ctx, retrieved_paths, all_files = _build_initial_rag_contexts(index, bpmn_ids, terms)

    traces: List[Dict[str, Any]] = []
    llm_calls = 0

    with tempfile.TemporaryDirectory() as tmp_dir:
        clean_root = Path(tmp_dir)
        _materialize_clean_baseline(index, clean_root)

        # --- Node 1: BPMN Analyst ---
        print("[Node 1/4] BPMN Analyst ...")
        analyst_user = (
            f"## Change Unit: unit-1 — Annual Leave Quota Deduction\n\n"
            f"### Baseline BPMN XML:\n```xml\n{old_xml}\n```\n\n"
            f"### Target BPMN XML:\n```xml\n{new_xml}\n```\n\n"
            f"### Computed BPMN Delta:\n{delta_summary}\n"
        )
        bpmn_analysis, ms1 = _call_openrouter(analyst_sys, analyst_user, api_key, model, base_url)
        llm_calls += 1
        traces.append({"node": "bpmn_analyst", "duration_ms": ms1})
        print(f"  done ({ms1} ms)")

        # --- Node 2: Codebase Researcher ---
        print("[Node 2/4] Codebase Researcher ...")
        researcher_user = (
            f"## BPMN Analyst Findings:\n{bpmn_analysis}\n\n"
            f"## Already Retrieved RAG File Paths ({len(retrieved_paths)}):\n"
            f"{', '.join(retrieved_paths)}\n\n"
            f"## Verified Repository File Paths ({len(all_files)} files):\n"
            + "\n".join(f"- {p}" for p in all_files)
            + "\n\nIdentify up to 5 additional or truncated files from Verified Repository File Paths "
              "that should be read directly from disk to verify exact signatures, frontend UI components, "
              "test doubles, or schema details."
        )
        res_text, ms2 = _call_openrouter(researcher_sys, researcher_user, api_key, model, base_url)
        llm_calls += 1
        parsed_res = _parse_json_block(res_text)
        requested_files = [f for f in (parsed_res.get("files_to_read") or []) if isinstance(f, str)][:5]

        inspected_files: List[str] = []
        be_extra: List[str] = []
        fe_extra: List[str] = []
        for rel in requested_files:
            p = clean_root / rel
            if p.exists() and p.is_file():
                lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
                snippet = "\n".join(lines[:300])
                block = f"--- [Direct File Inspection] Source: {rel} (Status: VERIFIED) ---\n{snippet}\n"
                inspected_files.append(rel)
                low = rel.lower()
                if low.startswith(("frontend/", "web/", "client/", "ui/")) or low.endswith((".tsx", ".jsx", ".css")):
                    fe_extra.append(block)
                else:
                    be_extra.append(block)
        traces.append({"node": "codebase_researcher", "duration_ms": ms2, "inspected_files": inspected_files})
        print(f"  done ({ms2} ms), inspected: {inspected_files}")

        be_ctx = layer_ctx["backend"] + ("\n\n" + "\n".join(be_extra) if be_extra else "")
        fe_ctx = layer_ctx["frontend"] + ("\n\n" + "\n".join(fe_extra) if fe_extra else "")
        extra_evidence = "\n".join(be_extra + fe_extra)

        # --- Node 3 & 4: Implementation Planner + Technical Reviewer (max_revisions=1) ---
        draft_plan = ""
        review_issues: List[str] = []
        revision = 0
        max_revisions = 1

        while True:
            is_rev = revision > 0
            print(f"[Node 3/4] Implementation Planner (rev={revision}) ...")
            directives = f"### VERIFIED BPMN ANALYST REPORT:\n{bpmn_analysis}"
            if is_rev and review_issues:
                issues_md = "\n".join(f"- {iss}" for iss in review_issues)
                directives += (
                    f"\n\n### MANDATORY REVISION DIRECTIVES FROM TECHNICAL REVIEWER (Revision #{revision}):\n"
                    f"You MUST fix EVERY technical defect below in your updated 10-section plan:\n{issues_md}\n\n"
                    f"### Previous Draft Plan (for reference — fix all defects cleanly):\n{draft_plan[:6000]}"
                )

            planner_user = f"""# TARGET REPOSITORY
simple-cuti

# VERIFIED BASELINE REPOSITORY FILES ({len(all_files)} files)
{chr(10).join('- ' + f for f in all_files)}

# BPMN DELTA SUMMARY
{delta_summary}

# BASELINE BPMN XML
```xml
{old_xml}
```

# TARGET BPMN XML
```xml
{new_xml}
```

# RETRIEVED BACKEND CONTEXT
{be_ctx}

# RETRIEVED FRONTEND CONTEXT
{fe_ctx}

# RETRIEVED CSS CONTEXT
{layer_ctx['css']}

# RETRIEVED DOCS CONTEXT
{layer_ctx['docs']}

# MULTI-AGENT DIRECTIVES
{directives}
"""
            draft_plan, ms3 = _call_openrouter(master_sys, planner_user, api_key, model, base_url)
            llm_calls += 1
            traces.append({"node": f"implementation_planner_rev{revision}", "duration_ms": ms3})
            print(f"  done ({ms3} ms, {len(draft_plan)} chars)")

            print(f"[Node 4/4] Technical Reviewer (rev={revision}) ...")
            extra_sec = f"\n\n## Directly Inspected Full Files (by Researcher):\n{extra_evidence[:10000]}" if extra_evidence else ""
            reviewer_user = (
                f"## BPMN Analyst Report:\n{bpmn_analysis}\n\n"
                f"## Retrieved Codebase Snippets (Backend):\n{be_ctx[:14000]}\n\n"
                f"## Retrieved Codebase Snippets (Frontend):\n{fe_ctx[:10000]}"
                f"{extra_sec}\n\n"
                f"## Draft Implementation Plan to Audit:\n{draft_plan}\n"
            )
            rev_text, ms4 = _call_openrouter(reviewer_sys, reviewer_user, api_key, model, base_url, temperature=0.0, max_tokens=4096)
            llm_calls += 1
            parsed_rev = _parse_json_block(rev_text)
            verdict = str(parsed_rev.get("verdict") or "APPROVE").upper()
            issues = [str(x) for x in (parsed_rev.get("critical_issues") or []) if str(x).strip()]
            traces.append({"node": f"technical_reviewer_rev{revision}", "duration_ms": ms4, "verdict": verdict, "issues": issues})
            print(f"  done ({ms4} ms) -> verdict={verdict}, issues={len(issues)}")

            if verdict == "REVISE" and issues and revision < max_revisions:
                review_issues = issues
                revision += 1
                continue
            break

    out_md = EVAL_DIR / "planning_multi_agent.md"
    out_md.write_text(draft_plan + "\n", encoding="utf-8")
    total_ms = round(sum(t["duration_ms"] for t in traces), 2)
    meta = {
        "model": model,
        "llm_calls": llm_calls,
        "revisions": revision,
        "total_latency_ms": total_ms,
        "traces": traces,
    }
    (EVAL_DIR / "multi_rag_run_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {out_md} (llm_calls={llm_calls}, total_latency_ms={total_ms})")


if __name__ == "__main__":
    main()
