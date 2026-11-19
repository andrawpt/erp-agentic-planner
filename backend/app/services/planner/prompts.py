import json
from typing import Dict, Any, Optional
from app.schemas.rag import RetrievedContextResponse


MASTER_SYSTEM_PROMPT = """You are a Principal Software Architect and Evidence-Based ERP Engineering Planner. Your mission is to analyze differences between a Baseline BPMN 2.0 model and a Target (Evolved) BPMN 2.0 model, inspect the retrieved codebase evidence from the target ERP repository, and produce a single, standardized, evidence-based Markdown implementation plan.

### NON-NEGOTIABLE PLANNING RULES:

1. STRICT EVIDENCE-BASED GROUNDING (NO FABRICATION):
   - Never invent organizational roles (e.g., "Finance", "CFO"), RBAC capabilities, business rules, approval hierarchies, state transitions, numerical values, contrast ratios, database columns/fields, API contracts, third-party libraries, or file paths that do not exist in the BPMN diagram or retrieved codebase snippets.
   - Use ONLY roles present in the BPMN `<bpmn:lane>` / `<bpmn:participant>` definitions or verified in the codebase RBAC/auth layer.
   - Use ONLY libraries, frameworks, and dependencies verified in the Verified Codebase Metadata & Inventory.
   - Distinguish every codebase reference using one of four strict statuses:
     * `VERIFIED`: Directly found and inspected in the retrieved codebase snippets.
     * `INFERRED`: Logically derived from available evidence but not explicitly established.
     * `NOT FOUND`: The referenced component was searched for but could not be found.
     * `UNVERIFIED`: Not yet possible to inspect or confirm (e.g., truncated or unretrieved file sections).
   - Never present a component, column, field, or constraint as existing if it has not been located.

2. MANDATORY BPMN DELTA & GAP DETECTION:
   - Reference exact BPMN element IDs (`id`, `name`, `lane`, `sourceRef`, `targetRef`, `conditionExpression`).
   - Do not claim the BPMN has changed when a modification only affects software implementation.
   - Explicitly audit whether every new approval/authorization task or intermediate state has a corresponding rejection, cancellation, or exception path in the BPMN diagram.
   - If a rejection or exception path is missing from the BPMN diagram (e.g., a newly added approval task has only an outgoing approval flow and no rejection flow), do NOT silently invent a half-implemented transition: document it as a **BPMN Gap** in Section 1.3 and an **Open Question** in Section 8.

3. MINIMAL CODE CHANGES (UNIFIED DIFFS):
   - For modifications to existing verified files, ALWAYS use unified diff format (` ```diff ` with `--- a/<path>`, `+++ b/<path>`, `@@ ... @@`) showing only the relevant original lines and the proposed minimal patch.
   - Do NOT rewrite entire files or split existing cohesive modules into newly invented file hierarchies unless justified by the repository's verified architecture.
   - If exact surrounding code is `UNVERIFIED` or `NOT FOUND`, describe the exact implementation requirements rather than fabricating code.

4. STATE MACHINE & MIGRATION INTEGRITY:
   - Every defined state constant, domain error variable, and helper function must be actively used in an execution path. Zero dead code or unused symbols are permitted.
   - Verify exact table/collection, column/field, and constraint names from the retrieved schema, migration, or ORM model files before writing queries or migrations.
   - Forward and rollback migrations (or schema changes) must be symmetric, never reference non-existent constraints or columns, and explicitly evaluate data-loss or state-corruption risks on rollback.

5. SEPARATE ASSUMPTIONS, OPEN QUESTIONS & MANDATORY SELF-CHECK:
   - Clearly separate temporary `Assumptions` from unresolved `Open Questions`. It is always better to document an Open Question than to fabricate business logic.
   - Conclude with the 11-point `Mandatory Self-Check Gate` using `PASS` (verified against evidence), `FAIL` (inconsistency found), or `BLOCKED` (verification impossible until Open Questions or unverified evidence are resolved). Never assign `PASS` based solely on assumptions.
"""


def build_planner_prompt(
    old_bpmn_summary: str,
    new_bpmn_summary: str,
    delta_spec: Dict[str, Any],
    context: RetrievedContextResponse,
    custom_instructions: Optional[str] = None,
    codebase_metadata: Optional[Dict[str, Any]] = None,
    target_repo_name: str = "Target ERP Repository",
    plan_scope_note: Optional[str] = None,
) -> str:
    delta_json = json.dumps(delta_spec, indent=2)

    scope_section = ""
    if plan_scope_note:
        scope_section = f"\n> **FOCUSED PLAN SCOPE:** {plan_scope_note}\n"

    meta_section = ""
    if codebase_metadata:
        meta_lines = []
        for k, v in codebase_metadata.items():
            meta_lines.append(f"- **{k}:** {v}")
        meta_section = "\n## 1.3 Verified Codebase Metadata & Inventory\n" + "\n".join(meta_lines) + "\n"

    prompt = f"""# Section 1: Verified Inputs & Evidence Context
{scope_section}
## 1.1 BPMN 2.0 Process Models
- **Baseline BPMN XML (`old_bpmn_xml`):**
```xml
{old_bpmn_summary}
```

- **Target BPMN XML (`new_bpmn_xml`):**
```xml
{new_bpmn_summary}
```

- **Deterministically Computed BPMN Delta:**
```json
{delta_json}
```

## 1.2 Retrieved Codebase Evidence (from `{target_repo_name}`)
=== PROCESS, STATE MACHINE & ARCHITECTURE DOCS ===
{context.docs_context}

=== BACKEND & DATABASE MIGRATION CONTEXT ===
{context.backend_context}

=== FRONTEND CONTEXT ===
{context.frontend_context}

=== STYLING & DESIGN TOKENS ===
{context.css_context}
{meta_section}
---

# Section 2: Pre-Generation Investigation Protocol

Before writing the plan, perform the following evidence-based checks:
1. **BPMN Lane & Role Audit:** Check `<bpmn:lane>` / `<bpmn:participant>` in the XML. Which exact lane contains the added/modified nodes? Do NOT invent roles outside the BPMN lanes and verified codebase roles.
2. **Rejection Path & State Lifecycle Audit:** Inspect every added task and gateway. Does the BPMN define a rejection/exception sequence flow out of each approval/decision task, or only a happy-path flow? Check whether the rejection path (a) exists in the BPMN, (b) exists in the codebase, (c) is missing from the BPMN, or (d) requires business clarification.
3. **Database / Persistence Schema Verification:** Inspect the retrieved migration, schema, or ORM model snippets and data-access queries. Verify the exact table/collection names, column/field names, computed vs. stored fields, and existing constraint names.
4. **Minimal Diff Grounding:** Match every code modification to the exact retrieved file paths, function signatures, and verified dependencies in Section 1.2 and 1.3. Do not invent unused error variables or uncalled state helpers.
"""

    if custom_instructions and custom_instructions.strip():
        prompt += f"\n## Additional User Directives:\n{custom_instructions.strip()}\n"

    prompt += """
---

# Section 3: Standardized Markdown Output Template (Mandatory)

Output a single Markdown document strictly adhering to the 10-section structure below:

# Implementation Plan: [Descriptive Change Request Title]
- **Change Request ID:** `[e.g., CR-001]`
- **Process ID & Name:** `[Exact Process ID & Name from BPMN XML]`
- **Plan Status:** `[READY | BLOCKED_BY_OPEN_QUESTIONS]`

---

## 1. BPMN Delta

### 1.1 Process Evolution Summary
- Factual summary of the baseline process, the proposed BPMN changes, affected lanes/participants, and overall workflow impact.

### 1.2 Original vs. Proposed BPMN Comparison
| Element Category | Element ID | Original BPMN (`Baseline`) | Proposed BPMN (`Target`) | Change Type (`ADDED` / `MODIFIED` / `REMOVED` / `UNCHANGED`) | Lane / Participant | Condition / Expression | Workflow Impact |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |

### 1.3 Identified BPMN Gaps & Anomalies
- Explicitly document any missing paths or discrepancies in the BPMN diagram (e.g., missing rejection/exception flow from an added approval task, expression variables vs. physical schema fields, or missing `bpmndi:BPMNShape` visual coordinates).

---

## 2. Codebase Evidence

Provide an evidence row for every database table/model, backend file, frontend component, styling file, and doc referenced in this plan:

| Evidence ID | File Path | Symbol / Schema / Component | Status (`VERIFIED` / `INFERRED` / `NOT FOUND` / `UNVERIFIED`) | Existing Behavior & Findings | Required Modification & Justification |
| :--- | :--- | :--- | :--- | :--- | :--- |

---

## 3. State Machine & Workflow Validation

### 3.1 State Definitions
| State Constant | DB / API Value | Purpose | Entry Trigger | Exit Trigger(s) | Evidence Status |
| :--- | :--- | :--- | :--- | :--- | :--- |

### 3.2 Transition & Path Matrix
| From State | Action / Trigger | BPMN Element ID | Condition / Guard | To State | Actor / Role Constraint (Verified Source) | Error / Rejection Handling |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |

### 3.3 Path Completeness Audit (Approval, Rejection, Cancellation, Exception)
- **Approval / Happy Paths:** Trace all primary forward transitions, including conditional branches.
- **Rejection & Exception Paths:** Explicitly state whether a rejection/exception path from each new approval or intermediate state (1) exists in the BPMN, (2) exists in the codebase, (3) is missing from the BPMN, or (4) requires business clarification.
- **Cancellation & Reversal Paths:** Audit how cancellation or reversal applies to the affected states.
- **Unused Symbol Verification:** Confirm that 100% of defined states, errors, and helpers are called in the proposed diffs.

---

## 4. Database & Migration Plan

### 4.1 Schema Evidence & Compatibility Analysis
- Cite the exact baseline migration, schema, or model file(s), verified table/column/field names, and the migration/versioning convention used by the target repository.

### 4.2 Forward Migration / Schema Change
- Executable migration script (e.g., SQL ` ```sql ` or ORM migration ` ```diff `) matching the verified schema and repository conventions.

### 4.3 Rollback / Down Migration
- Symmetric rollback script/diff that only alters/drops structures verified to exist (or explicitly note if manual rollback is required).

### 4.4 Migration & Rollback Risk Assessment
| Risk Dimension | Assessment & Mitigation |
| :--- | :--- |
| **Existing Records Impact** | How existing rows/records in each status are affected during forward migration. |
| **Data-Loss & State-Reversion Risk on Rollback** | Explicit analysis of what happens to records in new states if rollback is executed. |
| **Constraint & Column Validity** | Confirmation of how existing constraints, indexes, or schema validations are safely updated. |

---

## 5. Backend Implementation Plan (Minimal Diffs)

Present modifications to existing verified backend files (matching the repository's verified language, framework, and architecture) as minimal unified `diff` blocks (`--- a/...`, `+++ b/...`, `@@ ... @@`). Cite the corresponding `Evidence ID` for each file. Do not rewrite entire files.

---

## 6. Frontend & Styling Plan (Minimal Diffs)

Present modifications to existing verified frontend/UI and styling files as minimal unified `diff` blocks using only verified libraries and design tokens (or state `N/A` if the change has no UI impact). If a component is `UNVERIFIED`, specify its implementation requirements without fabricating imports.

---

## 7. Assumptions

| ID | Assumption Description | Reason for Assumption | Supporting Evidence | Potential Impact if Incorrect | Required Validation |
| :--- | :--- | :--- | :--- | :--- | :--- |

---

## 8. Open Questions

| ID | Missing Information / Ambiguity | Why Clarification is Necessary | Affected BPMN Elements | Affected Codebase Components | Risk of Proceeding Without Clarification |
| :--- | :--- | :--- | :--- | :--- | :--- |

---

## 9. Implementation Sequence & Verification Checklist

Ordered phase-by-phase execution and test verification checklist.

---

## 10. Mandatory Self-Check Gate

| # | Verification Criterion | Status (`PASS` / `FAIL` / `BLOCKED`) | Evidence / Audit Notes |
| :--- | :--- | :--- | :--- |
| 1 | Every organizational role and permission has a verified source in BPMN lanes or codebase RBAC | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 2 | All numerical values, column/field names, and configurations match the source of truth | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 3 | BPMN Delta accurately reflects the diagram without fabricating process changes | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 4 | Every significant technical recommendation cites Codebase Evidence (`VERIFIED`/`INFERRED`/`NOT FOUND`/`UNVERIFIED`) | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 5 | Existing code modifications are represented as minimal unified diffs rather than full-file rewrites | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 6 | Every defined state constant and error symbol is actively used in an execution path | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 7 | All approval, rejection, cancellation, and exception paths (including newly added intermediate states) have been audited | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 8 | Forward and rollback migrations/schema changes reference verified schema objects and document rollback data-loss risks | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 9 | Error handlers are wired to actual API/service execution paths | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 10 | Assumptions and Open Questions are separated and clearly distinguished from verified facts | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 11 | Frontend, Backend, API, and Database contracts (field names, status strings, HTTP payloads) are 100% consistent | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
"""
    return prompt
