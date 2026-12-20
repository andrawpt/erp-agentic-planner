#!/usr/bin/env python3
"""
Deterministic Evaluator: Compare a Planner's Canonical Change Manifest (or raw 10-section
Markdown plan) against a Frontier Agent's Ground Truth Manifest.

Zero LLM calls — 100% reproducible, transparent weighted scoring (0-100) with
Precision / Recall / F1 and False-Positive / False-Negative diagnostics.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from plan_to_template import plan_markdown_to_template


# Default dimension weights (sum = 100.0)
DEFAULT_WEIGHTS: Dict[str, float] = {
    "plan_status": 10.0,
    "files_changed": 25.0,
    "database": 15.0,
    "api": 15.0,
    "code_symbols": 15.0,
    "invariants": 20.0,
}


def _norm_basic(s: str) -> str:
    return re.sub(r"\s+", " ", str(s).strip()).lower()


def _norm_identifier(s: str) -> str:
    """Normalize table/column/symbol names: lowercase, strip underscores, singularize simple trailing 's'."""
    t = re.sub(r"[^a-z0-9]", "", str(s).lower())
    if len(t) > 4 and t.endswith("s") and not t.endswith("ss"):
        t = t[:-1]
    return t


def _norm_path(s: str) -> str:
    p = str(s).strip().replace("\\", "/").lstrip("./")
    p = re.sub(r"^[ab]/", "", p)
    return p.lower()


def _norm_endpoint(s: str) -> str:
    t = re.sub(r"\s+", " ", str(s).strip())
    t = t.split("?")[0]
    t = re.sub(r"\{[^}]+\}", "{id}", t)
    t = re.sub(r":[a-zA-Z_][a-zA-Z0-9_]*", "{id}", t)
    return t.rstrip("/").lower()


def _set_prf1(
    predicted: Iterable[Any],
    ground_truth: Iterable[Any],
    normalizer: Callable[[Any], str] = _norm_basic,
) -> Dict[str, Any]:
    pred_map: Dict[str, str] = {}
    for x in predicted or []:
        k = normalizer(x)
        if k and k not in pred_map:
            pred_map[k] = str(x)

    gt_map: Dict[str, str] = {}
    for x in ground_truth or []:
        k = normalizer(x)
        if k and k not in gt_map:
            gt_map[k] = str(x)

    pred_keys = set(pred_map.keys())
    gt_keys = set(gt_map.keys())

    if not pred_keys and not gt_keys:
        return {
            "precision": 1.0,
            "recall": 1.0,
            "f1": 1.0,
            "matched": [],
            "missing": [],
            "extra": [],
        }

    matched_keys = pred_keys & gt_keys
    missing_keys = gt_keys - pred_keys
    extra_keys = pred_keys - gt_keys

    precision = len(matched_keys) / len(pred_keys) if pred_keys else 0.0
    recall = len(matched_keys) / len(gt_keys) if gt_keys else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "matched": sorted(gt_map[k] for k in matched_keys),
        "missing": sorted(gt_map[k] for k in missing_keys),
        "extra": sorted(pred_map[k] for k in extra_keys),
    }


def _migration_file_normalizer(path: str) -> str:
    """
    Normalize migration filenames so minor pluralization differences like
    `000003_leave_quota.up.sql` vs `000003_leave_quotas.up.sql` match cleanly.
    """
    p = _norm_path(path)
    parts = p.rsplit("/", 1)
    fname = parts[-1]
    prefix = parts[0] + "/" if len(parts) > 1 else ""
    m = re.match(r"^(\d+)_(.+?)\.(up|down)\.sql$", fname)
    if m:
        num, slug, direction = m.groups()
        return f"{prefix}{num}_{_norm_identifier(slug)}.{direction}.sql"
    return p


def _load_env_vars(env_path: Path) -> Dict[str, str]:
    env_vars: Dict[str, str] = {}
    if not env_path.exists():
        return env_vars
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env_vars[k.strip()] = v.strip().strip('"').strip("'")
    return env_vars


def _resolve_llm_config(model_override: str | None = None) -> Dict[str, str]:
    default_env = Path(__file__).resolve().parents[1] / "backend" / ".env"
    file_env = _load_env_vars(default_env)

    def _get(key: str, default: str = "") -> str:
        return os.environ.get(key) or file_env.get(key) or default

    provider = _get("LLM_PROVIDER", "openrouter").lower()
    model = model_override or _get("LLM_MODEL", "deepseek/deepseek-v4.1-flash-1017")

    provider_map = {
        "openrouter": (_get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"), _get("OPENROUTER_API_KEY")),
        "nvidia": (_get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"), _get("NVIDIA_API_KEY")),
        "groq": (_get("GROQ_BASE_URL", "https://api.groq.com/openai/v1"), _get("GROQ_API_KEY")),
        "openai": (_get("OPENAI_BASE_URL", "https://api.openai.com/v1"), _get("OPENAI_API_KEY")),
        "ollama": (_get("OLLAMA_BASE_URL", "http://localhost:11434") + "/v1", "ollama"),
    }
    base_url, api_key = provider_map.get(provider, provider_map["openrouter"])
    return {"provider": provider, "base_url": base_url.rstrip("/"), "api_key": api_key, "model": model}


def _llm_semantic_match(
    missing_gt: List[str],
    extra_pred: List[str],
    category: str,
    cfg: Dict[str, str],
) -> List[Dict[str, str]]:
    """Ask an LLM (temperature=0) to pair semantically equivalent items between missing GT and extra predicted items."""
    if not missing_gt or not extra_pred or not cfg.get("api_key"):
        return []

    prompt = (
        f"You are a strict software-architecture equivalence matcher for category `{category}`.\n"
        f"Given Ground Truth items (`missing`) and Predicted items (`extra`) from two implementations of the SAME BPMN feature, "
        f"identify ONLY 1-to-1 pairs that serve the exact same functional/semantic role despite different naming/spelling "
        f"(e.g., `GET /api/v1/leave-quota` == `GET /api/v1/leave-quotas`, `QUOTA_EXCEEDED` == `INSUFFICIENT_QUOTA`, "
        f"`GetOrCreateQuota` == `ensureQuota`).\n\n"
        f"Rules:\n"
        f"- Each `gt` item and each `pred` item may appear at most ONCE.\n"
        f"- Do NOT force-match items that have genuinely different responsibilities or layers.\n"
        f"- Return ONLY valid JSON: {{\"matches\": [{{\"gt\": \"...\", \"pred\": \"...\", \"reason\": \"...\"}}]}}\n\n"
        f"Ground Truth (`missing`): {json.dumps(missing_gt)}\n"
        f"Predicted (`extra`): {json.dumps(extra_pred)}\n"
    )

    body = json.dumps(
        {
            "model": cfg["model"],
            "temperature": 0.0,
            "max_tokens": 4096,
            "messages": [
                {"role": "system", "content": "Respond ONLY with valid JSON."},
                {"role": "user", "content": prompt},
            ],
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        f"{cfg['base_url']}/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg['api_key']}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        msg = payload["choices"][0]["message"]
        content = msg.get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not isinstance(content, str) or not content.strip():
            content = msg.get("reasoning_content") or msg.get("reasoning") or ""
        if not isinstance(content, str) or not content.strip():
            return []
        m = re.search(r"\{.*\}", content, re.DOTALL)
        parsed = json.loads(m.group(0) if m else content)
        raw_matches = parsed.get("matches") or []
    except (urllib.error.URLError, KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError, TimeoutError):
        return []

    valid_gt = set(missing_gt)
    valid_pred = set(extra_pred)
    used_gt: Set[str] = set()
    used_pred: Set[str] = set()
    clean: List[Dict[str, str]] = []
    for item in raw_matches:
        if not isinstance(item, dict):
            continue
        gt_val = str(item.get("gt", ""))
        pred_val = str(item.get("pred", ""))
        if gt_val in valid_gt and pred_val in valid_pred and gt_val not in used_gt and pred_val not in used_pred:
            used_gt.add(gt_val)
            used_pred.add(pred_val)
            clean.append({"gt": gt_val, "pred": pred_val, "reason": str(item.get("reason", ""))})
    return clean


def _apply_semantic_matches(metric: Dict[str, Any], matches: List[Dict[str, str]]) -> Dict[str, Any]:
    if not matches:
        return metric
    matched_gt = {m["gt"] for m in matches}
    matched_pred = {m["pred"] for m in matches}

    new_matched = sorted(set(metric["matched"]) | matched_gt)
    new_missing = [x for x in metric["missing"] if x not in matched_gt]
    new_extra = [x for x in metric["extra"] if x not in matched_pred]

    total_pred = len(new_matched) + len(new_extra)
    total_gt = len(new_matched) + len(new_missing)
    precision = len(new_matched) / total_pred if total_pred else 0.0
    recall = len(new_matched) / total_gt if total_gt else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "matched": new_matched,
        "missing": new_missing,
        "extra": new_extra,
        "semantic_matches": matches,
    }


def evaluate_manifests(
    predicted: Dict[str, Any],
    ground_truth: Dict[str, Any],
    weights: Dict[str, float] | None = None,
    use_llm_match: bool = False,
    llm_model: str | None = None,
) -> Dict[str, Any]:
    w = weights or DEFAULT_WEIGHTS

    # 1. Plan Status (Exact match)
    pred_status = str(predicted.get("plan_status", "")).upper()
    gt_status = str(ground_truth.get("plan_status", "READY")).upper()
    status_score = 1.0 if pred_status == gt_status else 0.0

    # 2. Files Changed (DB + Backend + Frontend)
    pred_files = predicted.get("files_changed", {})
    gt_files = ground_truth.get("files_changed", {})

    db_files_m = _set_prf1(pred_files.get("database", []), gt_files.get("database", []), _migration_file_normalizer)
    be_files_m = _set_prf1(pred_files.get("backend", []), gt_files.get("backend", []), _norm_path)
    fe_files_m = _set_prf1(pred_files.get("frontend", []), gt_files.get("frontend", []), _norm_path)
    files_score = round((db_files_m["f1"] * 0.2 + be_files_m["f1"] * 0.45 + fe_files_m["f1"] * 0.35), 4)

    # 3. Database & Migrations
    pred_db = predicted.get("database", {})
    gt_db = ground_truth.get("database", {})
    tables_m = _set_prf1(pred_db.get("tables", []), gt_db.get("tables", []), _norm_identifier)
    cols_m = _set_prf1(pred_db.get("columns", []), gt_db.get("columns", []), _norm_identifier)
    mig_flags_ok = (
        int(bool(pred_db.get("has_forward_migration")) == bool(gt_db.get("has_forward_migration")))
        + int(bool(pred_db.get("has_rollback_migration")) == bool(gt_db.get("has_rollback_migration")))
    ) / 2.0
    db_score = round((tables_m["f1"] * 0.4 + cols_m["f1"] * 0.4 + mig_flags_ok * 0.2), 4)

    # 4. API & Contracts
    pred_api = predicted.get("api", {})
    gt_api = ground_truth.get("api", {})
    ep_m = _set_prf1(pred_api.get("endpoints", []), gt_api.get("endpoints", []), _norm_endpoint)
    err_m = _set_prf1(pred_api.get("error_codes", []), gt_api.get("error_codes", []), _norm_basic)

    # 5. Code Symbols (Backend + Frontend)
    pred_sym = predicted.get("code_symbols", {})
    gt_sym = ground_truth.get("code_symbols", {})
    be_sym_m = _set_prf1(pred_sym.get("backend", []), gt_sym.get("backend", []), _norm_identifier)
    fe_sym_m = _set_prf1(pred_sym.get("frontend", []), gt_sym.get("frontend", []), _norm_identifier)

    # Optional Hybrid LLM Semantic Equivalence Matching for naming-free categories only
    strict_api_score = round((ep_m["f1"] * 0.55 + err_m["f1"] * 0.45), 4)
    strict_symbols_score = round((be_sym_m["f1"] * 0.55 + fe_sym_m["f1"] * 0.45), 4)
    llm_cfg_used: Dict[str, str] | None = None

    if use_llm_match:
        cfg = _resolve_llm_config(llm_model)
        llm_cfg_used = {"provider": cfg["provider"], "model": cfg["model"]}
        ep_m = _apply_semantic_matches(ep_m, _llm_semantic_match(ep_m["missing"], ep_m["extra"], "api.endpoints", cfg))
        err_m = _apply_semantic_matches(err_m, _llm_semantic_match(err_m["missing"], err_m["extra"], "api.error_codes", cfg))
        be_sym_m = _apply_semantic_matches(be_sym_m, _llm_semantic_match(be_sym_m["missing"], be_sym_m["extra"], "code_symbols.backend", cfg))
        fe_sym_m = _apply_semantic_matches(fe_sym_m, _llm_semantic_match(fe_sym_m["missing"], fe_sym_m["extra"], "code_symbols.frontend", cfg))

    api_score = round((ep_m["f1"] * 0.55 + err_m["f1"] * 0.45), 4)
    symbols_score = round((be_sym_m["f1"] * 0.55 + fe_sym_m["f1"] * 0.45), 4)

    # 6. Engineering Invariants (Atomicity, Lifecycle Init, Read+Display Symmetry)
    pred_inv = predicted.get("invariants", {})
    gt_inv = ground_truth.get("invariants", {})
    inv_keys = ["single_transaction_atomic", "new_entity_initialized", "has_read_display_symmetry"]
    inv_breakdown: Dict[str, Dict[str, Any]] = {}
    inv_hits = 0
    for k in inv_keys:
        p_val = bool(pred_inv.get(k, False))
        g_val = bool(gt_inv.get(k, True))
        ok = p_val == g_val
        if ok:
            inv_hits += 1
        inv_breakdown[k] = {"predicted": p_val, "ground_truth": g_val, "match": ok}
    invariants_score = round(inv_hits / len(inv_keys), 4)

    # Weighted total (0 - 100)
    dimension_scores = {
        "plan_status": status_score,
        "files_changed": files_score,
        "database": db_score,
        "api": api_score,
        "code_symbols": symbols_score,
        "invariants": invariants_score,
    }
    total_weight = sum(w.values()) or 100.0
    weighted_score = round(
        sum(dimension_scores[k] * w[k] for k in dimension_scores) * (100.0 / total_weight),
        2,
    )
    strict_dim_scores = dict(dimension_scores, api=strict_api_score, code_symbols=strict_symbols_score)
    strict_weighted_score = round(
        sum(strict_dim_scores[k] * w[k] for k in strict_dim_scores) * (100.0 / total_weight),
        2,
    )

    macro_f1_vals = [
        db_files_m["f1"],
        be_files_m["f1"],
        fe_files_m["f1"],
        tables_m["f1"],
        cols_m["f1"],
        ep_m["f1"],
        err_m["f1"],
        be_sym_m["f1"],
        fe_sym_m["f1"],
    ]
    macro_avg_f1 = round(sum(macro_f1_vals) / len(macro_f1_vals), 4)
    invariants_passed = sum(1 for v in inv_breakdown.values() if v["match"])

    out: Dict[str, Any] = {
        "evaluation_mode": "hybrid_llm_semantic" if use_llm_match else "strict_deterministic",
        "macro_avg_f1": macro_avg_f1,
        "invariants_passed": f"{invariants_passed}/{len(inv_breakdown)}",
        "overall_score_100": weighted_score,
        "overall_score_10": round(weighted_score / 10.0, 2),
        "strict_score_100": strict_weighted_score,
        "weights": w,
        "dimension_scores": {k: round(v * 100.0, 2) for k, v in dimension_scores.items()},
        "details": {
            "plan_status": {"predicted": pred_status, "ground_truth": gt_status, "match": status_score == 1.0},
            "files_changed": {
                "database": db_files_m,
                "backend": be_files_m,
                "frontend": fe_files_m,
            },
            "database": {
                "tables": tables_m,
                "columns": cols_m,
                "migration_flags_score": mig_flags_ok,
            },
            "api": {
                "endpoints": ep_m,
                "error_codes": err_m,
            },
            "code_symbols": {
                "backend": be_sym_m,
                "frontend": fe_sym_m,
            },
            "invariants": inv_breakdown,
        },
    }
    if llm_cfg_used:
        out["llm_matcher"] = llm_cfg_used
    return out


def _load_baseline_repo(
    rag_index_path: Optional[Path] = None,
    repo_root: Optional[Path] = None,
) -> Tuple[Set[str], Dict[str, str]]:
    """
    Load baseline repository file paths and contents for CodeHalu File Hallucination Rate
    and SWE-bench Patch Applicability (`git apply --check`).
    """
    norm_paths: Set[str] = set()
    contents: Dict[str, str] = {}

    if repo_root and repo_root.exists():
        for p in repo_root.rglob("*"):
            if p.is_file() and ".git" not in p.parts and "node_modules" not in p.parts:
                rel = p.relative_to(repo_root).as_posix()
                np = _norm_path(rel)
                norm_paths.add(np)
                try:
                    contents[rel] = p.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pass
        return norm_paths, contents

    if rag_index_path and rag_index_path.exists():
        data = json.loads(rag_index_path.read_text(encoding="utf-8"))
        chunks = data.get("chunks", []) if isinstance(data, dict) else data
        per_file: Dict[str, List[str]] = {}
        for ch in chunks:
            sp = ch.get("source_path")
            if not sp:
                continue
            norm_paths.add(_norm_path(sp))
            per_file.setdefault(sp, []).append(ch.get("content", ""))
        for sp, parts in per_file.items():
            contents[sp] = "\n".join(parts)

    return norm_paths, contents


def _compute_file_hallucination_rate(
    pred: Dict[str, Any],
    baseline_paths: Set[str],
) -> Dict[str, Any]:
    """
    CodeHalu (Tian et al., AAAI 2025) Resource/File Hallucination Rate (HR):
    Fraction of predicted existing-layer files (backend + frontend) that do NOT exist
    in the baseline repository. Lower is better (0.0 = zero hallucinated files).
    """
    fc = pred.get("files_changed", {})
    checked: List[str] = []
    seen: Set[str] = set()
    for p in (fc.get("backend") or []) + (fc.get("frontend") or []):
        np = _norm_path(p)
        if np and np not in seen:
            seen.add(np)
            checked.append(p)

    grounded = [p for p in checked if _norm_path(p) in baseline_paths]
    hallucinated = [p for p in checked if _norm_path(p) not in baseline_paths]
    hr = round(len(hallucinated) / len(checked), 4) if checked else 0.0
    return {
        "checked_files_total": len(checked),
        "grounded_files": sorted(grounded),
        "hallucinated_files": sorted(hallucinated),
        "file_hallucination_rate": hr,
    }


def _extract_unified_diffs(plan_md: str) -> List[Tuple[str, str]]:
    """Extract (target_path, unified_diff_text) pairs from fenced ```diff blocks in plan Markdown."""
    blocks = re.findall(r"```diff\s*\n(.*?)```", plan_md, flags=re.DOTALL)
    per_file: List[Tuple[str, str]] = []
    for blk in blocks:
        # Split multi-file diff blocks on '--- ' headers
        parts = re.split(r"(?=^--- )", blk, flags=re.MULTILINE)
        for part in parts:
            part = part.strip("\n")
            if not part or "@@" not in part:
                continue
            m_old = re.search(r"^---\s+(\S+)", part, flags=re.MULTILINE)
            m_new = re.search(r"^\+\+\+\s+(\S+)", part, flags=re.MULTILINE)
            if not m_old or not m_new:
                continue
            old_p = m_old.group(1)
            new_p = m_new.group(1)
            if old_p == "/dev/null":
                continue  # New file creation (e.g. migration), not an existing-file patch
            target = re.sub(r"^[ab]/", "", new_p)
            per_file.append((target, part + "\n"))
    return per_file


def _compute_patch_applicability(
    plan_md: str,
    baseline_contents: Dict[str, str],
) -> Dict[str, Any]:
    """
    SWE-bench (Jimenez et al., ICLR 2024) Patch Applicability Rate:
    Tests each existing-file unified diff in the plan with `git apply --check`
    against a temporary clean copy of the baseline repository files.
    """
    diffs = _extract_unified_diffs(plan_md)
    if not diffs:
        return {
            "total_existing_file_diffs": 0,
            "applicable_diffs": [],
            "failed_diffs": [],
            "patch_applicability_rate": 0.0,
        }

    applicable: List[str] = []
    failed: List[Dict[str, str]] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        subprocess.run(["git", "init", "-q"], cwd=tmp_root, check=True)
        for rel, content in baseline_contents.items():
            dest = tmp_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")

        for target, diff_text in diffs:
            patch_file = tmp_root / "_candidate.patch"
            patch_file.write_text(diff_text, encoding="utf-8")
            proc = subprocess.run(
                ["git", "apply", "--check", "--unidiff-zero", str(patch_file)],
                cwd=tmp_root,
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                applicable.append(target)
            else:
                reason = (proc.stderr or proc.stdout).strip().splitlines()[0] if (proc.stderr or proc.stdout).strip() else "apply failed"
                failed.append({"file": target, "reason": reason})

    rate = round(len(applicable) / len(diffs), 4)
    return {
        "total_existing_file_diffs": len(diffs),
        "applicable_diffs": applicable,
        "failed_diffs": failed,
        "patch_applicability_rate": rate,
    }


def format_report_markdown(result: Dict[str, Any]) -> str:
    mode_label = result.get("evaluation_mode", "strict_deterministic")
    lines = [
        f"# Plan Evaluation Report (`{mode_label}`)",
        f"- **Unweighted Macro-Average F1 (9 Categories):** `{result.get('macro_avg_f1', 0.0):.4f}`",
        f"- **Engineering Invariants Passed:** `{result.get('invariants_passed', 'N/A')}`",
    ]
    if "file_hallucination" in result:
        fh = result["file_hallucination"]
        lines.append(
            f"- **File Hallucination Rate (CodeHalu, lower better):** `{fh['file_hallucination_rate']:.4f}` "
            f"(`{len(fh['hallucinated_files'])}/{fh['checked_files_total']}` hallucinated)"
        )
    if "patch_applicability" in result:
        pa = result["patch_applicability"]
        lines.append(
            f"- **Patch Applicability Rate (SWE-bench `git apply --check`):** `{pa['patch_applicability_rate']:.4f}` "
            f"(`{len(pa['applicable_diffs'])}/{pa['total_existing_file_diffs']}` diffs applicable)"
        )
    lines.append(f"- **Legacy Weighted Score (reference only):** `{result['overall_score_100']} / 100`")
    if mode_label == "hybrid_llm_semantic":
        lines.append(f"- **Strict Deterministic Baseline:** `{result['strict_score_100']} / 100`")
    lines.extend([
        "",
        "## Score Breakdown",
        "| Dimension | Weight | Score (%) | Contribution |",
        "| :--- | ---: | ---: | ---: |",
    ])
    for dim, score_pct in result["dimension_scores"].items():
        wt = result["weights"][dim]
        contrib = round((score_pct / 100.0) * wt, 2)
        lines.append(f"| `{dim}` | {wt:.0f}% | {score_pct:.1f}% | {contrib:.2f} |")

    details = result["details"]
    lines.append("")
    lines.append("## Diagnostics (Missing vs Extra)")

    def _add_diag(title: str, m: Dict[str, Any]) -> None:
        lines.append(f"### {title} (P={m['precision']:.2f}, R={m['recall']:.2f}, F1={m['f1']:.2f})")
        lines.append(f"- **Matched:** {', '.join(f'`{x}`' for x in m['matched']) or '—'}")
        lines.append(f"- **Missing (FN):** {', '.join(f'`{x}`' for x in m['missing']) or '—'}")
        lines.append(f"- **Extra / Hallucinated (FP):** {', '.join(f'`{x}`' for x in m['extra']) or '—'}")
        for sm in m.get("semantic_matches") or []:
            lines.append(f"  - *Semantic Match:* `{sm['gt']}` ↔ `{sm['pred']}` ({sm['reason']})")

    _add_diag("Files — Database", details["files_changed"]["database"])
    _add_diag("Files — Backend", details["files_changed"]["backend"])
    _add_diag("Files — Frontend", details["files_changed"]["frontend"])
    _add_diag("DB Tables", details["database"]["tables"])
    _add_diag("DB Columns", details["database"]["columns"])
    _add_diag("API Endpoints", details["api"]["endpoints"])
    _add_diag("API Error Codes", details["api"]["error_codes"])
    _add_diag("Backend Symbols", details["code_symbols"]["backend"])
    _add_diag("Frontend Symbols", details["code_symbols"]["frontend"])

    lines.append("")
    lines.append("### Engineering Invariants")
    for k, v in details["invariants"].items():
        icon = "PASS" if v["match"] else "FAIL"
        lines.append(f"- `{k}`: **{icon}** (predicted=`{v['predicted']}`, ground_truth=`{v['ground_truth']}`)")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Deterministically evaluate a Planner output against a Frontier Ground Truth manifest.")
    parser.add_argument("--ground-truth", required=True, type=Path, help="Path to ground_truth.json from Frontier Agent.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--plan", type=Path, help="Path to raw 10-section planner Markdown file (.md).")
    group.add_argument("--predicted", type=Path, help="Path to pre-converted predicted manifest (.json).")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown", help="Output format.")
    parser.add_argument("--save-predicted", type=Path, default=None, help="Optional path to save converted predicted manifest JSON.")
    parser.add_argument("--llm-match", action="store_true", help="Enable Hybrid LLM Semantic Equivalence Matcher for naming-free API/symbol items.")
    parser.add_argument("--llm-model", default=None, help="Optional model override for --llm-match (defaults to LLM_MODEL in backend/.env).")
    parser.add_argument(
        "--rag-index",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "backend" / "data" / "rag_index.json",
        help="Path to baseline rag_index.json for File Hallucination Rate & Patch Applicability.",
    )
    parser.add_argument("--repo-root", type=Path, default=None, help="Optional clean baseline repository root for exact `git apply --check`.")
    args = parser.parse_args()

    gt = json.loads(args.ground_truth.read_text(encoding="utf-8"))
    plan_md_text: Optional[str] = None
    if args.plan:
        plan_md_text = args.plan.read_text(encoding="utf-8")
        pred = plan_markdown_to_template(plan_md_text, task_id=args.plan.stem)
        if args.save_predicted:
            args.save_predicted.write_text(json.dumps(pred, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    else:
        pred = json.loads(args.predicted.read_text(encoding="utf-8"))

    result = evaluate_manifests(pred, gt, use_llm_match=args.llm_match, llm_model=args.llm_model)
    baseline_paths, baseline_contents = _load_baseline_repo(args.rag_index, args.repo_root)
    if baseline_paths:
        result["file_hallucination"] = _compute_file_hallucination_rate(pred, baseline_paths)
    if plan_md_text and baseline_contents:
        result["patch_applicability"] = _compute_patch_applicability(plan_md_text, baseline_contents)

    if args.format == "json":
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(format_report_markdown(result))


if __name__ == "__main__":
    main()
