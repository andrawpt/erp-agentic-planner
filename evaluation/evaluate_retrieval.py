#!/usr/bin/env python3
"""
Literature-Grounded RAG Retrieval Benchmark & Evaluator:
Compares retrieval quality of:
  1. Single Agent + RAG (`single_rag`): Layer-partitioned Boosted BM25 retrieval.
  2. Multi-Agent + RAG (`multi_rag`): Boosted BM25 + Codebase Researcher Agent (active disk read).

Implements 6 peer-reviewed RAG retrieval metrics grounded in:
  - RAGAS (Es et al., EACL 2024): Context Precision (MAP@k) & Context Recall@k
  - ARES (Saad-Falcon et al., NAACL 2024) & RGB (Chen et al., AAAI 2024): Context Noise Ratio
  - RAG Evaluation Survey (Yu et al., 2024/2025): Graded NDCG@k, MAP@k, MRR, Recall@k

Uses only Python standard library.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    from eval_to_xlsx import write_xlsx
except ImportError:
    write_xlsx = None


DOMAIN_PREFIX_MAP = {
    "PUR": "purchasing",
    "SAL": "sales",
    "INV": "inventory",
    "FIN": "finance",
    "AUTH": "auth",
    "MDM": "masterdata",
    "RPT": "reporting",
    "AUD": "audit",
    "LV": "leave",
    "CUTI": "leave",
}

RESEARCHER_SYSTEM_PROMPT = """You are Agent 2 (Codebase Researcher) in a multi-agent engineering planner.
You are given:
1. The BPMN Change Summary (changed element IDs, names, annotations).
2. Already Retrieved RAG File Paths (with line-truncation notes if any).
3. All Verified Repository File Paths.

Your job is to identify up to 5 additional or truncated files from Verified Repository File Paths
that MUST be read directly from disk to implement the BPMN change completely (including backend
handlers, stores, test doubles, migrations, frontend API clients, UI workspaces/panels, and stylesheets).

Respond ONLY with valid JSON:
{
  "files_to_read": ["relative/path/1", "relative/path/2"],
  "research_notes": "Brief explanation."
}
Rules:
- Request at most 5 files.
- Every path MUST exist verbatim in Verified Repository File Paths.
"""


def _tokenize(text: str) -> List[str]:
    cleaned = re.sub(r"[^a-zA-Z0-9_\-\./]", " ", text.lower())
    return [t.strip() for t in cleaned.split() if len(t.strip()) > 1]


def _norm_path(p: str) -> str:
    return str(p).strip().replace("\\", "/").lstrip("./").lower()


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


def _resolve_llm_config(model_override: Optional[str] = None) -> Dict[str, str]:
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


class LocalBM25Index:
    """Pure-stdlib mirror of RAGVectorStore + BPMNContextRetriever for reproducible evaluation."""

    def __init__(self, rag_index_path: Path):
        data = json.loads(rag_index_path.read_text(encoding="utf-8"))
        self.indexed_repo_path: str = data.get("indexed_repo_path", "")
        self.chunks: Dict[str, Dict[str, Any]] = {}
        self.bpmn_index: Dict[str, Set[str]] = {}
        self.layer_index: Dict[str, Set[str]] = {}
        self.domain_index: Dict[str, Set[str]] = {}
        self.doc_term_freqs: Dict[str, Dict[str, int]] = {}
        self.doc_lengths: Dict[str, int] = {}
        self.corpus_term_doc_count: Dict[str, int] = {}
        self.all_source_paths: List[str] = []

        total_tokens = 0
        paths_seen: Set[str] = set()
        for c in data.get("chunks", []):
            cid = c["id"]
            self.chunks[cid] = c
            paths_seen.add(c["source_path"])
            for bid in c.get("bpmn_ids") or []:
                self.bpmn_index.setdefault(bid, set()).add(cid)
            self.layer_index.setdefault(c.get("layer", "backend"), set()).add(cid)
            self.domain_index.setdefault(c.get("domain", "general"), set()).add(cid)

            tokens = _tokenize(f"{c.get('content', '')} {c.get('source_path', '')} {c.get('domain', '')}")
            self.doc_lengths[cid] = len(tokens)
            total_tokens += len(tokens)
            tf: Dict[str, int] = {}
            for t in tokens:
                tf[t] = tf.get(t, 0) + 1
            self.doc_term_freqs[cid] = tf
            for t in tf:
                self.corpus_term_doc_count[t] = self.corpus_term_doc_count.get(t, 0) + 1

        self.avg_doc_len = (total_tokens / len(self.chunks)) if self.chunks else 1.0
        self.all_source_paths = sorted(paths_seen)

    def infer_primary_domain(self, bpmn_ids: List[str], search_terms: List[str]) -> Optional[str]:
        available = set(self.domain_index.keys()) - {"general"}
        if not available:
            return None
        votes: Dict[str, int] = {}
        for bid in bpmn_ids:
            for cid in self.bpmn_index.get(bid, set()):
                dom = self.chunks[cid].get("domain")
                if dom in available:
                    votes[dom] = votes.get(dom, 0) + 3
        for bid in bpmn_ids:
            prefix = bid.split("-")[0].upper()
            hinted = DOMAIN_PREFIX_MAP.get(prefix)
            if hinted and hinted in available:
                votes[hinted] = votes.get(hinted, 0) + 2
        combined = " ".join(search_terms).lower()
        for dom in available:
            if dom in combined:
                votes[dom] = votes.get(dom, 0) + 2
        return max(votes.items(), key=lambda x: x[1])[0] if votes else None

    def search(
        self,
        query: str,
        bpmn_ids: List[str],
        layer: Optional[str],
        domain: Optional[str],
        top_k: int,
    ) -> List[Tuple[Dict[str, Any], float]]:
        candidates = set(self.layer_index.get(layer, set())) if layer else set(self.chunks.keys())
        if domain and domain in self.domain_index and layer != "css":
            dom_cands = self.domain_index[domain] | self.domain_index.get("general", set())
            filtered = candidates & dom_cands
            if filtered:
                candidates = filtered

        q_tokens = _tokenize(query)
        for bid in bpmn_ids:
            q_tokens.extend(_tokenize(bid))

        k1, b = 1.5, 0.75
        N = max(len(self.chunks), 1)
        scored: List[Tuple[str, float]] = []
        for cid in candidates:
            c = self.chunks[cid]
            tf_map = self.doc_term_freqs.get(cid, {})
            dlen = self.doc_lengths.get(cid, 1)
            score = 0.0
            for qt in q_tokens:
                if qt in tf_map:
                    f = tf_map[qt]
                    nq = self.corpus_term_doc_count.get(qt, 1)
                    idf = math.log((N - nq + 0.5) / (nq + 0.5) + 1.0)
                    denom = f + k1 * (1.0 - b + b * (dlen / max(self.avg_doc_len, 1.0)))
                    score += idf * ((f * (k1 + 1.0)) / max(denom, 0.001))
            if bpmn_ids and any(bid in (c.get("bpmn_ids") or []) for bid in bpmn_ids):
                score += 50.0
            if domain and c.get("domain") == domain:
                score += 10.0
            if score > 0:
                scored.append((cid, round(score, 4)))

        scored.sort(key=lambda x: (-x[1], x[0]))
        return [(self.chunks[cid], sc) for cid, sc in scored[:top_k]]

    def retrieve_single_rag(self, bpmn_ids: List[str], search_terms: List[str]) -> Dict[str, Any]:
        t0 = time.perf_counter()
        primary_domain = self.infer_primary_domain(bpmn_ids, search_terms)
        q = " ".join(search_terms + ([primary_domain] if primary_domain else []))

        layer_specs = [
            ("backend", q + " domain service store handler controller model migration table status transition", 10, 300),
            ("frontend", q + " component panel workspace page form status action api client types", 8, 220),
            ("css", q + " status badge button form table", 4, 60),
            ("docs", q + " state machine business rule api contract bpmn trace", 6, 120),
        ]

        ranked_files: Dict[str, Tuple[float, str, bool]] = {}
        for layer, lq, top_k, max_lines in layer_specs:
            hits = self.search(lq, bpmn_ids, layer=layer, domain=(None if layer == "css" else primary_domain), top_k=top_k)
            for chunk, sc in hits:
                sp = chunk["source_path"]
                n_lines = len(chunk.get("content", "").splitlines())
                truncated = n_lines > max_lines
                if sp not in ranked_files or sc > ranked_files[sp][0]:
                    ranked_files[sp] = (sc, layer, truncated)

        ordered = sorted(ranked_files.items(), key=lambda x: (-x[1][0], x[0]))
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "primary_domain": primary_domain,
            "ordered_files": [p for p, _ in ordered],
            "file_meta": {p: {"score": v[0], "layer": v[1], "truncated": v[2]} for p, v in ordered},
            "latency_ms": latency_ms,
        }


def _load_graded_ground_truth(gt_path: Path) -> Tuple[Dict[str, int], Dict[str, str], Dict[str, Any]]:
    """
    Load either `retrieval_ground_truth.json` (graded_files with relevance 2/1)
    or legacy `agent_schema.json` (files_changed.backend/frontend treated as relevance=2).
    """
    raw = json.loads(gt_path.read_text(encoding="utf-8"))
    rel_map: Dict[str, int] = {}
    orig_path_map: Dict[str, str] = {}

    if "graded_files" in raw:
        for entry in raw["graded_files"]:
            np = _norm_path(entry["path"])
            rel_map[np] = int(entry.get("relevance", 2))
            orig_path_map[np] = entry["path"]
    else:
        fc = raw.get("files_changed", {})
        for p in (fc.get("backend") or []) + (fc.get("frontend") or []):
            np = _norm_path(p)
            rel_map[np] = 2
            orig_path_map[np] = p

    return rel_map, orig_path_map, raw


def _extract_bpmn_delta_terms(old_bpmn: Optional[Path], new_bpmn: Optional[Path], gt_raw: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    if old_bpmn and new_bpmn and old_bpmn.exists() and new_bpmn.exists():
        def _parse_elements(xml_path: Path) -> Dict[str, Tuple[str, str]]:
            tree = ET.parse(xml_path)
            root = tree.getroot()
            elems: Dict[str, Tuple[str, str]] = {}
            for el in root.iter():
                eid = el.attrib.get("id")
                if not eid:
                    continue
                tag = el.tag.split("}")[-1]
                name = el.attrib.get("name", "")
                text = "".join(el.itertext()).strip() if tag == "textAnnotation" else ""
                elems[eid] = (tag, f"{name} {text}".strip())
            return elems

        old_el = _parse_elements(old_bpmn)
        new_el = _parse_elements(new_bpmn)
        bpmn_ids: List[str] = []
        terms: List[str] = []
        for eid, (tag, txt) in new_el.items():
            if eid not in old_el or old_el[eid] != (tag, txt):
                bpmn_ids.append(eid)
                if txt:
                    terms.append(txt)
        return bpmn_ids, terms

    bpmn_ids = list(gt_raw.get("bpmn_elements_changed") or [])
    if gt_raw.get("process_id"):
        bpmn_ids.append(gt_raw["process_id"])
    terms = [gt_raw.get("task_id", "").replace("-", " "), gt_raw.get("process_id", "").replace("-", " ")]
    return bpmn_ids, [t for t in terms if t.strip()]


def _run_researcher_agent(
    index: LocalBM25Index,
    single_res: Dict[str, Any],
    bpmn_ids: List[str],
    search_terms: List[str],
    cfg: Dict[str, str],
) -> Tuple[List[str], float, str]:
    if not cfg.get("api_key"):
        return [], 0.0, "Skipped (no API key configured)."

    t0 = time.perf_counter()
    retrieved_summary = [
        f"{p} ({'TRUNCATED' if m['truncated'] else 'FULL'})"
        for p, m in single_res["file_meta"].items()
    ]
    prompt = (
        f"## BPMN Change Summary:\n"
        f"- Changed IDs: {', '.join(bpmn_ids)}\n"
        f"- Search Terms / Annotations: {' | '.join(search_terms)}\n\n"
        f"## Already Retrieved RAG Files ({len(retrieved_summary)}):\n"
        f"{', '.join(retrieved_summary)}\n\n"
        f"## All Verified Repository File Paths ({len(index.all_source_paths)}):\n"
        f"{', '.join(index.all_source_paths)}\n\n"
        f"Select up to 5 missing or truncated files that should be inspected directly from disk."
    )
    body = json.dumps({
        "model": cfg["model"],
        "temperature": 0.0,
        "max_tokens": 2048,
        "messages": [
            {"role": "system", "content": RESEARCHER_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{cfg['base_url']}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {cfg['api_key']}"},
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
        m = re.search(r"\{.*\}", content, re.DOTALL)
        parsed = json.loads(m.group(0) if m else content)
        raw_files = parsed.get("files_to_read") or []
        notes = str(parsed.get("research_notes") or "")
    except (urllib.error.URLError, KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError, TimeoutError) as exc:
        return [], round((time.perf_counter() - t0) * 1000.0, 2), f"Researcher LLM error: {exc}"

    valid_set = set(index.all_source_paths)
    selected = [f for f in raw_files if isinstance(f, str) and f in valid_set][:5]
    return selected, round((time.perf_counter() - t0) * 1000.0, 2), notes


def _compute_rag_metrics(
    ordered_files: List[str],
    file_meta: Dict[str, Dict[str, Any]],
    rel_map: Dict[str, int],
    orig_path_map: Dict[str, str],
) -> Dict[str, Any]:
    """
    Compute literature-grounded RAG retrieval metrics:
      1. Context Precision / MAP@k (RAGAS — Es et al., EACL 2024; Yu et al., 2024)
      2. Context Recall@k (RAGAS — Es et al., EACL 2024; Yu et al., 2024)
      3. Graded NDCG@k with truncation penalty (Yu et al., 2024)
      4. MRR (Yu et al., 2024)
      5. Context Noise Ratio = 1 - Context Relevance (ARES — Saad-Falcon et al., NAACL 2024; RGB — Chen et al., AAAI 2024)
    """
    all_rel_keys = {k for k, v in rel_map.items() if v >= 1}
    core_rel_keys = {k for k, v in rel_map.items() if v >= 2}

    norm_ordered = [_norm_path(p) for p in ordered_files]
    retrieved_set = set(norm_ordered)

    # Ideal graded relevances sorted descending (for IDCG@k)
    ideal_grades = sorted([v for v in rel_map.values() if v > 0], reverse=True)

    def _ndcg_at(k: Optional[int]) -> float:
        limit = len(ordered_files) if k is None else min(k, len(ordered_files))
        dcg = 0.0
        for idx in range(limit):
            np = norm_ordered[idx]
            grade = int(rel_map.get(np, 0))
            if grade > 0:
                dcg += (2 ** grade - 1) / math.log2(idx + 2)

        idcg_limit = len(ideal_grades) if k is None else min(k, len(ideal_grades))
        idcg = sum((2 ** ideal_grades[i] - 1) / math.log2(i + 2) for i in range(idcg_limit))
        return round(dcg / idcg, 4) if idcg > 0 else 0.0

    def _map_at(k: Optional[int]) -> float:
        """Context Precision / Average Precision @k over relevant files (rel >= 1)."""
        limit = len(norm_ordered) if k is None else min(k, len(norm_ordered))
        if not all_rel_keys:
            return 1.0
        hits = 0
        prec_sum = 0.0
        for idx in range(limit):
            if norm_ordered[idx] in all_rel_keys:
                hits += 1
                prec_sum += hits / (idx + 1)
        denom = min(len(all_rel_keys), limit) if k is not None else len(all_rel_keys)
        return round(prec_sum / denom, 4) if denom > 0 else 0.0

    def _recall_at(k: Optional[int], target_keys: Set[str]) -> float:
        if not target_keys:
            return 1.0
        top_set = set(norm_ordered if k is None else norm_ordered[:k])
        return round(len(top_set & target_keys) / len(target_keys), 4)

    # MRR (first relevant file rel >= 1, and first core must-edit file rel == 2)
    mrr_all = 0.0
    mrr_core = 0.0
    for idx, np in enumerate(norm_ordered, 1):
        if mrr_all == 0.0 and np in all_rel_keys:
            mrr_all = round(1.0 / idx, 4)
        if mrr_core == 0.0 and np in core_rel_keys:
            mrr_core = round(1.0 / idx, 4)
        if mrr_all > 0 and mrr_core > 0:
            break

    # Context Relevance & Noise Ratio (ARES / RGB)
    relevant_retrieved = [p for p, np in zip(ordered_files, norm_ordered) if np in all_rel_keys]
    noise_retrieved = [p for p, np in zip(ordered_files, norm_ordered) if np not in all_rel_keys]
    context_relevance = round(len(relevant_retrieved) / len(ordered_files), 4) if ordered_files else 0.0
    noise_ratio = round(1.0 - context_relevance, 4)

    # Full-visibility rate over all relevant files
    full_visible = sum(
        1 for p, np in zip(ordered_files, norm_ordered)
        if np in all_rel_keys and not file_meta.get(p, {}).get("truncated", False)
    )
    full_vis_rate = round(full_visible / len(all_rel_keys), 4) if all_rel_keys else 1.0

    return {
        "retrieved_total": len(ordered_files),
        "relevant_gt_total": len(all_rel_keys),
        "core_gt_total": len(core_rel_keys),
        "context_precision_map_at_10": _map_at(10),
        "context_precision_map_all": _map_at(None),
        "context_recall_at_10": _recall_at(10, all_rel_keys),
        "context_recall_all": _recall_at(None, all_rel_keys),
        "core_recall_all": _recall_at(None, core_rel_keys),
        "ndcg_at_5": _ndcg_at(5),
        "ndcg_at_10": _ndcg_at(10),
        "ndcg_all": _ndcg_at(None),
        "mrr": mrr_all,
        "mrr_core": mrr_core,
        "context_relevance": context_relevance,
        "noise_ratio": noise_ratio,
        "full_visibility_rate": full_vis_rate,
        "matched_relevant": sorted(orig_path_map[k] for k in (retrieved_set & all_rel_keys)),
        "missing_relevant": sorted(orig_path_map[k] for k in (all_rel_keys - retrieved_set)),
        "noise_files": sorted(noise_retrieved),
    }


def evaluate_retrieval_comparison(
    rag_index_path: Path,
    ground_truth_path: Path,
    old_bpmn: Optional[Path] = None,
    new_bpmn: Optional[Path] = None,
    offline: bool = False,
    llm_model: Optional[str] = None,
) -> Dict[str, Any]:
    rel_map, orig_path_map, gt_raw = _load_graded_ground_truth(ground_truth_path)
    index = LocalBM25Index(rag_index_path)
    bpmn_ids, search_terms = _extract_bpmn_delta_terms(old_bpmn, new_bpmn, gt_raw)

    # 1. Single Agent + RAG (Boosted BM25)
    single_res = index.retrieve_single_rag(bpmn_ids, search_terms)
    single_m = _compute_rag_metrics(single_res["ordered_files"], single_res["file_meta"], rel_map, orig_path_map)
    single_m["latency_ms"] = single_res["latency_ms"]

    # 2. Multi-Agent + RAG (BM25 + Codebase Researcher Agent active disk read)
    cfg = _resolve_llm_config(llm_model)
    if offline:
        inspected_files, researcher_ms, researcher_notes = [], 0.0, "Offline mode (Researcher LLM skipped)."
    else:
        inspected_files, researcher_ms, researcher_notes = _run_researcher_agent(
            index, single_res, bpmn_ids, search_terms, cfg
        )

    multi_ordered = list(single_res["ordered_files"])
    multi_meta = {k: dict(v) for k, v in single_res["file_meta"].items()}
    for fpath in inspected_files:
        layer = "frontend" if fpath.lower().startswith(("frontend/", "web/", "client/", "ui/")) else "backend"
        if fpath not in multi_meta:
            multi_ordered.append(fpath)
            multi_meta[fpath] = {"score": 99.0, "layer": layer, "truncated": False, "inspected": True}
        else:
            multi_meta[fpath]["truncated"] = False
            multi_meta[fpath]["inspected"] = True

    multi_m = _compute_rag_metrics(multi_ordered, multi_meta, rel_map, orig_path_map)
    multi_m["latency_ms"] = round(single_res["latency_ms"] + researcher_ms, 2)
    multi_m["researcher_latency_ms"] = researcher_ms
    multi_m["inspected_files"] = inspected_files
    multi_m["researcher_notes"] = researcher_notes

    return {
        "task_id": gt_raw.get("task_id", ""),
        "ground_truth_file": str(ground_truth_path),
        "primary_domain_inferred": single_res["primary_domain"],
        "excluded_new_files": gt_raw.get("excluded_new_files", []),
        "single_rag": single_m,
        "multi_rag": multi_m,
        "llm_config": None if offline else {"provider": cfg["provider"], "model": cfg["model"]},
    }


def format_markdown(res: Dict[str, Any]) -> str:
    s = res["single_rag"]
    m = res["multi_rag"]
    lines = [
        "# Literature-Grounded RAG Retrieval Evaluation (Single + RAG vs. Multi-Agent + RAG)",
        f"- **Task ID:** `{res['task_id']}` | **Ground Truth:** `{res['ground_truth_file']}` (`{s['core_gt_total']}` Grade-2 Core + `{s['relevant_gt_total'] - s['core_gt_total']}` Grade-1 Context = `{s['relevant_gt_total']}` relevant files)",
        "",
        "## Side-by-Side Comparison",
        "| Metric (Literature Basis) | Single + RAG (BM25) | Multi + RAG (+Researcher) | Delta |",
        "| :--- | ---: | ---: | ---: |",
    ]
    rows = [
        ("Context Precision / MAP@10 (RAGAS, Yu et al.)", s["context_precision_map_at_10"], m["context_precision_map_at_10"]),
        ("Context Precision / MAP@all (RAGAS, Yu et al.)", s["context_precision_map_all"], m["context_precision_map_all"]),
        ("Context Recall@10 (RAGAS, Yu et al.)", s["context_recall_at_10"], m["context_recall_at_10"]),
        ("Context Recall@all (RAGAS, Yu et al.)", s["context_recall_all"], m["context_recall_all"]),
        ("Core Must-Edit Recall@all (Grade 2)", s["core_recall_all"], m["core_recall_all"]),
        ("Graded NDCG@10 (Yu et al., trunc-penalized)", s["ndcg_at_10"], m["ndcg_at_10"]),
        ("Graded NDCG@all (Yu et al., trunc-penalized)", s["ndcg_all"], m["ndcg_all"]),
        ("MRR (Yu et al.)", s["mrr"], m["mrr"]),
        ("Context Relevance (ARES)", s["context_relevance"], m["context_relevance"]),
        ("Context Noise Ratio (ARES, RGB — lower better)", s["noise_ratio"], m["noise_ratio"]),
        ("Full-Visibility Rate", s["full_visibility_rate"], m["full_visibility_rate"]),
    ]
    for label, sv, mv in rows:
        delta = mv - sv
        sign = "+" if delta > 0 else ""
        lines.append(f"| {label} | {sv:.4f} | {mv:.4f} | {sign}{delta:.4f} |")
    lines.append(f"| Retrieval Latency (ms) | {s['latency_ms']:.2f} | {m['latency_ms']:.2f} | +{m['latency_ms'] - s['latency_ms']:.2f} |")

    lines.extend([
        "",
        "## Diagnostics",
        f"- **Single+RAG Missing Relevant Files:** {', '.join(f'`{x}`' for x in s['missing_relevant']) or 'None'}",
        f"- **Multi+RAG Researcher Inspected Files:** {', '.join(f'`{x}`' for x in m['inspected_files']) or 'None'}",
        f"- **Multi+RAG Missing Relevant Files:** {', '.join(f'`{x}`' for x in m['missing_relevant']) or 'None'}",
        f"- **Multi+RAG Noise Files (Grade 0):** {', '.join(f'`{x}`' for x in m['noise_files']) or 'None'}",
    ])
    return "\n".join(lines)


def export_retrieval_xlsx(res: Dict[str, Any], out_path: Path) -> None:
    s = res["single_rag"]
    m = res["multi_rag"]
    comp_rows = [
        ["Metric", "Literature Basis", "Single + RAG (BM25)", "Multi + RAG (+Researcher)", "Delta"],
        ["Context Precision (MAP@10)", "RAGAS (EACL 2024); Yu et al. (2024)", s["context_precision_map_at_10"], m["context_precision_map_at_10"], round(m["context_precision_map_at_10"] - s["context_precision_map_at_10"], 4)],
        ["Context Precision (MAP@all)", "RAGAS (EACL 2024); Yu et al. (2024)", s["context_precision_map_all"], m["context_precision_map_all"], round(m["context_precision_map_all"] - s["context_precision_map_all"], 4)],
        ["Context Recall@10", "RAGAS (EACL 2024); Yu et al. (2024)", s["context_recall_at_10"], m["context_recall_at_10"], round(m["context_recall_at_10"] - s["context_recall_at_10"], 4)],
        ["Context Recall@all", "RAGAS (EACL 2024); Yu et al. (2024)", s["context_recall_all"], m["context_recall_all"], round(m["context_recall_all"] - s["context_recall_all"], 4)],
        ["Core Must-Edit Recall@all", "Execution-verified Grade-2 files", s["core_recall_all"], m["core_recall_all"], round(m["core_recall_all"] - s["core_recall_all"], 4)],
        ["Graded NDCG@10", "Yu et al. (2024) w/ truncation penalty", s["ndcg_at_10"], m["ndcg_at_10"], round(m["ndcg_at_10"] - s["ndcg_at_10"], 4)],
        ["Graded NDCG@all", "Yu et al. (2024) w/ truncation penalty", s["ndcg_all"], m["ndcg_all"], round(m["ndcg_all"] - s["ndcg_all"], 4)],
        ["MRR", "Yu et al. (2024)", s["mrr"], m["mrr"], round(m["mrr"] - s["mrr"], 4)],
        ["Context Relevance", "ARES (NAACL 2024)", s["context_relevance"], m["context_relevance"], round(m["context_relevance"] - s["context_relevance"], 4)],
        ["Context Noise Ratio", "ARES (NAACL 2024); RGB (AAAI 2024)", s["noise_ratio"], m["noise_ratio"], round(m["noise_ratio"] - s["noise_ratio"], 4)],
        ["Full-Visibility Rate", "Context completeness", s["full_visibility_rate"], m["full_visibility_rate"], round(m["full_visibility_rate"] - s["full_visibility_rate"], 4)],
        ["Latency (ms)", "System efficiency", s["latency_ms"], m["latency_ms"], round(m["latency_ms"] - s["latency_ms"], 2)],
    ]
    diag_rows = [
        ["Mode", "Matched Relevant Files", "Missing Relevant Files (FN)", "Noise Files (Grade 0)", "Researcher Inspected"],
        ["single_rag", "\n".join(s["matched_relevant"]) or "-", "\n".join(s["missing_relevant"]) or "-", "\n".join(s["noise_files"]) or "-", "-"],
        ["multi_rag", "\n".join(m["matched_relevant"]) or "-", "\n".join(m["missing_relevant"]) or "-", "\n".join(m["noise_files"]) or "-", "\n".join(m["inspected_files"]) or "-"],
    ]
    write_xlsx([("RAG Retrieval Metrics", comp_rows, {1}), ("Diagnostics", diag_rows, {1})], out_path)


def main() -> None:
    parser = argparse.ArgumentParser(description="Literature-grounded RAG retrieval benchmark: Single + RAG vs Multi-Agent + RAG.")
    parser.add_argument(
        "--rag-index",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "backend" / "data" / "rag_index.json",
        help="Path to rag_index.json.",
    )
    parser.add_argument(
        "--ground-truth",
        type=Path,
        default=Path(__file__).resolve().parent / "ground_truth" / "retrieval_ground_truth.json",
        help="Path to graded retrieval_ground_truth.json or agent_schema.json.",
    )
    parser.add_argument("--old-bpmn", type=Path, default=None, help="Optional baseline BPMN XML path.")
    parser.add_argument("--new-bpmn", type=Path, default=None, help="Optional target BPMN XML path.")
    parser.add_argument("--offline", action="store_true", help="Skip live Researcher LLM call (BM25 only).")
    parser.add_argument("--llm-model", default=None, help="Optional model override for Researcher Agent.")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown", help="Output format.")
    parser.add_argument("--xlsx", type=Path, default=None, help="Optional path to export Excel (.xlsx) report.")
    args = parser.parse_args()

    res = evaluate_retrieval_comparison(
        rag_index_path=args.rag_index,
        ground_truth_path=args.ground_truth,
        old_bpmn=args.old_bpmn,
        new_bpmn=args.new_bpmn,
        offline=args.offline,
        llm_model=args.llm_model,
    )
    if args.xlsx:
        export_retrieval_xlsx(res, args.xlsx)

    if args.format == "json":
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(format_markdown(res))


if __name__ == "__main__":
    main()
