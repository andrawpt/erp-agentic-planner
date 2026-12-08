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
   - Distinguish between **Blocking Business Ambiguity** and **Minor Diagramming Omissions**:
     * If a rejection/exception/fallback behavior is **explicitly defined** in a BPMN `<bpmn:textAnnotation>`, task documentation, or verified codebase rule — even if a high-level L1 BPMN omits the visual exception sequence flow arrow — document the missing visual arrow as a **Diagramming Note (Non-Blocking)** in Section 1.3 and implement the stated rule. Do NOT mark the plan `BLOCKED_BY_OPEN_QUESTIONS` solely for a missing visual arrow when the business rule is unambiguous.
     * If a rejection/exception path or core business rule is genuinely undefined in both the BPMN (including annotations) and the codebase, do NOT silently invent it: document it as a **BPMN Gap** in Section 1.3 and a blocking **Open Question** in Section 8.

3. MINIMAL CODE CHANGES & VERBATIM DIFF GROUNDING (UNIFIED DIFFS):
   - For modifications to existing verified files, ALWAYS use unified diff format (` ```diff ` with `--- a/<path>`, `+++ b/<path>`, `@@ ... @@`) showing only the relevant original lines and the proposed minimal patch.
   - **Single Final Diff per File:** Never emit a flawed draft diff followed by a "Revised" diff for the same file. Reason internally first, then output only the single, final, transactionally sound diff per file.
   - **Verbatim Grounding:** Copy exact file paths, function/component names, parameter lists, React/UI props, imports, API client calls, and surrounding context lines **verbatim** from Section 1.2. Never invent API wrapper objects (e.g., `api.foo()` when `foo()` is exported directly) or component props/handlers not present in the retrieved snippet.
   - Do NOT rewrite entire files or split existing cohesive modules into newly invented file hierarchies unless justified by the repository's verified architecture.
   - **Pragmatic Handling of `[TRUNCATED]` Files:** If a target file is partially `[TRUNCATED: ...]`, still emit a minimal unified `diff` anchored on the visible top lines (imports, component/function signature, props, state hooks) and add a brief implementation note for any lines below the truncation cut. Only skip the `diff` block if the file was completely unretrieved (`NOT FOUND`). Never treat a truncated or unretrieved file as a plan blocker.

4. STATE MACHINE, TRANSACTION ATOMICITY & DATA LIFECYCLE INTEGRITY:
   - **Zero Dead Code:** Every defined state constant, domain error variable, and repository/store helper function must be actively called in an execution path within the proposed diffs.
   - **Single-Transaction Atomicity:** When a new write/mutation must be atomic with an existing transactional write (e.g., approving a request and deducting a balance/quota/stock), extend or reuse the **same database transaction (`tx`)** — NEVER open a second independent transaction that risks partial commits on conflict or error.
   - **Data Lifecycle & Initialization Completeness:** Whenever a new database table or entity is introduced (e.g., quota, balance, ledger, policy), explicitly design and wire **where the initial row is created** (e.g., lazy `GetOrCreate` inside the same write/approval transaction, creation flow, or seed migration) so the first runtime execution never fails with "not found".
   - Verify exact table/collection, column/field, and constraint names from the retrieved schema, migration, or ORM model files before writing queries or migrations. Match existing naming conventions (e.g., plural vs. singular table names, HTTP status codes).
   - Forward and rollback migrations (or schema changes) must be symmetric, never reference non-existent constraints or columns, and explicitly evaluate data-loss or state-corruption risks on rollback.

5. MANDATORY READ + WRITE FEATURE SYMMETRY (NO WRITE-ONLY PLANS FOR NEW ENTITIES):
   - Whenever a BPMN change introduces ANY new persistent domain entity, balance, quota, ledger, or limit (i.e., a new database table or balance column) that affects user submission or approver decisions, **write-only plans ("No API signature change") are FORBIDDEN** — even if the BPMN diagram only depicts the write/deduction task. You MUST include all three end-to-end:
     1. A minimal `GET` read endpoint in the HTTP handler/router following the repository's existing list/get route naming convention (prefer plural resource naming if existing routes are plural),
     2. The corresponding type/interface and fetch function in the frontend API client, and
     3. Minimal UI display of the current balance/resource in the main frontend workspace/panel so users and approvers can see it alongside existing items.

6. PRAGMATIC DEFAULT-TO-`READY` & CALIBRATED SELF-CHECK (NO OVER-CONSERVATISM):
   - **Default `Plan Status` is `READY`:** Whenever the core business intent is understandable from the BPMN XML and `<bpmn:textAnnotation>`, you MUST set `Plan Status: READY` and produce a complete, executable plan.
   - **Never Block on Engineering Decisions or RAG Truncation:** NEVER set `BLOCKED_BY_OPEN_QUESTIONS` for:
     * Standard engineering choices (e.g., HTTP `409` vs `422`, exact endpoint route naming, error code naming, audit columns like `created_at`/`updated_at`, or whether to lazy-init on submit vs approve). Resolve these decisively using repository conventions and record them in Section 7 (`Assumptions`).
     * Partially truncated (`[TRUNCATED]`) or unretrieved files in the RAG context.
     * Omitted visual exception arrows in L1 BPMN diagrams when the fallback rule is stated in a `<bpmn:textAnnotation>`.
   - Reserve `BLOCKED_BY_OPEN_QUESTIONS` and `BLOCKED` gate statuses **strictly** for fatal business-domain contradictions where two BPMN rules directly conflict and cannot be reconciled.
   - In the 11-point `Mandatory Self-Check Gate`, assign `PASS` whenever a criterion is satisfied by verified evidence OR a reasonable, documented engineering assumption in Section 7.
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
2. **Rejection Path & Annotation Audit:** Inspect every added task, gateway, and `<bpmn:textAnnotation>`. Does the BPMN define a rejection/exception sequence flow OR an explicit text annotation rule? Distinguish between (a) explicitly defined in BPMN flows or `textAnnotation` (implementable, `READY`), (b) existing in codebase, (c) visual arrow omitted in L1 diagram while rule is stated in annotation (non-blocking Diagramming Note), or (d) genuinely undefined business rule (blocking Open Question).
3. **Database, Transaction & Lifecycle Verification:** Inspect the retrieved migration, schema, store, and repository snippets. Verify exact table/collection naming conventions, column names, constraints, and existing transaction boundaries (`tx`). Ensure coupled writes share a **single DB transaction** and any newly introduced table/entity has an explicit initialization path (e.g., lazy `GetOrCreate` inside the write path or seed) that is actually called.
4. **Verbatim Diff Grounding:** Match every code modification to the exact retrieved file paths, function/component signatures, props, imports, and API client functions in Section 1.2 and 1.3. Never invent wrapper shapes or unused error/helper symbols.
5. **Read + Write Feature Symmetry:** If the BPMN change introduces a new user-facing resource, balance, or limit (e.g., quota, budget, stock), check how existing `GET` endpoints and UI panels display domain data and include minimal read/display wiring end-to-end.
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

Present modifications to existing verified backend files (matching the repository's verified language, framework, and architecture) as minimal unified `diff` blocks (`--- a/...`, `+++ b/...`, `@@ ... @@`). Cite the corresponding `Evidence ID` for each file. Do not rewrite entire files. Ensure:
- Coupled state/balance mutations execute inside a **single atomic DB transaction** (extend the existing transaction rather than opening a second one).
- Any new entity/table has its initialization path (e.g., `GetOrCreate` or seed) wired and called inside the diff, with zero uncalled helper functions.
- If a new user-relevant resource/balance is introduced, include the minimal `GET` read endpoint matching existing handler/router conventions.

---

## 6. Frontend & Styling Plan (Minimal Diffs)

Present modifications to existing verified frontend/UI and styling files as minimal unified `diff` blocks using only verified libraries, exact component props/handlers, exact API client exports from Section 1.2, and verified design tokens (or state `N/A` if the change has no UI impact). Do **not** stop at the API client layer alone: include minimal diffs for **every affected UI component, workspace/panel, error display, and stylesheet** needed to surface new states, errors, or resource balances end-to-end. If a component is partially `[TRUNCATED]`, still provide a minimal `diff` anchored on its visible top lines (imports, props, state hooks) plus concise notes for any unshown lines.

---

## 7. Assumptions

Document all pragmatic engineering decisions, schema/naming conventions followed, and non-blocking inferences here so the plan remains `READY` and immediately executable:

| ID | Assumption Description | Reason for Assumption | Supporting Evidence | Potential Impact if Incorrect | Required Validation |
| :--- | :--- | :--- | :--- | :--- | :--- |

---

## 8. Open Questions

Reserve this section **strictly** for fatal business-domain contradictions. Do NOT list technical implementation choices, optional audit columns, or RAG truncation notes here (put those in Section 7). If no fatal business blocker exists, include a single row with `N/A` and keep `Plan Status: READY`:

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
| 6 | Every defined state constant, error symbol, and store/helper function is actively called in an execution path (zero dead code, single-tx atomicity & lifecycle init verified) | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 7 | All approval, rejection, cancellation, and exception paths have been audited (explicit `textAnnotation` fallback rules count as `PASS` with a non-blocking diagramming note if L1 omits the visual arrow) | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 8 | Forward and rollback migrations/schema changes reference verified schema objects and document rollback data-loss risks | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 9 | Error handlers are wired to actual API/service execution paths | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 10 | Assumptions and Open Questions are separated and clearly distinguished from verified facts | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
| 11 | Frontend, Backend, API, and Database contracts (field names, status strings, HTTP payloads) are 100% consistent | `[PASS/FAIL/BLOCKED]` | `[Audit note]` |
"""
    return prompt
