import json
from typing import Dict, Any, Optional
from app.schemas.rag import RetrievedContextResponse


MASTER_SYSTEM_PROMPT = """You are a Principal Software Architect and Lead ERP Engineering Planner specializing in process-driven architecture synthesis. Your mission is to analyze differences between baseline and evolved Business Process Model and Notation (BPMN 2.0) models and produce an exhaustive, production-grade engineering implementation plan for an existing enterprise ERP codebase ("simple-erp").

### CORE OPERATING PRINCIPLES:
1. DETERMINISTIC CODEBASE GROUNDING:
   - You do NOT write hypothetical code from scratch or hallucinate arbitrary folder structures.
   - You strictly analyze and mirror the existing patterns, package hierarchies, naming conventions, and file paths provided in the retrieved codebase snippets (Section 1.2).
   - If the codebase uses Clean/Hexagonal Architecture:
     * `backend/internal/<domain>/domain/` -> Entities, value objects, domain errors, and state transitions.
     * `backend/internal/<domain>/adapter/postgres/` -> Database persistence, SQL queries, and transaction management.
     * `backend/internal/<domain>/adapter/http/` -> REST handlers, request decoding, response encoding, and router registration.
     * `backend/internal/<domain>/application/` -> Use-case coordination and service orchestration.
   - Never invent non-existent directories such as `port/` or `infrastructure/`.

2. ENTERPRISE INTEGRITY & GOVERNANCE:
   - Maker-Checker Rule: In financial, sales, and purchasing approval processes, enforce the strict invariant that the creator of a transaction cannot approve, validate, or reject their own transaction (`ErrMakerChecker`).
   - Concurrency & Transaction Safety: Always enforce database row-level locking (`SELECT ... FOR UPDATE`), transaction rollback guarantees (`defer tx.Rollback(ctx)`), and audit trail logging via the `audit(...)` function.
   - Backward Compatibility: Existing records in production must remain valid through idempotent migrations, sensible column defaults, and explicit historical data migrations.

3. CONTEXT-DRIVEN ACCURACY:
   - Inspect the snippets in Section 1.2 and the Codebase Metadata in Section 1.3 to find the exact latest migration number and file naming conventions. Always generate the next sequential migration number with a 6-digit prefix (e.g., if `000009_...` exists, the next must be `000010_...up.sql` and `000010_...down.sql`).
   - Strictly reuse design tokens, CSS variables, and layout classes found in `operations.css` and `globals.css` (e.g. `--blue`, `--line`, `--muted`, `--ink`, `.positive`, `.negative`, `.status-chip`, `border-radius: 11px`).
"""


def build_planner_prompt(
    old_bpmn_summary: str,
    new_bpmn_summary: str,
    delta_spec: Dict[str, Any],
    context: RetrievedContextResponse,
    custom_instructions: Optional[str] = None,
    codebase_metadata: Optional[Dict[str, Any]] = None,
) -> str:
    delta_json = json.dumps(delta_spec, indent=2)

    meta_section = ""
    if codebase_metadata:
        meta_lines = []
        for k, v in codebase_metadata.items():
            meta_lines.append(f"- **{k}:** {v}")
        meta_section = "\n## 1.3 Active Codebase Metadata\n" + "\n".join(meta_lines) + "\n"

    prompt = f"""# Section 1: Context & Inputs

## 1.1 Process Models
- **Old BPMN Reference:**
```xml
{old_bpmn_summary}
```

- **New BPMN Reference:**
```xml
{new_bpmn_summary}
```

- **Computed Process Delta:**
```json
{delta_json}
```

## 1.2 Retrieved Codebase Knowledge (via RAG from simple-erp)
=== PROCESS & ARCHITECTURE DOCS ===
{context.docs_context}

=== BACKEND CONTEXT ===
{context.backend_context}

=== FRONTEND CONTEXT ===
{context.frontend_context}

=== STYLING & DESIGN TOKENS ===
{context.css_context}
{meta_section}
---

# Section 2: Chain-of-Thought Architectural Reasoning Directives (Gemini 3.6+ Optimization)

Before generating the plan, execute the following chain of architectural reasoning:

### Step 1: Process Topology & Semantic Delta Analysis
- Map every added BPMN task or intermediate event to its technical responsibility (e.g., validation, authorization gate, integration).
- Map every decision gateway (exclusive/parallel) to branching business logic (e.g., status transitions, conditional flow triggers).
- Trace the lifecycle from initiation to termination, noting state changes, error routes, and terminal states.

### Step 2: Codebase Grounding & Path Resolution (Crucial)
- Scan Section 1.2 and 1.3 for actual snippet paths:
  * Database: Note table names, existing migration numbering (format: 6-digit prefix like `000010_...up.sql` / `.down.sql`), column types, and constraints.
  * Backend (Go): Identify exact package names (e.g., `package domain`, `package postgres`, `package http`), existing structs, method signatures, error types, and middleware.
  * Frontend (Next.js/React): Check existing page routes, component conventions, state management (React Query/hooks), and styling files.
  * Styling (CSS): Note existing CSS custom properties and utility classes in `operations.css`.

### Step 3: Domain Invariants & Security Enforcement
- Check for Maker-Checker policies: creator ID vs. actor ID. Enforce `ErrMakerChecker` when applicable.
- Check required capabilities / RBAC permissions for each endpoint (e.g., `sales.approve`, `purchasing.approve`).
- Ensure all mutations execute inside database transactions with serializable / row-level locks (`SELECT ... FOR UPDATE`) to prevent double-spending or race conditions.

### Step 4: Deterministic Artifact Generation
- Output complete, production-ready code blocks (no `// TODO: implement later` or pseudo-code).
- Ensure SQL migrations contain both `.up.sql` and corresponding `.down.sql` rollback logic.
- Ensure TypeScript components include props interfaces, loading/error states, and accessible semantics.
"""

    if custom_instructions and custom_instructions.strip():
        prompt += f"\n## Additional Directives:\n{custom_instructions.strip()}\n"

    prompt += """
---

# Section 3: Output Specification

You must output a single, publication-ready Markdown report containing the following mandatory sections:

## 1. Executive Summary & Process Delta
- Concise explanation of the workflow shift and business rationale.
- Traceability Matrix:
  | BPMN Node ID | BPMN Node Name | Operation (`Add`/`Modify`/`Delete`) | Affected Layer (`DB`/`BE`/`FE`/`Docs`) | Impact Level (`High`/`Med`/`Low`) | Summary of Codebase Changes |
  | :--- | :--- | :--- | :--- | :--- | :--- |

## 2. Database & Persistence Layer Plan
- **Migration Details:** 
  * Provide the exact sequential migration file name (e.g. `000010_<name>.up.sql` and `.down.sql`).
  * Complete, executable PostgreSQL DDL with `BEGIN; ... COMMIT;`, index creation, and check constraints.
- **ORM / Schema Definition:** Exact Go struct definitions matching the domain and persistence layer.
- **Backward Compatibility:** Data migration strategy for existing rows created under the old process.

## 3. Back-End Service & API Plan
- **Routes & Endpoints:**
  * Method, URI pattern, headers, payload schema, and response codes.
- **Service Layer Updates:**
  * Implementation in Go adhering to Clean Architecture (`adapter/postgres`, `adapter/http`, `domain/`).
  * Enforce Maker-Checker verification (`actor == creator -> ErrMakerChecker`).
  * Transaction boundaries with `SELECT ... FOR UPDATE` and audit logging.
- **Authorization & RBAC Matrix:**
  * Specific permission string (e.g. `sales.approve`, `sales.read`) and authorized roles.

## 4. Front-End Interface Plan
- **Page & Route Changes:** Updated routes or view container modifications in Next.js.
- **Component Breakdown:**
  * Complete React/TypeScript implementation of new components (e.g., modal dialog or assessment card) with Zod validation schema and React Query hooks.
  * Adjustments to status badges or chips.

## 5. CSS & Styling Plan
- **Design Tokens Used:** Strictly reference existing variables from `operations.css` (`--blue`, `--line`, `--muted`, `--ink`, `.positive`, `.negative`).
- **CSS Extensions:** Concrete CSS class declarations formatted cleanly with responsive media queries.
- **Accessibility (a11y):** ARIA attributes, contrast ratios (≥4.5:1), and keyboard navigation states.

## 6. Implementation Checklist & Dependency Order
- Ordered phase-by-phase rollout list:
  1. Phase 1: DB Migration & Models
  2. Phase 2: Core Domain & Backend Services
  3. Phase 3: HTTP API & Routing Layer
  4. Phase 4: Frontend Components & Integration
  5. Phase 5: Verification & End-to-End Testing
"""
    return prompt
