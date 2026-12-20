#!/usr/bin/env python3
"""
Deterministic converter: 10-Section Planner Markdown -> Canonical Change Manifest JSON.

Uses pure regex / structural parsing (zero LLM calls) based on the standardized
10-section template defined in `backend/app/services/planner/prompts.py`.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple


SQL_RESERVED = {
    "primary", "foreign", "unique", "check", "constraint", "index", "key",
    "references", "on", "delete", "cascade", "default", "not", "null",
    "create", "table", "alter", "add", "column", "if", "exists", "replace",
    "function", "returns", "trigger", "language", "begin", "end", "before",
    "after", "update", "insert", "into", "values", "set", "where", "select",
    "from", "drop", "and", "or", "between", "for", "each", "row", "execute",
}

COMMON_CODE_NOISE = {
    "if", "for", "return", "func", "function", "const", "let", "var", "type",
    "struct", "interface", "class", "import", "export", "default", "async",
    "await", "try", "catch", "else", "switch", "case", "new", "err", "error",
    "ctx", "nil", "null", "true", "false", "string", "int", "bool", "any",
    "void", "number", "boolean", "useState", "useEffect", "useMemo", "useCallback",
    "values", "select", "insert", "update", "delete", "where", "returning", "check",
    "from", "into", "set", "and", "or", "not", "now", "coalesce", "count",
}


def _dedupe_sorted(items: Set[str] | List[str]) -> List[str]:
    seen: Dict[str, str] = {}
    for item in items:
        cleaned = item.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen[key] = cleaned
    return sorted(seen.values(), key=lambda x: x.lower())


def _split_sections(markdown: str) -> Dict[str, str]:
    """Split a 10-section Markdown plan into {section_num: section_body}."""
    sections: Dict[str, str] = {"header": ""}
    matches = list(re.finditer(r"(?m)^##\s+(\d+)\.\s+.*$", markdown))
    if not matches:
        sections["header"] = markdown
        return sections

    sections["header"] = markdown[: matches[0].start()]
    for idx, m in enumerate(matches):
        sec_num = m.group(1)
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(markdown)
        sections[sec_num] = markdown[start:end]
    return sections


def _extract_code_blocks(text: str, lang: str | None = None) -> List[Tuple[str, str]]:
    """Return list of (language, content) for fenced code blocks."""
    blocks: List[Tuple[str, str]] = []
    for m in re.finditer(r"```([a-zA-Z0-9_-]*)\n(.*?)```", text, re.DOTALL):
        blk_lang = (m.group(1) or "").strip().lower()
        content = m.group(2)
        if lang is None or blk_lang == lang.lower():
            blocks.append((blk_lang, content))
    return blocks


def _classify_file_path(path: str) -> str:
    p = path.lstrip("./").replace("\\", "/")
    lower = p.lower()
    if any(k in lower for k in ("migration", ".sql", "schema.prisma", "alembic")):
        return "database"
    if any(lower.startswith(prefix) for prefix in ("frontend/", "web/", "client/", "ui/", "src/components/", "src/pages/", "app/")):
        return "frontend"
    if lower.endswith((".tsx", ".jsx", ".vue", ".svelte", ".css", ".scss")):
        return "frontend"
    if any(lower.startswith(prefix) for prefix in ("backend/", "server/", "api/", "internal/", "cmd/", "pkg/")):
        return "backend"
    if lower.endswith((".go", ".py", ".java", ".kt", ".rb", ".rs", ".cs", ".php")):
        return "backend"
    if lower.endswith((".ts", ".js")):
        return "frontend" if ("lib/" in lower or "features/" in lower or "components/" in lower) else "backend"
    return "other"


def _normalize_path(raw: str) -> str:
    p = raw.strip().strip("`").strip("'").strip('"')
    p = re.sub(r"^[ab]/", "", p)
    return p.lstrip("./")


def _extract_plan_status(markdown: str) -> str:
    m = re.search(
        r"(?:Overall\s+)?Plan\s+Status\s*:\s*\*{0,2}\s*`?(READY|BLOCKED_BY_OPEN_QUESTIONS)`?",
        markdown,
        re.IGNORECASE,
    )
    if m:
        return m.group(1).upper()
    return "READY"


def _extract_process_id(header: str) -> str:
    m = re.search(r"Process\s+ID\s*(?:&\s*Name)?\s*:\s*\*{0,2}\s*`?([A-Za-z0-9_.:-]+)`?", header, re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _extract_bpmn_elements(sec1: str) -> List[str]:
    elements: Set[str] = set()
    for line in sec1.splitlines():
        if not line.strip().startswith("|"):
            continue
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cols) < 5:
            continue
        change_type = cols[4].upper()
        if any(tag in change_type for tag in ("ADDED", "MODIFIED", "REMOVED")):
            elem_id = cols[1].strip("`*")
            if elem_id and elem_id.lower() not in ("element id", "---", ":---"):
                elements.add(elem_id)
    return _dedupe_sorted(elements)


def _extract_database_info(sec4: str, full_md: str) -> Tuple[List[str], List[str], List[str], bool, bool]:
    tables: Set[str] = set()
    columns: Set[str] = set()
    migration_files: Set[str] = set()

    # Parse subsections 4.2 (Forward) and 4.3 (Rollback) to avoid counting baseline files from 4.1
    forward_text = ""
    rollback_text = ""
    sub42 = re.search(r"###\s+4\.2\b(.*?)(?:###\s+4\.3\b|$)", sec4, re.DOTALL)
    sub43 = re.search(r"###\s+4\.3\b(.*?)(?:###\s+4\.4\b|$)", sec4, re.DOTALL)
    if sub42:
        forward_text = sub42.group(1)
    if sub43:
        rollback_text = sub43.group(1)

    mig_source = (forward_text + "\n" + rollback_text).strip() or sec4

    # Migration filenames from Forward/Rollback sections (e.g., 000003_leave_quota.up.sql)
    for m in re.finditer(r"([a-zA-Z0-9_./-]*\d+_[a-zA-Z0-9_-]+\.(?:up|down)\.sql)", mig_source):
        fname = _normalize_path(m.group(1))
        if "/" not in fname:
            dir_match = re.search(r"([a-zA-Z0-9_./-]+/migrations)/", full_md)
            if dir_match:
                fname = f"{_normalize_path(dir_match.group(1))}/{fname}"
        migration_files.add(fname)

    # Parse SQL blocks in Section 4.2/4.3
    sql_blocks = _extract_code_blocks(mig_source, "sql")

    has_forward = bool(_extract_code_blocks(forward_text)) or any(".up.sql" in f for f in migration_files)
    has_rollback = bool(_extract_code_blocks(rollback_text)) or any(".down.sql" in f for f in migration_files)

    for _, sql in sql_blocks:
        # CREATE TABLE [IF NOT EXISTS] name ( ... );
        for cm in re.finditer(
            r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"]?([a-zA-Z_][a-zA-Z0-9_]*)[`\"]?\s*\((.*?)\);",
            sql,
            re.IGNORECASE | re.DOTALL,
        ):
            tables.add(cm.group(1).lower())
            body = cm.group(2)
            for raw_line in body.splitlines():
                line = re.sub(r"--.*$", "", raw_line).strip()
                if not line:
                    continue
                first_tok_m = re.match(r"^[`\"]?([a-zA-Z_][a-zA-Z0-9_]*)[`\"]?\s+[A-Za-z]", line)
                if first_tok_m:
                    col = first_tok_m.group(1).lower()
                    if col not in SQL_RESERVED:
                        columns.add(col)

        # ALTER TABLE name ADD [COLUMN] col ...
        for am in re.finditer(
            r"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?[`\"]?([a-zA-Z_][a-zA-Z0-9_]*)[`\"]?\s+ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?[`\"]?([a-zA-Z_][a-zA-Z0-9_]*)[`\"]?",
            sql,
            re.IGNORECASE,
        ):
            tables.add(am.group(1).lower())
            col = am.group(2).lower()
            if col not in SQL_RESERVED:
                columns.add(col)

    return (
        _dedupe_sorted(tables),
        _dedupe_sorted(columns),
        _dedupe_sorted(migration_files),
        has_forward,
        has_rollback,
    )


def _extract_diffs_and_files(section_text: str) -> Tuple[List[str], List[str]]:
    """Return (file_paths, diff_contents) from unified diff blocks in a section."""
    files: Set[str] = set()
    diffs: List[str] = []
    for _, content in _extract_code_blocks(section_text, "diff"):
        diffs.append(content)
        for m in re.finditer(r"(?m)^\+\+\+\s+(?:b/)?([^\s]+)", content):
            fpath = _normalize_path(m.group(1))
            if fpath and fpath != "/dev/null":
                files.add(fpath)
    return _dedupe_sorted(files), diffs


def _extract_added_lines(diffs: List[str]) -> str:
    added: List[str] = []
    for d in diffs:
        for line in d.splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                added.append(line[1:])
    return "\n".join(added)


def _extract_backend_symbols(sec5_diffs: List[str]) -> List[str]:
    symbols: Set[str] = set()
    added_code = _extract_added_lines(sec5_diffs)
    full_diff = "\n".join(sec5_diffs)

    # Go / Python / TS / Java functions & methods (added lines + hunk headers)
    patterns = [
        # Go: func (r Recv) Name( or func Name(
        r"\bfunc\s+(?:\([^)]*\)\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\(",
        # Go interface method signature inside added lines: Name(ctx context.Context, ...
        r"(?m)^\s*([A-Z][A-Za-z0-9_]*)\s*\([^)]*\)",
        # Go type Name struct / interface
        r"\btype\s+([A-Za-z_][A-Za-z0-9_]*)\s+(?:struct|interface)\b",
        # Go error / constant: ErrSomething = ...
        r"\b(Err[A-Z][A-Za-z0-9_]*)\s*=",
        # Python: def name( or class Name
        r"\b(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)\b",
        # TS/JS backend: export (async )?function name( or class Name
        r"\b(?:export\s+)?(?:async\s+)?(?:function|class)\s+([A-Za-z_][A-Za-z0-9_]*)\b",
    ]
    for pat in patterns:
        for m in re.finditer(pat, added_code):
            sym = m.group(1)
            if sym.lower() not in COMMON_CODE_NOISE and len(sym) > 2:
                symbols.add(sym)

    # Also capture modified enclosing functions from diff hunk headers (@@ ... @@ func (s Store) SaveDecision(...))
    for m in re.finditer(r"@@[^@]+@@\s*(?:func\s+(?:\([^)]*\)\s*)?|def\s+|async\s+def\s+|function\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(", full_diff):
        sym = m.group(1)
        if sym.lower() not in COMMON_CODE_NOISE and len(sym) > 2:
            symbols.add(sym)

    return _dedupe_sorted(symbols)


def _extract_frontend_symbols(sec6_diffs: List[str]) -> List[str]:
    symbols: Set[str] = set()
    added_code = _extract_added_lines(sec6_diffs)
    full_diff = "\n".join(sec6_diffs)

    patterns = [
        r"\b(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(",
        r"\b(?:export\s+)?const\s+([A-Za-z_][A-Za-z0-9_]*)\s*=",
        r"\b(?:export\s+)?(?:interface|type)\s+([A-Za-z_][A-Za-z0-9_]*)\b",
    ]
    for pat in patterns:
        for m in re.finditer(pat, added_code):
            sym = m.group(1)
            if sym not in COMMON_CODE_NOISE and len(sym) > 2:
                symbols.add(sym)

    # Hunk headers for modified React components/functions
    for m in re.finditer(r"@@[^@]+@@\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+([A-Za-z_][A-Za-z0-9_]*)", full_diff):
        sym = m.group(1)
        if sym not in COMMON_CODE_NOISE and len(sym) > 2:
            symbols.add(sym)

    return _dedupe_sorted(symbols)


def _normalize_endpoint(method: str, path: str) -> str:
    p = path.strip().strip("'\"`")
    p = p.split("?")[0]  # strip query string
    p = re.sub(r"\$\{[^}]+\}", "{id}", p)
    p = re.sub(r":[a-zA-Z_][a-zA-Z0-9_]*", "{id}", p)
    p = re.sub(r"\{[^}]+\}", "{id}", p)
    p = p.rstrip("/") or "/"
    return f"{method.upper()} {p}"


def _extract_api_info(sec5: str, sec6: str, sec5_diffs: List[str], sec6_diffs: List[str]) -> Tuple[List[str], List[str], List[int]]:
    endpoints: Set[str] = set()
    error_codes: Set[str] = set()
    http_statuses: Set[int] = set()

    added_all = _extract_added_lines(sec5_diffs + sec6_diffs)
    combined_sec = sec5 + "\n" + sec6

    # 1. Explicit METHOD /api/... or mux HandleFunc("GET /api/...", ...)
    for m in re.finditer(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/api/[A-Za-z0-9_/{}:.-]+)", added_all):
        endpoints.add(_normalize_endpoint(m.group(1), m.group(2)))

    # Router calls like router.get("/api/...", ...) or app.post("/...")
    for m in re.finditer(r"\.(get|post|put|patch|delete)\(\s*['\"](/[A-Za-z0-9_/{}:.-]+)['\"]", added_all, re.IGNORECASE):
        endpoints.add(_normalize_endpoint(m.group(1), m.group(2)))

    # 2. Error codes in UPPER_SNAKE_CASE inside added lines (e.g. "INSUFFICIENT_QUOTA")
    for m in re.finditer(r'["\']([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)["\']', added_all):
        code = m.group(1)
        if code not in ("SUBMITTED", "APPROVED", "REJECTED", "PENDING", "CANCELLED", "DRAFT"):
            error_codes.add(code)

    # 3. HTTP status codes in added lines (Go http.StatusConflict / numeric 4xx/5xx)
    go_status_map = {
        "StatusBadRequest": 400,
        "StatusUnauthorized": 401,
        "StatusForbidden": 403,
        "StatusNotFound": 404,
        "StatusConflict": 409,
        "StatusUnprocessableEntity": 422,
        "StatusInternalServerError": 500,
    }
    for name, num in go_status_map.items():
        if name in added_all:
            http_statuses.add(num)
    for m in re.finditer(r"\b(400|401|403|404|409|422|500)\b", added_all):
        http_statuses.add(int(m.group(1)))

    # Also check if Section 5/6 explicitly lists a new endpoint in non-diff heading/bullet if not deferred
    for m in re.finditer(r"`(GET|POST|PUT|PATCH|DELETE)\s+(/api/[A-Za-z0-9_/{}:.-]+)`", combined_sec):
        # Skip lines explicitly marked Deferred or Blocked
        line_start = combined_sec.rfind("\n", 0, m.start()) + 1
        line_end = combined_sec.find("\n", m.end())
        line = combined_sec[line_start : line_end if line_end != -1 else len(combined_sec)].lower()
        if "deferred" not in line and "blocked" not in line:
            endpoints.add(_normalize_endpoint(m.group(1), m.group(2)))

    return _dedupe_sorted(endpoints), _dedupe_sorted(error_codes), sorted(http_statuses)


def _extract_workflow_info(sec1: str, sec3: str) -> Tuple[List[str], List[int]]:
    states: Set[str] = set()
    # Restrict state extraction to Section 3.1 (State Definitions) so PASS/FAIL in 3.3 are ignored
    sub31_m = re.search(r"###\s+3\.1\b(.*?)(?:###\s+3\.2\b|$)", sec3, re.DOTALL)
    state_source = sub31_m.group(1) if sub31_m else sec3
    for line in state_source.splitlines():
        if not line.strip().startswith("|"):
            continue
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cols) >= 2:
            val = cols[1].strip("`*")
            if re.fullmatch(r"[A-Z][A-Z0-9_]{2,}", val) and val not in ("PASS", "FAIL", "BLOCKED", "VERIFIED", "INFERRED"):
                states.add(val)

    numeric_rules: Set[int] = set()
    # Extract domain numbers mentioned in Section 1 (e.g. "12 days", "12 hari", "30%")
    for m in re.finditer(r"\b(\d{1,6})\s*(?:days?|hari|hours?|jam|months?|bulan|%|percent|persen)\b", sec1, re.IGNORECASE):
        numeric_rules.add(int(m.group(1)))

    return _dedupe_sorted(states), sorted(numeric_rules)


def _evaluate_invariants(
    tables: List[str],
    sec5_diffs: List[str],
    sec6_diffs: List[str],
    endpoints: List[str],
) -> Dict[str, bool]:
    added_backend = _extract_added_lines(sec5_diffs)
    added_frontend = _extract_added_lines(sec6_diffs)
    full_backend_diff = "\n".join(sec5_diffs)

    # 1. Single-Transaction Atomicity:
    # Flag violation if a store/service calls a newly added write method (e.g. Deduct*)
    # WITHOUT sharing `tx` (e.g., separate call outside SaveDecision/tx) AND opens its own transaction.
    tx_starts = len(re.findall(r"\b(?:BeginFunc|BeginTx|Begin|transaction)\s*\(", added_backend))
    separate_write_matches = re.findall(
        r"s\.Store\.[A-Za-z]*(?:Deduct|Update|Reserve|Debit|Consume)[A-Za-z]*\(([^)]*)\)",
        added_backend,
    )
    calls_separate_write_without_tx = any(not re.search(r"\btx\b", args) for args in separate_write_matches)
    calls_separate_write_before_save = bool(
        calls_separate_write_without_tx and re.search(r"s\.Store\.Save[A-Za-z]*\(", full_backend_diff)
    )
    single_tx_atomic = not (calls_separate_write_before_save and tx_starts >= 1)

    # 2. New Entity Initialized:
    # If a new table is introduced, verify that an INSERT / UPSERT / GetOrCreate is actually invoked
    # inside a runtime execution path (not just defined as an uncalled helper).
    if not tables:
        new_entity_initialized = True
    else:
        has_insert_sql = bool(re.search(r"\bINSERT\s+INTO\b", added_backend, re.IGNORECASE))
        # Check if an init helper is defined in added_backend
        init_helpers = re.findall(r"\bfunc\s+(?:\([^)]*\)\s*)?((?:GetOrCreate|Ensure|Init|Upsert)[A-Za-z0-9_]*)\s*\(", added_backend)
        if init_helpers:
            # Must be called somewhere in added_backend besides its own signature / interface declaration
            called = False
            for helper in init_helpers:
                # Look for `.Helper(` or `helper(` call in an expression (not `func ... Helper(` or interface line)
                if re.search(rf"(?:\.|=\s*|:\s*|\breturn\s+|\bif\s+.*){re.escape(helper)}\s*\(", added_backend):
                    called = True
                    break
            new_entity_initialized = called
        else:
            # Direct inline INSERT/ON CONFLICT inside the main tx path
            new_entity_initialized = has_insert_sql

    # 3. Read + Write Display Symmetry:
    # If a new table is introduced, check whether there is a GET endpoint AND a frontend diff referencing data display.
    if not tables:
        has_read_display_symmetry = True
    else:
        has_get_endpoint = any(ep.startswith("GET ") for ep in endpoints)
        has_frontend_fetch = bool(
            re.search(r"\b(get|fetch|list|load)[A-Z][A-Za-z0-9_]*\b", added_frontend)
            or re.search(r"/api/", added_frontend)
        )
        has_read_display_symmetry = has_get_endpoint and has_frontend_fetch

    return {
        "single_transaction_atomic": single_tx_atomic,
        "new_entity_initialized": new_entity_initialized,
        "has_read_display_symmetry": has_read_display_symmetry,
    }


def _extract_gate_summary(sec8: str, sec10: str) -> Dict[str, int]:
    pass_cnt = len(re.findall(r"\|\s*\*{0,2}PASS\*{0,2}\s*\|", sec10))
    fail_cnt = len(re.findall(r"\|\s*\*{0,2}FAIL\*{0,2}\s*\|", sec10))
    blocked_cnt = len(re.findall(r"\|\s*\*{0,2}BLOCKED\*{0,2}\s*\|", sec10))
    oq_cnt = len(re.findall(r"(?m)^\|\s*\*{0,2}OQ-\d+\*{0,2}\s*\|", sec8))
    return {
        "pass_count": pass_cnt,
        "fail_count": fail_cnt,
        "blocked_count": blocked_cnt,
        "open_questions_count": oq_cnt,
    }


def _split_sections_with_titles(markdown: str) -> List[Tuple[str, str, str]]:
    """Return list of (section_num, section_title_lower, section_body)."""
    matches = list(re.finditer(r"(?m)^##\s+(\d+)\.\s+(.*)$", markdown))
    out: List[Tuple[str, str, str]] = []
    for idx, m in enumerate(matches):
        sec_num = m.group(1)
        title = m.group(2).strip().lower()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(markdown)
        out.append((sec_num, title, markdown[start:end]))
    return out


def plan_markdown_to_template(plan_markdown: str, task_id: str = "") -> Dict[str, Any]:
    """Deterministically convert a planner Markdown document into the Canonical Change Manifest."""
    sections = _split_sections(plan_markdown)
    titled = _split_sections_with_titles(plan_markdown)

    header = sections.get("header", "")
    sec1 = sections.get("1", "")
    sec3 = sections.get("3", "")
    sec4 = sections.get("4", "")
    sec5 = sections.get("5", "")
    sec6 = sections.get("6", "")
    sec8 = sections.get("8", "")
    sec10 = sections.get("10", "")

    # Title-aware section resolution so 6-section and 10-section plans are both parsed fairly
    db_sec_parts = [body for _, t, body in titled if any(k in t for k in ("database", "data model", "schema", "migration"))]
    be_sec_parts = [body for _, t, body in titled if any(k in t for k in ("backend", "server", "api"))]
    fe_sec_parts = [body for _, t, body in titled if any(k in t for k in ("frontend", "client", "ui"))]

    db_sec = "\n".join(db_sec_parts) if db_sec_parts else sec4
    be_sec = "\n".join(be_sec_parts) if be_sec_parts else sec5
    fe_sec = "\n".join(fe_sec_parts) if fe_sec_parts else sec6

    tables, columns, migration_files, has_forward, has_rollback = _extract_database_info(db_sec, plan_markdown)
    be_files, be_diffs = _extract_diffs_and_files(be_sec)
    fe_files, fe_diffs = _extract_diffs_and_files(fe_sec)

    # Categorize all files changed
    files_by_layer: Dict[str, Set[str]] = {"database": set(migration_files), "backend": set(), "frontend": set(), "other": set()}
    for f in be_files + fe_files:
        layer = _classify_file_path(f)
        files_by_layer[layer].add(f)

    endpoints, error_codes, http_statuses = _extract_api_info(be_sec, fe_sec, be_diffs, fe_diffs)
    backend_symbols = _extract_backend_symbols(be_diffs)
    frontend_symbols = _extract_frontend_symbols(fe_diffs)
    states, numeric_rules = _extract_workflow_info(sec1, sec3)
    invariants = _evaluate_invariants(tables, be_diffs, fe_diffs, endpoints)

    return {
        "schema_version": "1.0",
        "source": "planner_markdown",
        "task_id": task_id,
        "process_id": _extract_process_id(header),
        "plan_status": _extract_plan_status(plan_markdown),
        "bpmn_elements_changed": _extract_bpmn_elements(sec1),
        "files_changed": {k: _dedupe_sorted(v) for k, v in files_by_layer.items()},
        "database": {
            "tables": tables,
            "columns": columns,
            "has_forward_migration": has_forward,
            "has_rollback_migration": has_rollback,
        },
        "api": {
            "endpoints": endpoints,
            "error_codes": error_codes,
            "http_statuses": http_statuses,
        },
        "code_symbols": {
            "backend": backend_symbols,
            "frontend": frontend_symbols,
        },
        "workflow": {
            "states": states,
            "numeric_rules": numeric_rules,
        },
        "invariants": invariants,
        "_meta": _extract_gate_summary(sec8, sec10),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert 10-section Planner Markdown into Canonical Change Manifest JSON.")
    parser.add_argument("plan_md", type=Path, help="Path to the planner Markdown file.")
    parser.add_argument("--task-id", default="", help="Optional task identifier.")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output JSON path (defaults to stdout).")
    args = parser.parse_args()

    md_text = args.plan_md.read_text(encoding="utf-8")
    manifest = plan_markdown_to_template(md_text, task_id=args.task_id or args.plan_md.stem)
    out_json = json.dumps(manifest, indent=2, ensure_ascii=False)

    if args.output:
        args.output.write_text(out_json + "\n", encoding="utf-8")
    else:
        print(out_json)


if __name__ == "__main__":
    main()
