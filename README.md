# ERP Agentic Planner

BPMN-driven engineering plan generator for ERP codebases.

The project compares a baseline and a target BPMN 2.0 process model, computes a deterministic semantic delta, splits the changes into focused change units, retrieves relevant codebase context, and asks an LLM to produce an implementation plan covering database migrations, backend services, and frontend changes.

> **Status:** MVP (`v0.2.0`). All three planning setups (`single_no_rag`, `single_rag`, `multi_rag`), and the clean-baseline L1–L3 evaluation suite ([`evaluation/`](evaluation/README.md)) are implemented.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Features](#2-features)
3. [Quick Start](#3-quick-start)
4. [Configuration](#4-configuration)
5. [Usage](#5-usage)
6. [Planning Setups](#6-planning-setups)
7. [API Reference](#7-api-reference)
8. [Architecture](#8-architecture)
9. [RAG Design](#9-rag-design)
10. [Known Limitations](#10-known-limitations)
11. [Roadmap](#11-roadmap)
12. [Troubleshooting](#12-troubleshooting)
13. [Acknowledgements](#13-acknowledgements)

---

## 1. Overview

Changing a business process usually requires coordinated changes across database schemas, backend services, API contracts, and frontend components. BPMN models often act as the process source of truth, but translating a process change into an engineering plan is still manual.

**ERP Agentic Planner** automates the first draft of that translation:

1. Parse the baseline and target BPMN models.
2. Compute a deterministic semantic delta (added, modified, and removed nodes and sequence flows).
3. Split the delta into focused change units, so one process change does not get mixed with another.
4. Collect repository context through BM25 retrieval, repository metadata, and optional direct file inspection.
5. Generate a structured engineering plan for each change unit using one of three planning setups.
6. Return the plans, execution specs, and agent traces through the REST API or the React dashboard.

The deterministic work (parsing, diffing, change-unit splitting, retrieval) does not depend on the LLM. The LLM is used only for the generative stages: analysis, research, plan synthesis, and review.

### High-Level Pipeline

```mermaid
flowchart LR
    subgraph INPUT["Inputs"]
        OLD["Baseline BPMN XML"]
        NEW["Target BPMN XML"]
        REPO["Target repository"]
    end

    subgraph DET["Deterministic analysis"]
        PARSE["BPMN parser"]
        DIFF["Diff engine"]
        SPLIT["Change-unit splitter"]
    end

    subgraph KB["Codebase knowledge"]
        INDEXER["Codebase indexer"]
        STORE[("BM25 index<br/>rag_index.json")]
        RETRIEVER["Context retriever"]
    end

    subgraph SETUP["Selected planning setup"]
        MODE{"mode"}
        S1["Single Agent<br/>No RAG"]
        S2["Single Agent<br/>With RAG"]
        S3["Multi-Agent<br/>LangGraph + RAG"]
    end

    OUT["PlanItem list<br/>Markdown + execution_spec + agent_traces"]

    OLD --> PARSE
    NEW --> PARSE
    PARSE --> DIFF
    DIFF --> SPLIT
    SPLIT --> MODE
    MODE --> S1
    MODE --> S2
    MODE --> S3
    REPO --> INDEXER
    INDEXER --> STORE
    STORE --> RETRIEVER
    RETRIEVER --> S2
    RETRIEVER --> S3
    REPO -.->|direct file inspection| S3
    S1 --> OUT
    S2 --> OUT
    S3 --> OUT
```

### Design Goals

- **Deterministic process analysis:** BPMN parsing, diffing, and change-unit splitting never depend on the LLM.
- **Grounded generation:** plans should reference verified repository paths, symbols, migrations, and UI patterns.
- **Comparable planning setups:** the same diff and retrieval inputs can be run through single-agent and multi-agent configurations.
- **Provider-agnostic LLM integration:** the model can be swapped without changing planner logic.
- **Inspectable pipeline:** each stage is available through the REST API, and every plan carries an execution spec and agent trace.

---

## 2. Features

- **BPMN 2.0 parser:** nodes, tasks, events, gateways, subprocesses, call activities, lanes, sequence flows, conditions, message flows, and text annotations.
- **Deterministic diff engine:** detects added, removed, and modified nodes and sequence flows, including field-level changes.
- **Change-unit splitter:** turns changed activities into focused planning units and attaches adjacent changed gateways/events to the relevant unit.
- **Three planning setups:** `single_no_rag`, `single_rag`, and `multi_rag` (LangGraph).
- **BM25 retrieval:** indexes documentation, backend code and migrations, frontend code, and CSS across four retrieval layers.
- **Dynamic target repository:** index and plan against any local repository, not only the default `simple-cuti` / `Simple-ERP` examples.
- **Repository-aware prompts:** includes verified paths, migration conventions, framework metadata, and enterprise constraints.
- **Multi-plan responses:** one `PlanItem` per change unit, with a summary and an aggregate response.
- **Execution specs:** machine-readable artifacts derived from each plan, including migrations, code modifications, evidence sources, and self-check results.
- **Agent traces:** per-step status, duration, and summary for each planning setup.
- **Multi-provider LLM factory:** NVIDIA NIM (default), OpenRouter, OpenAI, Google Gemini, Groq, and Ollama.
- **React dashboard:** repository loader, BPMN picker/upload, BPMN preview, semantic delta viewer, plan viewer, execution trace, and light/dark themes.
- **REST API:** 15 endpoints for health checks, LLM testing, BPMN parsing/diffing, repository indexing, RAG search, and plan generation.

---

## 3. Quick Start

### 3.1 Prerequisites

- Python 3.11 or newer
- Node.js 18 or newer and npm (for the frontend)
- Git
- An API key for at least one supported LLM provider
- A local checkout of the target repository you want to analyze (for example, `simple-cuti` or `Simple-ERP`)

> The backend loads `.env` and the default RAG index relative to the current working directory. Run backend commands from `backend/` unless you explicitly configure absolute paths.

### 3.2 Backend Setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env` and configure at least:

- one provider API key,
- `LLM_PROVIDER` and `LLM_MODEL`,
- `SIMPLE_ERP_PATH`, which is not in `.env.example`, so add the line yourself: `SIMPLE_ERP_PATH="/absolute/path/to/target-repo"`. You can skip it if you load the repository from the web UI or pass `target_repo_path` per request.

Start the API:

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Verify that the API is running:

```bash
curl http://localhost:8000/api/v1/health
curl http://localhost:8000/api/v1/llm/info
```

Interactive API documentation:

- `http://localhost:8000/docs`
- `http://localhost:8000/redoc`

### 3.3 Build the RAG Index

A prebuilt index is available at `backend/data/rag_index.json`. It is a snapshot of the last indexed repository, so rebuild it whenever you switch target repositories or want fresh context.

Index the repository configured in `backend/.env`:

```bash
curl -X POST "http://localhost:8000/api/v1/rag/index"
```

Index a specific directory:

```bash
curl -X POST "http://localhost:8000/api/v1/rag/index" \
  -H "Content-Type: application/json" \
  -d '{"repo_path": "/absolute/path/to/target-repo"}'
```

The same operation is available with a query parameter:

```bash
curl -X POST "http://localhost:8000/api/v1/rag/index?base_dir=/absolute/path/to/target-repo"
```

Check index status:

```bash
curl http://localhost:8000/api/v1/rag/status
```

Indexing is synchronous and replaces the active index. Only one repository is indexed at a time.

> Indexing overwrites `backend/data/rag_index.json`, which is tracked by Git and used as the clean baseline by the [evaluation suite](evaluation/README.md). Back it up before indexing if you plan to run evaluations.

### 3.4 Frontend Setup

```bash
cd frontend
npm install
npm run dev
```

The development server runs at `http://localhost:5173` and proxies `/api` requests to `http://localhost:8000`.

For a production build:

```bash
npm run build
npm run preview
```

### 3.5 Smoke Test

With the backend running:

```bash
curl http://localhost:8000/api/v1/health
curl http://localhost:8000/api/v1/llm/info
curl http://localhost:8000/api/v1/rag/status
```

There is currently no automated test suite. The project is validated manually through the REST API and the dashboard; this is tracked in [Known Limitations](#10-known-limitations) and [Roadmap](#11-roadmap).

---

## 4. Configuration

Configuration is loaded from `backend/.env` using `pydantic-settings`. The file is gitignored and must not contain committed secrets.

### 4.1 Core Settings

| Variable | Default | Description |
|---|---|---|
| `PROJECT_NAME` | `ERP Agentic Planner` | API and OpenRouter title |
| `ENVIRONMENT` | `development` | Environment label; `development` also enables Uvicorn reload in `python -m app.main` |
| `HOST` | `0.0.0.0` | API bind address |
| `PORT` | `8000` | API port |
| `API_V1_PREFIX` | `/api/v1` | API route prefix |
| `CORS_ORIGINS` | localhost ports 5173, 3000, 8000 | Allowed frontend origins as a JSON list |
| `LLM_PROVIDER` | `nvidia` | Active provider |
| `LLM_MODEL` | `nvidia/nemotron-3-ultra-550b-a55b` | Provider-specific model ID |
| `LLM_TEMPERATURE` | `0.2` | Sampling temperature |
| `LLM_MAX_TOKENS` | `16384` | Maximum completion tokens |

### 4.2 LLM Providers

| Provider | `LLM_PROVIDER` values | Required key | Additional settings |
|---|---|---|---|
| NVIDIA NIM (default) | `nvidia`, `nvidia_nim` | `NVIDIA_API_KEY` | `NVIDIA_BASE_URL` (default `https://integrate.api.nvidia.com/v1`) |
| OpenRouter | `openrouter`, `open_router` | `OPENROUTER_API_KEY` or `OPENAI_API_KEY` | `OPENROUTER_BASE_URL`, `OPENROUTER_REASONING_MAX_TOKENS` |
| OpenAI | `openai` | `OPENAI_API_KEY` | Uses the OpenAI SDK through LangChain |
| Google Gemini | `google` | `GOOGLE_API_KEY` | Automatic fallback chain for selected Gemini models |
| Groq | `groq` | `GROQ_API_KEY` | `GROQ_BASE_URL`; completion tokens are capped at 8192 |
| Ollama | `ollama` | None | `OLLAMA_BASE_URL` (default `http://localhost:11434`) |

Provider notes:

- The default configuration uses NVIDIA NIM through an OpenAI-compatible endpoint.
- OpenRouter accepts an optional reasoning budget through `OPENROUTER_REASONING_MAX_TOKENS` and sends `HTTP-Referer` and `X-Title` headers.
- Ollama tries `langchain-ollama`, then `langchain-community`, then an OpenAI-compatible endpoint. `langchain-ollama` is not listed in `requirements.txt`; install it separately for the best Ollama compatibility.
- Any provider that exposes an OpenAI-compatible API can be used through the OpenRouter or NVIDIA NIM paths if its model ID is supported by the account.

### 4.3 Target Repository and RAG Settings

| Variable | Required | Description |
|---|---|---|
| `SIMPLE_ERP_PATH` | Recommended | Path to the target repository. Can be set in `backend/.env`. |
| `TARGET_REPO_PATH` | Optional | Process-environment override read by the path resolver. Useful in shells and CI. |
| `RAG_DATA_DIR` | No | Currently has no effect: the setting is defined, but the index is always stored in `data/` relative to the backend working directory |

Path resolution order:

1. `target_repo_path` in a plan request, if provided.
2. The repository path stored in the active RAG index.
3. `SIMPLE_ERP_PATH` from `.env`.
4. `TARGET_REPO_PATH` or `SIMPLE_ERP_PATH` from the process environment.
5. Fallback candidates relative to the backend working directory: `../../simple-cuti`, `../simple-cuti`, `simple-cuti`, then the same variants of `Simple-ERP`.

The target repository can be any local codebase that the indexer understands. `simple-cuti` and `Simple-ERP` are only default examples.

### 4.4 Example NVIDIA Configuration

```dotenv
PROJECT_NAME="ERP Agentic Planner"
ENVIRONMENT="development"
HOST="0.0.0.0"
PORT=8000
CORS_ORIGINS=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:3000", "http://localhost:8000"]

LLM_PROVIDER="nvidia"
LLM_MODEL="nvidia/nemotron-3-ultra-550b-a55b"
LLM_TEMPERATURE=0.2
LLM_MAX_TOKENS=16384

NVIDIA_API_KEY="<your-api-key>"
NVIDIA_BASE_URL="https://integrate.api.nvidia.com/v1"

SIMPLE_ERP_PATH="/absolute/path/to/target-repo"
```

### 4.5 Example OpenRouter Configuration

```dotenv
LLM_PROVIDER="openrouter"
LLM_MODEL="<provider/model-id>"
LLM_TEMPERATURE=0.2
LLM_MAX_TOKENS=16384

OPENROUTER_API_KEY="<your-api-key>"
OPENROUTER_BASE_URL="https://openrouter.ai/api/v1"
OPENROUTER_REASONING_MAX_TOKENS=2048
```

---

## 5. Usage

### 5.1 Web UI Workflow

1. Start the backend on port `8000` and the Vite dev server on port `5173`.
2. Enter the target repository path in the toolbar and click **Load & Index**. This rebuilds the BM25 index and scans the repository for `.bpmn` files.
3. Load the two process models. The file picker fills whichever tab is active:
   - open the **Base BPMN** tab, then choose the baseline file from the **Select BPMN** dropdown;
   - open the **New BPMN** tab, then choose the target file from the same dropdown.

   You can also click **Upload .bpmn** in each tab, or switch to **XML** and paste the model.
4. Use the preview/XML toggle to inspect either model.
5. Click **Analyze Diff** to view added, modified, and removed nodes and flows.
6. Select a planning setup: single agent without RAG, single agent with RAG, or multi-agent with RAG.
7. Click **Generate Plan**.
8. Inspect the generated plans in the right-hand panel:
   - one tab per change unit,
   - rendered Markdown, raw Markdown, or execution-spec JSON,
   - plan status and self-check results,
   - agent execution trace (one step for single-agent setups, one per agent step for multi-agent runs),
   - copy/download actions.
9. Toggle the light/dark theme from the header. The preference is stored in `localStorage`.

#### Try It with the Bundled Example

The repository includes three baseline/target pairs in `evaluation/ground_truth/bpmn_cases/`, based on the `simple-cuti` leave-request process:

| Case | Base BPMN | New BPMN |
|---|---|---|
| L1: quota deduction | `l1-pengajuan-cuti.bpmn` | `l1-pengajuan-cuti-update-1-act.bpmn` |
| L2: notifications | `l2-permintaan-cuti.bpmn` | `l2-permintaan-cuti-v2.bpmn` |
| L3: quota check | `l3-ajukan-permintaan-cuti.bpmn` | `l3-ajukan-cuti-v2.bpmn` |

In the UI, upload one pair with **Upload .bpmn**, then continue from step 4 above. To check the diff from the project root without using an LLM:

```bash
curl -X POST "http://localhost:8000/api/v1/bpmn/diff-files" \
  -F "old_file=@evaluation/ground_truth/bpmn_cases/l1-pengajuan-cuti.bpmn" \
  -F "new_file=@evaluation/ground_truth/bpmn_cases/l1-pengajuan-cuti-update-1-act.bpmn"
```

The L1 pair should report `"total_changes": 4`. Generating a plan requires a working LLM API key.

### 5.2 Generate a Plan from the API

Using files:

```bash
curl -X POST "http://localhost:8000/api/v1/plan/generate-from-files" \
  -F "old_file=@/absolute/path/to/baseline.bpmn" \
  -F "new_file=@/absolute/path/to/target.bpmn" \
  -F "custom_instructions=Focus on backward-compatible database changes."
```

> `/plan/generate-from-files` accepts only `old_file`, `new_file`, and `custom_instructions`. It always uses the default planning setup (`single_rag`). To choose `mode`, `max_revisions`, or `target_repo_path`, use the JSON endpoint below.

Using JSON:

```bash
curl -X POST "http://localhost:8000/api/v1/plan/generate" \
  -H "Content-Type: application/json" \
  -d '{
    "old_bpmn_xml": "<baseline BPMN XML>",
    "new_bpmn_xml": "<target BPMN XML>",
    "mode": "multi_rag",
    "max_revisions": 1,
    "target_repo_path": "/absolute/path/to/target-repo",
    "custom_instructions": "Focus on backward-compatible database changes.",
    "temperature": 0.2,
    "max_tokens": 16384
  }'
```

### 5.3 What the Response Contains

- `plan_markdown` and `execution_spec` mirror the first generated plan for backwards compatibility.
- `plans[]` contains one `PlanItem` per change unit. Use this array for multi-change processes.
- `delta_summary` is the full BPMN delta summary.
- `retrieved_chunks_count`, `latency_ms`, and `llm_calls` describe the aggregate run.
- `provider` and `model` identify the LLM configuration.
- `metadata` contains the last provider response metadata, such as token usage and finish reason when available.

### 5.4 Plan Output Sections

Every plan follows the same 10-section Markdown template:

| # | Section | Contents |
|---:|---|---|
| 1 | BPMN Delta | Process evolution, original vs proposed model, BPMN gaps and anomalies |
| 2 | Codebase Evidence | Verified repository snippets, paths, and evidence status |
| 3 | State Machine & Workflow Validation | State definitions, transition matrix, path completeness audit |
| 4 | Database & Migration Plan | Schema compatibility, forward migration, rollback, risk assessment |
| 5 | Backend Implementation Plan | Minimal unified diffs for handlers, services, repositories, and models |
| 6 | Frontend & Styling Plan | Minimal unified diffs for components, API clients, and design tokens |
| 7 | Assumptions | Documented engineering assumptions and resolved ambiguities |
| 8 | Open Questions | Fatal business-domain blockers, if any |
| 9 | Implementation Sequence & Verification Checklist | Ordered work plan and verification steps |
| 10 | Mandatory Self-Check Gate | 11-point PASS/FAIL/BLOCKED self-check |

Each plan reports one of three statuses: `READY`, `BLOCKED_BY_OPEN_QUESTIONS`, or `DRAFT`.

### 5.5 Enterprise Constraints in the Prompt

The system prompt encodes ERP-specific expectations, including:

- Maker-Checker separation of duties,
- row-level locking for concurrent state transitions,
- audit trails for critical actions,
- backward-compatible, ordered database migrations,
- reuse of existing CSS design tokens and UI patterns,
- verified evidence labels instead of invented paths or symbols.

These constraints improve consistency, but they do not replace human review. See [Known Limitations](#10-known-limitations).

---

## 6. Planning Setups

All three setups share the same deterministic preprocessing: BPMN parsing, diffing, and change-unit splitting. They differ in how much context they receive and how many LLM steps they execute.

### 6.1 Mode Comparison

| Setup | `mode` | Codebase context | Repository metadata | LLM calls | Revision loop |
|---|---|---|---|---|---|
| Single Agent, no RAG | `single_no_rag` | None | No | 1 | No |
| Single Agent, with RAG | `single_rag` | BM25 retrieval across four layers | Yes | 1 | No |
| Multi-Agent, LangGraph + RAG | `multi_rag` | Initial BM25 retrieval + up to 5 direct file reads | Yes | 4 + revisions | Yes, up to `max_revisions` |

`single_rag` is the default. `max_revisions` applies only to `multi_rag` and accepts `0`-`3` (default `1`).

### 6.2 Single Agent Without RAG (`single_no_rag`)

The simplest baseline. The model receives the BPMN XML, the deterministic delta, custom instructions, and the enterprise rules, but no retrieved code, repository metadata, or file contents.

```mermaid
flowchart LR
    U["Change-unit delta"] --> P["Prompt builder<br/>BPMN XML + delta + enterprise rules"]
    P --> L["LLM<br/>1 call"]
    L --> O["10-section Markdown plan"]
    O --> S["execution_spec<br/>+ 1 agent trace"]
```

Use this setup to measure the value of retrieval or to get a quick draft from process structure alone. Path-level grounding is weakest here; the prompt requires uninspected references to be marked `UNVERIFIED` or `INFERRED`.

### 6.3 Single Agent With RAG (`single_rag`)

The balanced default. Before generation, the retriever builds a query from changed nodes, lanes, annotations, called elements, and flow conditions. It performs BM25 search per layer and adds repository metadata such as detected paths and migration filenames.

```mermaid
flowchart LR
    U["Change-unit delta"] --> R["BM25 retrieval<br/>backend / frontend / CSS / docs"]
    U --> M["Repository metadata<br/>paths, migrations, tech stack"]
    R --> P["Prompt builder<br/>delta + retrieved snippets + metadata"]
    M --> P
    P --> L["LLM<br/>1 call"]
    L --> O["10-section plan<br/>execution_spec + trace"]
```

This setup is a single LLM call and is usually the best cost/quality tradeoff for well-scoped changes.

### 6.4 Multi-Agent With RAG (`multi_rag`)

The highest-grounding setup, implemented as a LangGraph `StateGraph`. It uses four agents and can revise the plan when the reviewer finds technical defects.

```mermaid
flowchart TD
    U["Change-unit delta"] --> A["1. BPMN Analyst<br/>audits delta, lanes, annotations, gaps"]
    U --> R["Initial BM25 retrieval<br/>backend / frontend / CSS / docs"]
    R --> B["2. Codebase Researcher<br/>RAG + up to 5 direct file reads"]
    A --> B
    REPO["Target repository"] --> B
    B --> C["3. Implementation Planner<br/>10-section plan + unified diffs"]
    C --> D["4. Technical Reviewer<br/>compile, transaction, dead-code audit"]
    D --> Q{"REVISE and<br/>revision budget left?"}
    Q -->|yes| C
    Q -->|no| O["PlanItem<br/>plan + execution_spec + traces"]
```

What each agent does:

1. **BPMN Analyst** audits the delta, lanes, annotations, called elements, and process gaps.
2. **Codebase Researcher** receives the initial RAG context, identifies up to five additional or truncated files, and reads them directly from disk with a 300-line limit.
3. **Implementation Planner** synthesizes or revises the 10-section plan and unified diffs.
4. **Technical Reviewer** audits the draft for compile errors, transaction boundaries, dead code, and self-check defects. It returns a JSON verdict (`APPROVE` or `REVISE`) and a list of critical issues.

The reviewer can route back to the planner until the revision budget is exhausted. A run uses at least four LLM calls and records one execution trace per agent step.

### 6.5 Multi-Plan Behavior

- One changed activity produces one change unit and one plan.
- If several distinct activities change, the response contains several `PlanItem` objects, one per activity.
- Adjacent changed gateways and events are attached to the activity unit they guard or follow.
- If only gateways or flows change, the planner returns one combined workflow-logic plan.
- The top-level `plan_markdown` mirrors the first plan; use `plans[]` to access every change unit.

---

## 7. API Reference

All endpoints are prefixed with `/api/v1`.

### 7.1 Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Service health check |
| `GET` | `/llm/info` | Current provider, model, and key status |
| `POST` | `/llm/test` | Test an LLM prompt |
| `POST` | `/bpmn/parse` | Parse BPMN XML into a structured model |
| `POST` | `/bpmn/diff` | Compute a delta from two BPMN XML strings |
| `POST` | `/bpmn/diff-files` | Compute a delta from uploaded BPMN files |
| `GET` | `/bpmn/samples` | List the available sample scenario IDs |
| `GET` | `/bpmn/samples/{sample_id}` | Retrieve a sample scenario (`p2p` or `o2c`) |
| `POST` | `/rag/index` | Index a repository directory |
| `GET` | `/rag/status` | Get active index statistics |
| `GET` | `/rag/bpmn-files` | List `.bpmn` files in the target repository |
| `GET` | `/rag/bpmn-file` | Read one `.bpmn` file from the target repository |
| `POST` | `/rag/search` | Search the BM25 index |
| `POST` | `/plan/generate` | Generate plans from BPMN XML strings |
| `POST` | `/plan/generate-from-files` | Generate plans from uploaded BPMN files |

> The sample endpoints expect files in `backend/samples/` (`p2p_baseline.bpmn`, `p2p_with_budget_approval.bpmn`, `o2c_baseline.bpmn`, `o2c_with_credit_check.bpmn`). These sample files are not bundled in the repository; add your own BPMN files there to use the sample endpoints, or use the repository BPMN picker instead.

### 7.2 Plan Generation Request

`POST /api/v1/plan/generate`

```json
{
  "old_bpmn_xml": "<baseline BPMN XML>",
  "new_bpmn_xml": "<target BPMN XML>",
  "mode": "multi_rag",
  "max_revisions": 1,
  "target_repo_path": "/absolute/path/to/target-repo",
  "custom_instructions": "Focus on backward-compatible database changes.",
  "temperature": 0.2,
  "max_tokens": 16384
}
```

Fields:

| Field | Required | Default | Description |
|---|---|---|---|
| `old_bpmn_xml` | Yes | - | Baseline BPMN XML |
| `new_bpmn_xml` | Yes | - | Target BPMN XML |
| `mode` | No | `single_rag` | `single_no_rag`, `single_rag`, or `multi_rag` |
| `max_revisions` | No | `1` | Revision budget for `multi_rag`; valid range `0`-`3` |
| `target_repo_path` | No | Active index or configured path | Repository to inspect for this request |
| `custom_instructions` | No | - | Additional planning directives |
| `temperature` | No | Provider setting | Per-request sampling temperature |
| `max_tokens` | No | Provider setting | Per-request completion token limit |

### 7.3 Plan Generation Response

```json
{
  "plan_markdown": "# Engineering Implementation Plan...",
  "execution_spec": {
    "schema_version": "1.1.0",
    "mode": "multi_rag",
    "plan_status": "READY",
    "bpmn_delta": {},
    "codebase_evidence_sources": [],
    "migrations": [],
    "code_modifications": [],
    "self_check": []
  },
  "plans": [
    {
      "unit_id": "PLAN-01",
      "title": "Added Activity: Budget Approval",
      "change_type": "ADDED",
      "mode": "multi_rag",
      "primary_node_ids": ["PUR-APR-001"],
      "plan_markdown": "# Engineering Implementation Plan...",
      "execution_spec": {
        "schema_version": "1.1.0",
        "mode": "multi_rag",
        "plan_status": "READY"
      },
      "delta_summary": {
        "added_nodes": 1,
        "modified_nodes": 0,
        "removed_nodes": 0,
        "added_flows": 2,
        "modified_flows": 0,
        "removed_flows": 0,
        "total_changes": 3
      },
      "retrieved_chunks_count": 18,
      "latency_ms": 62000,
      "llm_calls": 4,
      "agent_traces": [
        {
          "agent_name": "BPMN Analyst",
          "step": 1,
          "status": "DONE",
          "duration_ms": 9000,
          "summary": "Audited BPMN delta, lanes, annotations, and process gaps."
        }
      ]
    }
  ],
  "total_plans": 1,
  "mode": "multi_rag",
  "target_repo_name": "target-repo",
  "delta_summary": {
    "added_nodes": 1,
    "modified_nodes": 0,
    "removed_nodes": 0,
    "added_flows": 2,
    "modified_flows": 0,
    "removed_flows": 0,
    "total_changes": 3
  },
  "retrieved_chunks_count": 18,
  "latency_ms": 62000,
  "llm_calls": 4,
  "provider": "nvidia",
  "model": "nvidia/nemotron-3-ultra-550b-a55b",
  "metadata": {}
}
```

> Numeric values in the example are illustrative. Actual values depend on the target repository, BPMN change, provider, and mode.

### 7.4 Execution Spec

The execution spec is a machine-readable view of a generated plan:

| Field | Description |
|---|---|
| `schema_version` | Execution spec version |
| `mode` | Planning setup that produced the plan |
| `plan_status` | `READY`, `BLOCKED_BY_OPEN_QUESTIONS`, or `DRAFT` |
| `bpmn_delta` | Deterministic delta in spec format |
| `codebase_evidence_sources` | Retrieved chunks with path, layer, domain, and verification status |
| `migrations` | SQL blocks extracted from the Markdown plan |
| `code_modifications` | Unified diff blocks extracted from the Markdown plan |
| `self_check` | Parsed rows from the mandatory self-check table |
| `unit_id`, `unit_title` | Change unit identity |
| `inspected_files` | Files read directly by the multi-agent researcher |
| `revisions_performed` | Number of reviewer-triggered revisions in multi-agent mode |

The plan itself remains Markdown. The execution spec is derived from it; it is not a separately validated JSON schema for the whole plan.

### 7.5 Selected API Examples

List BPMN files in the target repository:

```bash
curl "http://localhost:8000/api/v1/rag/bpmn-files?repo_path=/absolute/path/to/target-repo"
```

Read one BPMN file:

```bash
curl "http://localhost:8000/api/v1/rag/bpmn-file?path=docs/bpmn/purchase.bpmn&repo_path=/absolute/path/to/target-repo"
```

Search the RAG index:

```bash
curl -X POST "http://localhost:8000/api/v1/rag/search" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "maker checker purchase request approval",
    "layer": "backend",
    "top_k": 8
  }'
```

Compare two BPMN files:

```bash
curl -X POST "http://localhost:8000/api/v1/bpmn/diff-files" \
  -F "old_file=@/absolute/path/to/baseline.bpmn" \
  -F "new_file=@/absolute/path/to/target.bpmn"
```

Test the configured LLM:

```bash
curl -X POST "http://localhost:8000/api/v1/llm/test" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Reply with the word READY.",
    "temperature": 0.0,
    "max_tokens": 16
  }'
```

---

## 8. Architecture

### 8.1 Backend Components

| Layer | Module | Responsibility |
|---|---|---|
| API | `app/api/v1/endpoints/` | Health, LLM, BPMN, RAG, and planning endpoints |
| Configuration | `app/core/config.py` | Environment settings, provider keys, target repository resolution |
| LLM factory | `app/core/llm.py` | Provider-specific chat model construction and fallbacks |
| Schemas | `app/schemas/` | Pydantic request/response models |
| BPMN services | `app/services/bpmn/` | XML parsing, semantic diffing, change-unit splitting, spec formatting |
| Planner | `app/services/planner/` | Orchestration, prompt building, and three planning strategies |
| RAG | `app/services/rag/` | Repository indexing, BM25 scoring, persistence, and retrieval |
| LLM service | `app/services/llm_service.py` | Lightweight prompt testing and provider info |
| Application | `app/main.py` | FastAPI app, CORS, lifespan logging, and router registration |

### 8.2 Request Lifecycle

```mermaid
sequenceDiagram
    participant U as User or UI
    participant A as FastAPI
    participant O as Orchestrator
    participant D as Diff Engine
    participant R as Retriever
    participant L as LLM

    U->>A: POST /api/v1/plan/generate
    A->>O: GeneratePlanRequest
    O->>D: parse and diff BPMN
    D-->>O: BPMNDelta
    O->>O: split delta into change units
    loop For each change unit
        opt RAG-enabled setup
            O->>R: retrieve_for_delta()
            R-->>O: RetrievedContext
        end
        O->>L: prompt or multi-agent workflow
        L-->>O: plan or review verdict
    end
    O-->>A: plans[], execution specs, traces
    A-->>U: GeneratePlanResponse
```

### 8.3 Repository Structure

```text
erp-agentic-planner/
├── backend/
│   ├── app/
│   │   ├── api/v1/
│   │   │   ├── endpoints/
│   │   │   │   ├── bpmn.py
│   │   │   │   ├── health.py
│   │   │   │   ├── llm.py
│   │   │   │   ├── plan.py
│   │   │   │   └── rag.py
│   │   │   └── router.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   └── llm.py
│   │   ├── schemas/
│   │   │   ├── bpmn.py
│   │   │   ├── health.py
│   │   │   ├── llm.py
│   │   │   ├── plan.py
│   │   │   └── rag.py
│   │   ├── services/
│   │   │   ├── bpmn/
│   │   │   │   ├── diff_engine.py
│   │   │   │   └── parser.py
│   │   │   ├── planner/
│   │   │   │   ├── orchestrator.py
│   │   │   │   ├── prompts.py
│   │   │   │   └── strategies/
│   │   │   │       ├── base.py
│   │   │   │       ├── single_no_rag.py
│   │   │   │       ├── single_rag.py
│   │   │   │       └── multi_rag/
│   │   │   │           ├── prompts.py
│   │   │   │           └── workflow.py
│   │   │   ├── rag/
│   │   │   │   ├── indexer.py
│   │   │   │   ├── retriever.py
│   │   │   │   └── vectorstore.py
│   │   │   └── llm_service.py
│   │   └── main.py
│   ├── data/
│   │   └── rag_index.json
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── BPMNEditorPanel.tsx
│   │   │   ├── BPMNPreview.tsx
│   │   │   ├── CodeBlock.tsx
│   │   │   ├── Header.tsx
│   │   │   ├── PlanViewer.tsx
│   │   │   ├── SemanticDeltaViewer.tsx
│   │   │   └── Toolbar.tsx
│   │   ├── services/
│   │   │   └── api.ts
│   │   ├── types/
│   │   │   └── index.ts
│   │   ├── App.tsx
│   │   ├── index.css
│   │   └── main.tsx
│   ├── index.html
│   ├── package.json
│   ├── tailwind.config.ts
│   ├── tsconfig.json
│   └── vite.config.ts
├── evaluation/
│   ├── evaluate_plan.py
│   ├── evaluate_retrieval.py
│   ├── plan_to_template.py
│   ├── run_baselines.py
│   ├── run_case_benchmark.py
│   ├── run_multi_rag.py
│   ├── ground_truth/
│   ├── scenarios/
│   │   ├── single_no_rag/
│   │   ├── single_rag/
│   │   └── multi_rag/
│   ├── retrieval/
│   └── README.md
└── README.md
```

### 8.4 Tech Stack

| Area | Technology |
|---|---|
| Backend framework | FastAPI, Uvicorn |
| Data validation | Pydantic v2, pydantic-settings |
| LLM integration | LangChain Core, LangChain OpenAI, LangChain Google GenAI, LangChain Groq, LangChain Community |
| Agent orchestration | LangGraph |
| Retrieval | Custom BM25 implementation over a JSON index |
| BPMN processing | Python standard library `xml.etree.ElementTree` |
| Frontend | React 18, TypeScript, Vite 5, Tailwind CSS |
| UI utilities | PrismJS, lucide-react, clsx, tailwind-merge |
| HTTP client | httpx |
| Runtime | Python 3.11+, Node.js 18+ |

---

## 9. RAG Design

The current implementation uses **sparse lexical retrieval with BM25**. It does not use embeddings, a vector database, FAISS, or a reranker.

### 9.1 Repository Indexing

`CodebaseIndexer` scans the target repository and creates chunks for four layers:

| Layer | Included sources |
|---|---|
| `docs` | `.md`, `.txt`, `.rst` files |
| `backend` | `.go`, `.py`, `.php`, `.java`, `.kt`, `.rb`, `.rs`, `.cs`, `.sql`, `.prisma`, `.graphql` |
| `frontend` | `.tsx`, `.jsx`, `.vue`, `.svelte`, `.html`, and JS/TS files classified by path |
| `css` | `.css`, `.scss`, `.sass`, `.less` |

Exclusions:

- hidden files and directories,
- `.git`, `node_modules`, `vendor`, `dist`, `build`, `.next`, `.nuxt`, `__pycache__`, virtual environments, `coverage`, `target`, `bin`, `obj`,
- test files (`*_test.go`, `*.test.ts`, `*.test.tsx`, `*.spec.ts`),
- minified JS/CSS and lockfiles,
- files larger than 200 KB.

### 9.2 Chunking and Metadata

- Markdown and text documents are split by headings.
- SQL files are split by `CREATE TABLE` / `ALTER TABLE` blocks.
- Source files up to 300 lines are indexed as one chunk.
- Larger source files are split into 220-line windows with a 180-line step.
- A special parser handles `PROCESS-MAPPING.md` tables and extracts BPMN trace IDs.

Each chunk stores:

- `id`
- `content`
- `source_path`
- `layer`
- `type`
- `domain`
- `bpmn_ids`
- optional metadata
- optional retrieval `score`

Domains are inferred from repository paths such as `internal/<module>`, `features/<module>`, or `modules/<module>`, with a fallback to the filename stem or `general`.

The index is persisted to `backend/data/rag_index.json`.

### 9.3 Retrieval

`BPMNContextRetriever` builds a query from:

- added, removed, and modified node IDs and names,
- lanes and annotations,
- `calledElement` references,
- sequence flow names and conditions,
- an inferred primary domain.

Retrieval parameters:

- BM25: `k1 = 1.5`, `b = 0.75`.
- Default `top_k_per_layer = 8`.
- Per-layer requests: backend up to 10, frontend up to 8, CSS 4, docs up to 8.
- Score boosts: `+50` when a BPMN ID matches, `+10` when the domain matches.
- Retrieved content is truncated per layer before being inserted into the prompt (300 lines backend, 220 frontend, 60 CSS, 120 docs).
- In `multi_rag`, the Codebase Researcher reads up to five additional files directly from disk, with a 300-line limit per file.

### 9.4 Persistence and Limits

- The RAG store loads the JSON index on startup and reports statistics through `/rag/status`.
- Indexing replaces the active index; only one repository is active at a time.
- The committed index is a snapshot. Re-index after switching repositories or pulling significant code changes.
- Retrieval is lexical only: no semantic embeddings, hybrid search, deduplication, or reranking.

---

## 10. Known Limitations

- **MVP scope.** The project is not production-ready and has no automated test suite, benchmark, or CI quality gate.
- **Sparse retrieval only.** BM25 is used without embeddings, hybrid search, or a reranker. Duplicate or low-signal chunks can appear in the context.
- **Path grounding is not guaranteed.** The model may still invent files or directories. Review generated paths and symbols before implementation.
- **Long generation latency.** `single_rag` uses one LLM call; `multi_rag` uses at least four, plus revisions. Complex plans can take a long time.
- **One active index.** Switching target repositories requires re-indexing. Plans generated against a stale index may reference the wrong codebase.
- **Multi-plan aggregation.** The top-level `plan_markdown` mirrors only the first change unit. Consumers must inspect `plans[]` for all changes.
- **Limited upload endpoint.** `/plan/generate-from-files` does not accept `mode`, `max_revisions`, or `target_repo_path`; use the JSON endpoint for full control.
- **Markdown-first output.** Plans are Markdown. The execution spec is derived from the Markdown and is not a fully validated plan schema.
- **No persistent memory or run history.** Each request is independent.
- **No authentication or rate limiting.** The API is intended for local development and research use.
- **Sample BPMN files are not bundled.** The sample endpoints return empty XML until files are placed in `backend/samples/`.
- **Ollama dependency caveat.** The best Ollama path uses `langchain-ollama`, which is not listed in `requirements.txt`.

---

## 11. Roadmap

1. **Evaluation and quality gates (Implemented for L1–L3; CI integration pending)**
   Benchmark-driven evaluation (`evaluation/evaluate_plan.py` and `evaluation/evaluate_retrieval.py`) is implemented with deterministic validators for paths, symbols, migrations, invariants, and retrieval metrics across L1–L3 clean baselines. Next step is tracking latency, token usage, and regression gates in CI.

2. **Anti-hallucination guardrails**
   Move beyond the multi-agent reviewer with citation-first generation, an explicit `INSUFFICIENT_CONTEXT` response when evidence is missing, a pre-generation context check, a post-generation validator, and a bounded auto-repair loop.

3. **Hybrid retrieval**
   Combine BM25 with embeddings, add deduplication and reranking, and improve coverage for frontend and CSS context.

4. **Production hardening**
   Add authentication, rate limiting, asynchronous job execution for long plans, persistent run history, and deployment configuration.

5. **Automated tests and fixtures**
   Add pytest coverage for parsing, diffing, change-unit splitting, retrieval, and API contracts, plus a small set of bundled BPMN fixtures for reproducible end-to-end runs.

---

## 12. Troubleshooting

| Symptom | Likely Cause | Fix |
|---|---|---|
| `Target codebase directory not found` | `SIMPLE_ERP_PATH` is missing or wrong | Set an absolute path in `backend/.env` or pass `target_repo_path` |
| `NVIDIA_API_KEY is not set` | The default NVIDIA provider has no key | Add `NVIDIA_API_KEY` or switch `LLM_PROVIDER` |
| `OPENROUTER_API_KEY is not set` | Provider key is missing | Add the key to `backend/.env` |
| LLM returns 0 characters | Reasoning tokens consumed the completion budget | Increase `LLM_MAX_TOKENS` or `OPENROUTER_REASONING_MAX_TOKENS` |
| HTTP 429 or 503 from provider | Rate limit or provider outage | Switch provider/model or retry later |
| `RAG index is empty` | The index has not been built | Call `POST /api/v1/rag/index` |
| Index points to the wrong repository | The active index is a previous snapshot | Re-index with `repo_path` and check `GET /api/v1/rag/status` |
| `No BPMN differences detected` | Baseline and target are identical | Modify the target BPMN before generating a plan |
| `Invalid BPMN XML` | XML is malformed or not well-formed | Validate the BPMN file before uploading |
| BPMN preview is empty | The XML has no BPMN DI shape coordinates | Check the BPMN diagram data; the planner can still parse semantic elements |
| CORS error in the browser | Frontend origin is not allowed | Add the origin to `CORS_ORIGINS` |
| Frontend cannot reach the API | Backend is not running on port 8000 | Start Uvicorn on port 8000 and check the Vite proxy |
| Sample endpoint returns empty XML | `backend/samples/` files are missing | Add the sample BPMN files or use the repository BPMN picker |
| Ollama import error | `langchain-ollama` is not installed | Install `langchain-ollama` or rely on the community/OpenAI-compatible fallback |
| Mode is ignored by file upload | `/plan/generate-from-files` uses the default mode | Use `POST /plan/generate` with a JSON body to select `mode` |
| Plan references non-existent files | Grounding limitation | Treat the plan as a draft; prefer `multi_rag` and validate paths before implementation |

---

## 13. Acknowledgements

- **simple-cuti** and **Simple-ERP** are the default example repositories used for local indexing and manual validation.
- The backend is built with **FastAPI**, **Pydantic**, **LangChain**, and **LangGraph**.
- The frontend uses **React**, **Vite**, **Tailwind CSS**, **PrismJS**, and **lucide-react**.
- BPMN processing uses Python's standard-library XML parser.
