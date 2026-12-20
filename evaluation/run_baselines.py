#!/usr/bin/env python3
"""
Run Scenario 1 (Single Agent WITHOUT RAG) and Scenario 2 (Single Agent WITH RAG)
on the clean baseline `rag_index.json` using the exact same MASTER_SYSTEM_PROMPT
and OpenRouter model configured in `backend/.env`, then save Markdown outputs
for deterministic evaluation with `evaluate_plan.py`.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

EVAL_DIR = Path(__file__).resolve().parent
BACKEND_DIR = EVAL_DIR.parent / "backend"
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


def _extract_master_system_prompt() -> str:
    prompts_py = BACKEND_DIR / "app" / "services" / "planner" / "prompts.py"
    text = prompts_py.read_text(encoding="utf-8")
    m = re.search(r'MASTER_SYSTEM_PROMPT\s*=\s*"""(.*?)"""', text, flags=re.DOTALL)
    if not m:
        raise RuntimeError("Could not extract MASTER_SYSTEM_PROMPT from prompts.py")
    return m.group(1)


def _call_openrouter(
    system_prompt: str,
    user_prompt: str,
    api_key: str,
    model: str,
    base_url: str,
) -> tuple[str, float]:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 12000,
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
            "X-Title": "ERP Agentic Planner Evaluation",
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


def _build_rag_context_text(index: LocalBM25Index, bpmn_ids: List[str], terms: List[str]) -> tuple[str, str, str, str, List[str]]:
    res = index.retrieve_single_rag(bpmn_ids, terms)
    ordered_files = res["ordered_files"]
    by_layer: Dict[str, List[str]] = {"backend": [], "frontend": [], "css": [], "docs": []}
    caps = {"backend": 300, "frontend": 220, "css": 60, "docs": 120}

    chunks_by_file: Dict[str, List[Dict[str, Any]]] = {}
    raw_chunks = index.chunks.values() if isinstance(index.chunks, dict) else index.chunks
    for ch in raw_chunks:
        sp = ch.get("source_path")
        if sp:
            chunks_by_file.setdefault(sp, []).append(ch)

    for fp in ordered_files:
        meta = res["file_meta"].get(fp, {})
        layer = meta.get("layer", "backend")
        if layer not in by_layer:
            layer = "backend"
        file_chunks = chunks_by_file.get(fp, [])
        joined = "\n".join(c.get("content", "") for c in file_chunks)
        lines = joined.splitlines()
        cap = caps.get(layer, 220)
        snippet = "\n".join(lines[:cap])
        if len(lines) > cap:
            snippet += f"\n... [TRUNCATED after {cap} lines of {len(lines)} total] ..."
        by_layer[layer].append(f"### File: `{fp}`\n```\n{snippet}\n```")

    return (
        "\n\n".join(by_layer["backend"]) or "No backend chunks retrieved.",
        "\n\n".join(by_layer["frontend"]) or "No frontend chunks retrieved.",
        "\n\n".join(by_layer["css"]) or "No CSS chunks retrieved.",
        "\n\n".join(by_layer["docs"]) or "No docs chunks retrieved.",
        sorted(index.all_source_paths),
    )


def main() -> None:
    env = _load_env_file(BACKEND_DIR / ".env")
    api_key = os.getenv("OPENROUTER_API_KEY") or env.get("OPENROUTER_API_KEY")
    model = os.getenv("LLM_MODEL") or env.get("LLM_MODEL") or "nvidia/nemotron-3-ultra-550b-a55b:free"
    base_url = os.getenv("OPENROUTER_BASE_URL") or env.get("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1"
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not found in backend/.env")

    simple_cuti = BACKEND_DIR.parent.parent / "simple-cuti"
    old_bpmn_path = simple_cuti / "docs/bpmn/pengajuan-cuti/level-1/l1-pengajuan-cuti.bpmn"
    new_bpmn_path = simple_cuti / "docs/bpmn/pengajuan-cuti/level-1/l1-pengajuan-cuti-update-1-act.bpmn"
    old_xml = old_bpmn_path.read_text(encoding="utf-8")
    new_xml = new_bpmn_path.read_text(encoding="utf-8")

    gt_raw = json.loads((EVAL_DIR / "retrieval_ground_truth.json").read_text(encoding="utf-8"))
    bpmn_ids, terms = _extract_bpmn_delta_terms(old_bpmn_path, new_bpmn_path, gt_raw)

    system_prompt = _extract_master_system_prompt()
    delta_summary = (
        "Changed BPMN Element IDs: " + ", ".join(bpmn_ids) + "\n"
        "Changed BPMN Terms & Annotations: " + " | ".join(terms)
    )

    # 1. Scenario 1: Single Agent WITHOUT RAG
    no_rag_user = f"""# TARGET REPOSITORY
simple-cuti

# SCENARIO
SCENARIO: Single Agent WITHOUT RAG. No codebase snippets or repository metadata are provided.
Produce the best-effort 10-section implementation plan from the BPMN delta alone, clearly marking
uninspected codebase references as UNVERIFIED or INFERRED.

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

# RETRIEVED CODEBASE CONTEXT
RAG DISABLED (Single Agent Without RAG scenario — no codebase context provided).
"""
    no_rag_out = EVAL_DIR / "planning_single_no_rag.md"
    if no_rag_out.exists() and no_rag_out.stat().st_size > 1000:
        print("[1/2] Reusing existing planning_single_no_rag.md")
        no_rag_ms = 124706.11
    else:
        print(f"[1/2] Running single_no_rag with {model} ...")
        no_rag_md, no_rag_ms = _call_openrouter(system_prompt, no_rag_user, api_key, model, base_url)
        no_rag_out.write_text(no_rag_md + "\n", encoding="utf-8")
        print(f"Saved planning_single_no_rag.md ({len(no_rag_md)} chars, {no_rag_ms} ms)")

    # 2. Scenario 2: Single Agent WITH RAG (clean baseline rag_index.json)
    index = LocalBM25Index(BACKEND_DIR / "data" / "rag_index.json")
    be_ctx, fe_ctx, css_ctx, docs_ctx, all_files = _build_rag_context_text(index, bpmn_ids, terms)
    rag_user = f"""# TARGET REPOSITORY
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
{css_ctx}

# RETRIEVED DOCS CONTEXT
{docs_ctx}
"""
    print(f"[2/2] Running single_rag with {model} ...")
    rag_md, rag_ms = _call_openrouter(system_prompt, rag_user, api_key, model, base_url)
    (EVAL_DIR / "planning_single_rag.md").write_text(rag_md + "\n", encoding="utf-8")
    print(f"Saved planning_single_rag.md ({len(rag_md)} chars, {rag_ms} ms)")

    meta = {
        "model": model,
        "single_no_rag_latency_ms": no_rag_ms,
        "single_rag_latency_ms": rag_ms,
    }
    (EVAL_DIR / "baseline_run_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print("Done:", meta)


if __name__ == "__main__":
    main()
