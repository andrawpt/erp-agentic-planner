#!/usr/bin/env python3
"""
Clean-baseline 3-scenario benchmark runner (`No-RAG`, `Single + RAG`, `Multi-Agent + RAG`)
for Case 2 (L2 Decision Notifications) and Case 3 (L3 Submit Quota Check),
avoiding baseline leakage by constructing isolated clean baseline snapshots & RAG indexes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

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
            "X-Title": "ERP Agentic Planner Case Benchmark",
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


def _strip_l3_quota_check(files: Dict[str, str]) -> None:
    """Remove L3S-QUOTA submit check from Simple-Cuti files so L3 target is not leaked."""
    dr = "backend/internal/leave/domain/leave_request.go"
    if dr in files:
        files[dr] = files[dr].replace('\tTraceQuotaCheck = "L3S-QUOTA"\n', "")

    st = "backend/internal/leave/adapter/postgres/store.go"
    if st in files:
        files[st] = files[st].replace(
            "// Create is LV-001 + L3S-QUOTA: ensures annual quota exists, verifies remaining quota covers\n// the requested days (without deducting yet), and writes the request and its event atomically.",
            "// Create is LV-001: ensures annual quota exists and writes the request and its event atomically.",
        )
        files[st] = re.sub(
            r"\t\tvar totalDays, usedDays int.*?return domain\.ErrInsufficientQuota\n\t\t\}\n",
            "",
            files[st],
            flags=re.DOTALL,
        )

    lt = "backend/internal/leave/leavetest/store.go"
    if lt in files:
        files[lt] = re.sub(
            r"func \(s \*Store\) Create\(_ context\.Context, r domain\.LeaveRequest, trace string\) \(domain\.LeaveRequest, error\) \{.*?\n\}",
            """func (s *Store) Create(_ context.Context, r domain.LeaveRequest, trace string) (domain.LeaveRequest, error) {
\ts.ensureQuota(r.EmployeeID, r.StartDate.Year(), r.CreatedAt)
\tr.ID = fmt.Sprintf("r%d", len(s.Saved)+1)
\ts.Saved[r.ID] = r
\ts.Log = append(s.Log, Event{r.ID, trace})
\treturn r, nil
}""",
            files[lt],
            flags=re.DOTALL,
        )


def _strip_l2_notifications(files: Dict[str, str]) -> None:
    """Remove L2 notifications (000004 + code) so L2 target is not leaked."""
    for k in list(files.keys()):
        if "000004_notifications" in k:
            del files[k]

    dr = "backend/internal/leave/domain/leave_request.go"
    if dr in files:
        files[dr] = files[dr].replace('\tTraceNotify     = "LV-005"\n', "").replace('\tTraceNotify  = "LV-005"\n', "")
        files[dr] = re.sub(r"\ntype Notification struct \{.*?\n// NewDecisionNotification.*?\n\}\n", "\n", files[dr], flags=re.DOTALL)

    sv = "backend/internal/leave/application/service.go"
    if sv in files:
        files[sv] = files[sv].replace('\t"log/slog"\n', "")
        files[sv] = re.sub(r"\t// Notifications lists.*?\n\tMarkNotificationRead\(.*?\n", "", files[sv], flags=re.DOTALL)
        files[sv] = re.sub(r"// EmailSender.*?type Service struct \{.*?\n\}", "type Service struct {\n\tStore Store\n\tNow   func() time.Time\n}", files[sv], flags=re.DOTALL)
        files[sv] = re.sub(r"\tif s\.EmailSender != nil \{.*?\treturn decided, nil", "\treturn decided, nil", files[sv], flags=re.DOTALL)
        files[sv] = re.sub(r"// Notifications lists in-app.*?\nfunc \(s Service\) MarkNotificationRead.*?\n\}\n", "", files[sv], flags=re.DOTALL)

    st = "backend/internal/leave/adapter/postgres/store.go"
    if st in files:
        files[st] = re.sub(
            r"\t\tif err := event\(ctx, tx, req\.ID, req\.ReviewerID, trace, req\.Status, req\); err != nil \{.*?func scanNotification\(row pgx\.Row\) \(domain\.Notification, error\) \{.*?\n\}",
            """\t\treturn event(ctx, tx, req.ID, req.ReviewerID, trace, req.Status, req)
\t})
}""",
            files[st],
            flags=re.DOTALL,
        )

    hd = "backend/internal/leave/adapter/http/handler.go"
    if hd in files:
        files[hd] = files[hd].replace('\tmux.HandleFunc("GET /api/v1/notifications", h.notifications)\n', "")
        files[hd] = files[hd].replace('\tmux.HandleFunc("POST /api/v1/notifications/{id}/read", h.markNotificationRead)\n', "")
        files[hd] = re.sub(r"func \(h Handler\) notifications\(.*?\nfunc \(h Handler\) markNotificationRead\(.*?\n\}\n", "", files[hd], flags=re.DOTALL)

    lt = "backend/internal/leave/leavetest/store.go"
    if lt in files:
        files[lt] = files[lt].replace("\tNotificationsList []domain.Notification\n", "")
        files[lt] = re.sub(r"\tat := r\.CreatedAt.*?func \(s \*Store\) MarkNotificationRead.*?\n\}", "\treturn nil\n}", files[lt], flags=re.DOTALL)

    api_ts = "frontend/lib/api.ts"
    if api_ts in files:
        files[api_ts] = re.sub(r"\nexport interface Notification \{.*?\n\}\n", "\n", files[api_ts], flags=re.DOTALL)
        files[api_ts] = re.sub(r"\n/\*\* LV-007.*?\nexport function markNotificationRead.*?\n\}\n", "\n", files[api_ts], flags=re.DOTALL)

    ws = "frontend/features/leave/leave-workspace.tsx"
    if ws in files:
        files[ws] = re.sub(r",\s*type Notification", "", files[ws])
        files[ws] = re.sub(r",\s*listNotifications,\s*markNotificationRead", "", files[ws])
        files[ws] = files[ws].replace("  const [notifications, setNotifications] = useState<Notification[]>([]);\n", "")
        files[ws] = files[ws].replace(", listNotifications(actorId)", "")
        files[ws] = files[ws].replace(", notifList", "")
        files[ws] = files[ws].replace("        setNotifications(notifList);\n", "")
        files[ws] = re.sub(r"\n  async function handleMarkRead.*?\n  \}\n", "\n", files[ws], flags=re.DOTALL)
        files[ws] = files[ws].replace("  const unreadCount = notifications.filter((n) => !n.isRead).length;\n", "")
        files[ws] = re.sub(r"          \{notifications\.length > 0 && \(\n.*?\n          \)\}\n", "", files[ws], flags=re.DOTALL)

    css = "frontend/features/leave/leave.css"
    if css in files:
        files[css] = re.sub(r"\n\.leave-notifications \{.*", "", files[css], flags=re.DOTALL)


def _classify_layer(rel: str) -> Tuple[str, str]:
    low = rel.lower()
    if low.endswith(".css"):
        return "css", "leave"
    if low.endswith(".md") or low.startswith("docs/"):
        return "docs", "bpmn" if "bpmn" in low else "readme"
    if low.startswith("frontend/") or low.endswith((".tsx", ".ts", ".jsx", ".js")):
        return "frontend", "leave"
    return "backend", "leave"


def _build_clean_baseline_files(case: str) -> Dict[str, str]:
    """Read current Simple-Cuti source files and strip target-case features cleanly."""
    base_index = json.loads((BACKEND_DIR / "data" / "rag_index.json").read_text(encoding="utf-8"))
    tracked_paths = {c["source_path"] for c in base_index["chunks"] if c.get("source_path")}
    tracked_paths.update({
        "backend/migrations/000003_leave_quotas.up.sql",
        "backend/migrations/000003_leave_quotas.down.sql",
        "backend/migrations/000004_notifications.up.sql",
        "backend/migrations/000004_notifications.down.sql",
    })

    files: Dict[str, str] = {}
    for rel in sorted(tracked_paths):
        p = SIMPLE_CUTI_DIR / rel
        if p.exists() and p.is_file():
            files[rel] = p.read_text(encoding="utf-8", errors="replace")

    _strip_l3_quota_check(files)
    if case == "l2":
        _strip_l2_notifications(files)
    return files


def _write_temp_rag_index(files: Dict[str, str], out_path: Path) -> None:
    chunks: List[Dict[str, Any]] = []
    lengths: List[int] = []
    for idx, (rel, content) in enumerate(sorted(files.items()), 1):
        layer, domain = _classify_layer(rel)
        tokens = [t for t in re.split(r"[^a-z0-9]+", f"{content} {rel} {domain}".lower()) if len(t) > 1]
        lengths.append(len(tokens))
        bpmn_ids = sorted(set(re.findall(r"\b(?:LV-\d+|L3S-[A-Z0-9-]+|GW-[A-Z0-9-]+|Activity_[A-Za-z0-9]+)\b", content)))
        chunks.append({
            "id": f"chunk:{idx}:{rel}",
            "content": content,
            "source_path": rel,
            "layer": layer,
            "type": Path(rel).suffix.lstrip(".") or "text",
            "domain": domain,
            "bpmn_ids": bpmn_ids,
            "metadata": {},
            "score": None,
        })
    avg_len = sum(lengths) / len(lengths) if lengths else 100.0
    out_path.write_text(json.dumps({"avg_doc_len": avg_len, "chunks": chunks}, indent=2), encoding="utf-8")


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

    return ({k: "\n\n".join(v) for k, v in by_layer.items()}, ordered_files, sorted(index.all_source_paths))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run clean-baseline 3-scenario benchmark for L2 or L3.")
    parser.add_argument("--case", choices=["l2", "l3"], required=True)
    args = parser.parse_args()

    env = _load_env_file(BACKEND_DIR / ".env")
    api_key = os.getenv("OPENROUTER_API_KEY") or env.get("OPENROUTER_API_KEY")
    model = os.getenv("LLM_MODEL") or env.get("LLM_MODEL") or "nvidia/nemotron-3-ultra-550b-a55b:free"
    base_url = os.getenv("OPENROUTER_BASE_URL") or env.get("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1"
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not found")

    if args.case == "l2":
        old_bpmn_path = SIMPLE_CUTI_DIR / "docs/bpmn/pengajuan-cuti/level-2/l2-permintaan-cuti.bpmn"
        new_bpmn_path = EVAL_DIR / "bpmn_cases/l2-permintaan-cuti-v2.bpmn"
        gt_path = EVAL_DIR / "retrieval_ground_truth_l2_notifications.json"
        unit_title = "Decision Notification (LV-005 & LV-007)"
    else:
        old_bpmn_path = SIMPLE_CUTI_DIR / "docs/bpmn/pengajuan-cuti/level-3/l3-ajukan-permintaan-cuti.bpmn"
        new_bpmn_path = EVAL_DIR / "bpmn_cases/l3-ajukan-cuti-v2.bpmn"
        gt_path = EVAL_DIR / "retrieval_ground_truth_l3_quota_check.json"
        unit_title = "Submit Remaining Quota Check (L3S-QUOTA)"

    old_xml = old_bpmn_path.read_text(encoding="utf-8")
    new_xml = new_bpmn_path.read_text(encoding="utf-8")
    gt_raw = json.loads(gt_path.read_text(encoding="utf-8"))
    bpmn_ids, terms = _extract_bpmn_delta_terms(old_bpmn_path, new_bpmn_path, gt_raw)
    delta_summary = "Changed BPMN Element IDs: " + ", ".join(bpmn_ids) + "\nChanged BPMN Terms & Annotations: " + " | ".join(terms)

    planner_prompts_py = BACKEND_DIR / "app" / "services" / "planner" / "prompts.py"
    multi_prompts_py = BACKEND_DIR / "app" / "services" / "planner" / "strategies" / "multi_rag" / "prompts.py"
    master_sys = _extract_prompt_var(planner_prompts_py, "MASTER_SYSTEM_PROMPT")
    analyst_sys = _extract_prompt_var(multi_prompts_py, "BPMN_ANALYST_SYSTEM_PROMPT")
    researcher_sys = _extract_prompt_var(multi_prompts_py, "CODEBASE_RESEARCHER_SYSTEM_PROMPT")
    reviewer_sys = _extract_prompt_var(multi_prompts_py, "TECHNICAL_REVIEWER_SYSTEM_PROMPT")

    baseline_files = _build_clean_baseline_files(args.case)
    rag_index_out = EVAL_DIR / f"rag_index_{args.case}_baseline.json"
    _write_temp_rag_index(baseline_files, rag_index_out)
    index = LocalBM25Index(rag_index_out)
    layer_ctx, retrieved_paths, all_files = _build_initial_rag_contexts(index, bpmn_ids, terms)

    # 1. Single No-RAG
    print(f"[{args.case}] [1/3] Running single_no_rag ...")
    no_rag_user = f"# TARGET REPOSITORY\nsimple-cuti\n\n# SCENARIO\nSCENARIO: Single Agent WITHOUT RAG.\n\n# BPMN DELTA SUMMARY\n{delta_summary}\n\n# BASELINE BPMN XML\n```xml\n{old_xml}\n```\n\n# TARGET BPMN XML\n```xml\n{new_xml}\n```\n\n# RETRIEVED CODEBASE CONTEXT\nRAG DISABLED.\n"
    no_rag_md, no_rag_ms = _call_openrouter(master_sys, no_rag_user, api_key, model, base_url)
    (EVAL_DIR / f"planning_{args.case}_no_rag.md").write_text(no_rag_md + "\n", encoding="utf-8")
    print(f"[{args.case}]   done ({no_rag_ms} ms)")

    # 2. Single + RAG
    print(f"[{args.case}] [2/3] Running single_rag ...")
    single_rag_user = f"# TARGET REPOSITORY\nsimple-cuti\n\n# VERIFIED BASELINE REPOSITORY FILES ({len(all_files)} files)\n{chr(10).join('- ' + f for f in all_files)}\n\n# BPMN DELTA SUMMARY\n{delta_summary}\n\n# BASELINE BPMN XML\n```xml\n{old_xml}\n```\n\n# TARGET BPMN XML\n```xml\n{new_xml}\n```\n\n# RETRIEVED BACKEND CONTEXT\n{layer_ctx['backend']}\n\n# RETRIEVED FRONTEND CONTEXT\n{layer_ctx['frontend']}\n\n# RETRIEVED CSS CONTEXT\n{layer_ctx['css']}\n\n# RETRIEVED DOCS CONTEXT\n{layer_ctx['docs']}\n"
    srag_md, srag_ms = _call_openrouter(master_sys, single_rag_user, api_key, model, base_url)
    (EVAL_DIR / f"planning_{args.case}_single_rag.md").write_text(srag_md + "\n", encoding="utf-8")
    print(f"[{args.case}]   done ({srag_ms} ms)")

    # 3. Multi-Agent + RAG
    print(f"[{args.case}] [3/3] Running multi_rag ...")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, content in baseline_files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")

        analyst_user = f"## Change Unit: {args.case} — {unit_title}\n\n### Baseline BPMN XML:\n```xml\n{old_xml}\n```\n\n### Target BPMN XML:\n```xml\n{new_xml}\n```\n\n### Computed BPMN Delta:\n{delta_summary}\n"
        bpmn_analysis, ms1 = _call_openrouter(analyst_sys, analyst_user, api_key, model, base_url)

        researcher_user = (
            f"## BPMN Analyst Findings:\n{bpmn_analysis}\n\n"
            f"## Already Retrieved RAG File Paths ({len(retrieved_paths)}):\n{', '.join(retrieved_paths)}\n\n"
            f"## Verified Repository File Paths ({len(all_files)} files):\n" + "\n".join(f"- {p}" for p in all_files)
        )
        res_txt, ms2 = _call_openrouter(researcher_sys, researcher_user, api_key, model, base_url)
        req_files = [f for f in (_parse_json_block(res_txt).get("files_to_read") or []) if isinstance(f, str)][:5]
        be_extra, fe_extra, inspected = [], [], []
        for rel in req_files:
            p = root / rel
            if p.exists() and p.is_file():
                snip = "\n".join(p.read_text(encoding="utf-8", errors="replace").splitlines()[:300])
                blk = f"--- [Direct File Inspection] Source: {rel} (Status: VERIFIED) ---\n{snip}\n"
                inspected.append(rel)
                if rel.lower().startswith(("frontend/", "web/")) or rel.lower().endswith((".tsx", ".css")):
                    fe_extra.append(blk)
                else:
                    be_extra.append(blk)

        be_ctx = layer_ctx["backend"] + ("\n\n" + "\n".join(be_extra) if be_extra else "")
        fe_ctx = layer_ctx["frontend"] + ("\n\n" + "\n".join(fe_extra) if fe_extra else "")
        extra_ev = "\n".join(be_extra + fe_extra)

        draft, rev_issues, rev, total_multi_ms = "", [], 0, ms1 + ms2
        while True:
            directives = f"### VERIFIED BPMN ANALYST REPORT:\n{bpmn_analysis}"
            if rev > 0 and rev_issues:
                directives += "\n\n### MANDATORY REVISION DIRECTIVES:\n" + "\n".join(f"- {x}" for x in rev_issues) + f"\n\n### Previous Draft:\n{draft[:6000]}"
            p_user = f"# TARGET REPOSITORY\nsimple-cuti\n\n# VERIFIED BASELINE REPOSITORY FILES ({len(all_files)} files)\n{chr(10).join('- ' + f for f in all_files)}\n\n# BPMN DELTA SUMMARY\n{delta_summary}\n\n# BASELINE BPMN XML\n```xml\n{old_xml}\n```\n\n# TARGET BPMN XML\n```xml\n{new_xml}\n```\n\n# RETRIEVED BACKEND CONTEXT\n{be_ctx}\n\n# RETRIEVED FRONTEND CONTEXT\n{fe_ctx}\n\n# RETRIEVED CSS CONTEXT\n{layer_ctx['css']}\n\n# RETRIEVED DOCS CONTEXT\n{layer_ctx['docs']}\n\n# MULTI-AGENT DIRECTIVES\n{directives}\n"
            draft, ms3 = _call_openrouter(master_sys, p_user, api_key, model, base_url)
            total_multi_ms += ms3

            extra_sec = f"\n\n## Directly Inspected Full Files (by Researcher):\n{extra_ev[:10000]}" if extra_ev else ""
            r_user = f"## BPMN Analyst Report:\n{bpmn_analysis}\n\n## Retrieved Codebase Snippets (Backend):\n{be_ctx[:14000]}\n\n## Retrieved Codebase Snippets (Frontend):\n{fe_ctx[:10000]}{extra_sec}\n\n## Draft Implementation Plan to Audit:\n{draft}\n"
            r_txt, ms4 = _call_openrouter(reviewer_sys, r_user, api_key, model, base_url, temperature=0.0, max_tokens=4096)
            total_multi_ms += ms4
            parsed_r = _parse_json_block(r_txt)
            verdict = str(parsed_r.get("verdict") or "APPROVE").upper()
            issues = [str(x) for x in (parsed_r.get("critical_issues") or []) if str(x).strip()]
            if verdict == "REVISE" and issues and rev < 1:
                rev_issues = issues
                rev += 1
                continue
            break

    (EVAL_DIR / f"planning_{args.case}_multi_rag.md").write_text(draft + "\n", encoding="utf-8")
    meta = {
        "case": args.case,
        "model": model,
        "single_no_rag_ms": no_rag_ms,
        "single_rag_ms": srag_ms,
        "multi_rag_ms": round(total_multi_ms, 2),
        "multi_revisions": rev,
        "inspected_files": inspected,
    }
    (EVAL_DIR / f"{args.case}_run_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"[{args.case}] All 3 scenarios complete:", meta)


if __name__ == "__main__":
    main()
