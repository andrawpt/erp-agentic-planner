# ERP Agentic Planner

BPMN-driven engineering plan generator for the **Simple-ERP** codebase.

The project compares two versions of a BPMN 2.0 process model, computes a deterministic semantic delta, retrieves relevant codebase context, and asks an LLM to produce an implementation plan covering database migrations, backend services, and frontend changes.

> **Current status:** MVP. The implementation is a single-shot planner with retrieval-augmented generation. Multi-agent setups, automated evaluation, and anti-hallucination guardrails are planned but not yet implemented.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Key Features](#2-key-features)
3. [Architecture](#3-architecture)
4. [How It Works](#4-how-it-works)
5. [Tech Stack](#5-tech-stack)
6. [Repository Structure](#6-repository-structure)
7. [Prerequisites](#7-prerequisites)
8. [Configuration](#8-configuration)
9. [Getting Started](#9-getting-started)
10. [API Reference](#10-api-reference)
11. [RAG Design](#11-rag-design)
12. [LLM Providers](#12-llm-providers)
13. [Validation Snapshot](#13-validation-snapshot)
14. [Known Limitations](#14-known-limitations)
15. [Roadmap](#15-roadmap)
16. [Troubleshooting](#16-troubleshooting)
17. [Acknowledgements](#17-acknowledgements)

---

## 1. Overview

Changing a business process usually requires coordinated changes across database schemas, backend services, API contracts, and frontend components. In the Simple-ERP project, BPMN models act as the process source of truth, but translating a process change into an engineering plan is still manual.

**ERP Agentic Planner** automates the first draft of that translation:

1. Parse the baseline and evolved BPMN models.
2. Compute a semantic delta (added, modified, and removed nodes and flows).
3. Retrieve relevant codebase knowledge from the Simple-ERP repository.
4. Build a grounded prompt containing process changes, code context, and enterprise constraints.
5. Generate a structured engineering plan as Markdown.

The current implementation focuses on a deterministic pipeline and reproducible context injection. It intentionally does **not** claim to be a fully autonomous multi-agent system yet.

### Design Goals

- **Deterministic process analysis:** BPMN parsing and diffing do not depend on the LLM.
- **Grounded generation:** plans should reference existing codebase patterns and paths.
- **Provider-agnostic LLM integration:** the model can be swapped without changing the planner logic.
- **Inspectable pipeline:** each stage can be tested independently through the REST API.

---

## 2. Key Features

- **BPMN 2.0 parser:** nodes, lanes, sequence flows, conditions, and message flows.
- **Deterministic diff engine:** detects added, modified, and removed nodes and sequence flows.
- **BM25-based RAG:** 308 chunks from 101 source files across documentation, Go backend, TypeScript frontend, and CSS.
- **Grounded prompt builder:** combines the BPMN delta, retrieved code snippets, and codebase metadata.
- **Enterprise constraints:** Maker-Checker, row-level locking, audit trails, migration ordering, and CSS token reuse are encoded in the prompt.
- **Multi-provider LLM factory:** OpenRouter, OpenAI, Google Gemini, Groq, and Ollama.
- **REST API:** 13 endpoints for health checks, LLM testing, BPMN parsing/diffing, RAG indexing/search, and plan generation.
- **Bundled scenarios:** Procure-to-Pay (P2P) and Order-to-Cash (O2C) sample BPMN pairs.
- **Optional React client:** a Vite-based frontend for manually exercising the API.

---

## 3. Architecture

### 3.1 High-Level Architecture

```mermaid
flowchart LR
    subgraph Client
        UI["React Dashboard"]
    end

    subgraph Backend["FastAPI Backend"]
        API["REST API /api/v1"]
        ORCH["Planner Orchestrator"]
        PARSER["BPMN Parser"]
        DIFF["Deterministic Diff Engine"]
        RET["RAG Retriever"]
        PROMPT["Prompt Builder"]
        FACTORY["LLM Factory"]
    end

    subgraph Knowledge["Knowledge Base"]
        ERP["Simple-ERP Repository"]
        IDX["Codebase Indexer"]
        STORE[("BM25 JSON Index")]
    end

    PROVIDER["LLM Provider<br/>OpenRouter / OpenAI / Gemini / Groq / Ollama"]
    PLAN["Engineering Plan<br/>Markdown"]

    UI --> API
    API --> ORCH
    ORCH --> PARSER
    PARSER --> DIFF
    ORCH --> RET
    ORCH --> PROMPT
    PROMPT --> FACTORY
    FACTORY --> PROVIDER
    PROVIDER --> PLAN
    PLAN --> ORCH
    ERP --> IDX
    IDX --> STORE
    STORE --> RET
```

### 3.2 Execution Sequence

```mermaid
sequenceDiagram
    participant U as User
    participant A as FastAPI
    participant O as Orchestrator
    participant D as Diff Engine
    participant R as Retriever
    participant L as LLM

    U->>A: POST /api/v1/plan/generate
    A->>O: GeneratePlanRequest
    O->>D: parse + diff BPMN
    D-->>O: BPMNDelta
    O->>R: retrieve_for_delta(delta)
    R-->>O: RetrievedContext
    O->>O: build system + user prompt
    O->>L: invoke LLM
    L-->>O: Markdown plan
    O-->>A: GeneratePlanResponse
    A-->>U: plan + delta + metadata
```

### 3.3 Design Note

The current implementation is a **linear orchestration pipeline**, not a ReAct loop or LangGraph multi-agent system. The LLM receives one prepared prompt and produces one final response. There is no persistent memory, conversation history, or LLM tool-calling yet.

---

## 4. How It Works

### 4.1 Offline Indexing

The `CodebaseIndexer` scans the Simple-ERP repository and creates retrieval chunks from four layers:

| Layer | Sources | Current Chunks |
|---|---|---:|
| `docs` | `docs/*.md` | 172 |
| `backend` | `backend/internal/**/*.go`, `backend/migrations/*.sql` | 86 |
| `frontend` | `frontend/features`, `components`, `app`, `lib` | 29 |
| `css` | `frontend/**/*.css` | 21 |
| **Total** | **101 source files** | **308 chunks** |

Chunking rules:

- Markdown documents are split by section or table.
- SQL migrations are split by `CREATE TABLE` blocks.
- Go and TypeScript files are indexed per file.
- CSS files are split by selector/comment blocks.
- Test files, `node_modules`, `.next`, and e2e directories are excluded.

Each chunk stores:

- `id`
- `content`
- `source_path`
- `layer`
- `type`
- `domain`
- `bpmn_ids`
- optional retrieval `score`

The index is saved to `backend/data/rag_index.json` (approximately 530 KB).

### 4.2 Online Retrieval and Generation

1. The user submits an old BPMN model and a new BPMN model.
2. `BPMNParser` parses both models into nodes, lanes, sequence flows, conditions, and message flows.
3. `BPMNDiffEngine` computes added, modified, and removed elements.
4. `BPMNContextRetriever` infers the business domain from BPMN ID prefixes such as `PUR`, `SAL`, or `INV`.
5. The retriever builds a query from node names, lanes, and BPMN IDs, then performs BM25 search per layer.
6. The prompt builder combines the BPMN delta, retrieved snippets, and codebase metadata.
7. The LLM generates a Markdown implementation plan.
8. The API returns the plan, delta summary, retrieval count, provider/model information, and token metadata.

The deterministic stages (parsing, diffing, retrieval) are fast. In the sample runs, diffing took 1.4–1.8 ms and retrieval took 0.4–0.5 ms. Most latency comes from LLM generation.

### 4.3 Prompt Structure

The system prompt defines an ERP architect persona and three operating principles:

1. **Deterministic codebase grounding:** follow existing paths, patterns, and architecture.
2. **Enterprise integrity:** enforce Maker-Checker, row-level locking, audit trails, and backward-compatible migrations.
3. **Context-driven accuracy:** use the correct next migration number and reuse existing CSS design tokens.

The user prompt is divided into:

- **Context & Inputs:** old BPMN, new BPMN, computed delta, retrieved code, codebase metadata.
- **Chain-of-Thought Directives:** process topology analysis, codebase grounding, invariant enforcement, artifact generation.
- **Output Specification:** six mandatory sections, traceability matrix, SQL up/down migrations, Go service code, frontend components, CSS, and an implementation checklist.

The prompt is zero-shot: there are no Few-Shot examples and no persistent memory.

---

## 5. Tech Stack

| Area | Technology |
|---|---|
| Backend framework | FastAPI, Uvicorn |
| Data validation | Pydantic v2, pydantic-settings |
| LLM integration | LangChain Core, LangChain OpenAI, LangChain Google GenAI, LangChain Groq |
| Retrieval | Custom BM25 implementation over a JSON inverted index |
| BPMN processing | Python standard library `xml.etree.ElementTree` |
| Frontend | React 18, Vite, Tailwind CSS, PrismJS |
| HTTP client | httpx |
| Runtime | Python 3.11+, Node.js 18+ |

---

## 6. Repository Structure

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
│   │   │   │   ├── parser.py
│   │   │   │   └── diff_engine.py
│   │   │   ├── planner/
│   │   │   │   ├── prompts.py
│   │   │   │   └── orchestrator.py
│   │   │   ├── rag/
│   │   │   │   ├── indexer.py
│   │   │   │   ├── retriever.py
│   │   │   │   └── vectorstore.py
│   │   │   └── llm_service.py
│   │   └── main.py
│   ├── data/
│   │   └── rag_index.json
│   ├── samples/
│   │   ├── p2p_baseline.bpmn
│   │   ├── p2p_with_budget_approval.bpmn
│   │   ├── o2c_baseline.bpmn
│   │   └── o2c_with_credit_check.bpmn
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   └── src/
│       ├── components/
│       ├── services/
│       ├── types/
│       └── App.tsx
├── app/                      # legacy scaffold; canonical backend is backend/app
├── .env.example
└── README.md
```

---

## 7. Prerequisites

Before running the project, make sure you have:

- Python 3.11 or newer
- Node.js 18 or newer (only needed for the optional frontend)
- npm
- Git
- An API key for at least one supported LLM provider
- A local checkout of the **Simple-ERP** repository

By default, the backend looks for Simple-ERP in these locations:

- `../../Simple-ERP`
- `../Simple-ERP`
- `Simple-ERP`

For reliable behavior, set `SIMPLE_ERP_PATH` explicitly in `backend/.env`.

---

## 8. Configuration

Configuration is loaded from `backend/.env` using `pydantic-settings`. The file is gitignored and must not contain committed secrets.

Copy the example file:

```bash
cd backend
cp .env.example .env
```

### 8.1 Core Settings

| Variable | Required | Description | Example |
|---|---|---|---|
| `LLM_PROVIDER` | Yes | Active provider: `openrouter`, `openai`, `google`, `groq`, or `ollama` | `openrouter` |
| `LLM_MODEL` | Yes | Provider-specific model ID | `<your-model-id>` |
| `LLM_TEMPERATURE` | No | Sampling temperature | `0.2` |
| `LLM_MAX_TOKENS` | No | Maximum completion tokens | `16384` |
| `HOST` | No | API bind address | `0.0.0.0` |
| `PORT` | No | API port | `8000` |
| `ENVIRONMENT` | No | Environment label | `development` |
| `CORS_ORIGINS` | No | Allowed frontend origins | `["http://localhost:5173"]` |

### 8.2 Provider Settings

| Variable | Required When | Description |
|---|---|---|
| `OPENROUTER_API_KEY` | Using OpenRouter | OpenRouter API key |
| `OPENROUTER_BASE_URL` | Using OpenRouter | Default: `https://openrouter.ai/api/v1` |
| `OPENROUTER_REASONING_MAX_TOKENS` | Using OpenRouter reasoning models | Reasoning budget, e.g. `2048` |
| `OPENAI_API_KEY` | Using OpenAI | OpenAI API key |
| `GOOGLE_API_KEY` | Using Google Gemini | Google API key |
| `GROQ_API_KEY` | Using Groq | Groq API key |
| `GROQ_BASE_URL` | Using Groq | Default: `https://api.groq.com/openai/v1` |
| `OLLAMA_BASE_URL` | Using Ollama | Default: `http://localhost:11434` |

### 8.3 RAG Settings

| Variable | Required | Description |
|---|---|---|
| `SIMPLE_ERP_PATH` | Recommended | Absolute or relative path to the Simple-ERP checkout |
| `RAG_DATA_DIR` | No | Directory for `rag_index.json`; default `data` |

### 8.4 Example OpenRouter Configuration

```dotenv
LLM_PROVIDER="openrouter"
LLM_MODEL="<your-openrouter-model-id>"
LLM_TEMPERATURE=0.2
LLM_MAX_TOKENS=16384

OPENROUTER_API_KEY="<your-api-key>"
OPENROUTER_BASE_URL="https://openrouter.ai/api/v1"
OPENROUTER_REASONING_MAX_TOKENS=2048

SIMPLE_ERP_PATH="/absolute/path/to/Simple-ERP"
RAG_DATA_DIR="data"
```

---

## 9. Getting Started

### 9.1 Backend Setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env` and configure at least one provider API key and `SIMPLE_ERP_PATH`.

Start the API:

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Verify that the API is running:

```bash
curl http://localhost:8000/api/v1/health
curl http://localhost:8000/api/v1/llm/info
```

Interactive API documentation is available at:

- `http://localhost:8000/docs`
- `http://localhost:8000/redoc`

### 9.2 Build or Refresh the RAG Index

A prebuilt index is included at `backend/data/rag_index.json`. Re-index only when the Simple-ERP source changes or when you want to index a different checkout.

```bash
curl -X POST "http://localhost:8000/api/v1/rag/index"
```

To index a specific directory:

```bash
curl -X POST "http://localhost:8000/api/v1/rag/index?base_dir=/absolute/path/to/Simple-ERP"
```

Check index status:

```bash
curl http://localhost:8000/api/v1/rag/status
```

Indexing is synchronous and may take a few seconds depending on repository size.

### 9.3 Optional Frontend Setup

The repository includes a Vite/React client for manual API testing. It proxies `/api` requests to `http://localhost:8000`.

```bash
cd frontend
npm install
npm run dev
```

The development server runs at `http://localhost:5173`.

---

## 10. API Reference

All endpoints are prefixed with `/api/v1`.

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Service health check |
| `GET` | `/llm/info` | Current provider, model, and key status |
| `POST` | `/llm/test` | Test an LLM prompt |
| `POST` | `/bpmn/parse` | Parse BPMN XML into a structured model |
| `POST` | `/bpmn/diff` | Compute a delta from two BPMN XML strings |
| `POST` | `/bpmn/diff-files` | Compute a delta from uploaded BPMN files |
| `GET` | `/bpmn/samples` | List bundled sample scenarios |
| `GET` | `/bpmn/samples/{sample_id}` | Retrieve a sample scenario (`p2p` or `o2c`) |
| `POST` | `/rag/index` | Index a codebase directory |
| `GET` | `/rag/status` | Get index statistics |
| `POST` | `/rag/search` | Search the RAG index |
| `POST` | `/plan/generate` | Generate a plan from BPMN XML strings |
| `POST` | `/plan/generate-from-files` | Generate a plan from uploaded BPMN files |

### 10.1 Plan Generation Request

`POST /api/v1/plan/generate`

```json
{
  "old_bpmn_xml": "<BPMN XML>",
  "new_bpmn_xml": "<BPMN XML>",
  "custom_instructions": "Focus on backward-compatible database changes.",
  "temperature": 0.2,
  "max_tokens": 16384
}
```

`custom_instructions`, `temperature`, and `max_tokens` are optional.

### 10.2 Plan Generation Response

```json
{
  "plan_markdown": "# Engineering Implementation Plan...",
  "delta_summary": {
    "added_nodes": 2,
    "modified_nodes": 2,
    "removed_nodes": 0,
    "added_flows": 3,
    "modified_flows": 1,
    "removed_flows": 0,
    "total_changes": 8
  },
  "retrieved_chunks_count": 7,
  "provider": "openrouter",
  "model": "<model-id>",
  "metadata": {
    "token_usage": {
      "prompt_tokens": 9835,
      "completion_tokens": 8739,
      "total_tokens": 18574,
      "cost": 0
    },
    "finish_reason": "stop"
  }
}
```

### 10.3 Example: Generate a Plan from Sample Files

Run this from the repository root while the backend is running:

```bash
curl -X POST "http://localhost:8000/api/v1/plan/generate-from-files" \
  -F "old_file=@backend/samples/p2p_baseline.bpmn" \
  -F "new_file=@backend/samples/p2p_with_budget_approval.bpmn"
```

### 10.4 Example: Compare Two BPMN Files

```bash
curl -X POST "http://localhost:8000/api/v1/bpmn/diff-files" \
  -F "old_file=@backend/samples/o2c_baseline.bpmn" \
  -F "new_file=@backend/samples/o2c_with_credit_check.bpmn"
```

### 10.5 Example: Search the RAG Index

```bash
curl -X POST "http://localhost:8000/api/v1/rag/search" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "maker checker purchase request approval",
    "layer": "backend",
    "top_k": 5
  }'
```

---

## 11. RAG Design

The current implementation uses **sparse lexical retrieval with BM25**. It does not use embeddings, a vector database, FAISS, or a reranker.

### 11.1 Retrieval Parameters

- BM25 parameters: `k1 = 1.5`, `b = 0.75`
- Default top-k per layer: `2`
- Metadata filters: `layer`, `domain`, `bpmn_ids`
- Score boost: `+50` when a BPMN ID matches, `+10` when the domain matches
- CSS search query adds the terms `status badge button alert color`

### 11.2 Index Snapshot

| Layer | Chunks | Main Sources |
|---|---:|---|
| `docs` | 172 | `docs/*.md` |
| `backend` | 86 | Go files in `backend/internal`, SQL migrations |
| `frontend` | 29 | TS/TSX files in selected frontend directories |
| `css` | 21 | CSS files under `frontend/` |
| **Total** | **308** | **101 source files** |

Domain distribution:

- `general`: 174
- `auth`: 34
- `purchasing`: 27
- `sales`: 22
- `inventory`: 14
- `finance`: 6
- `masterdata`: 7
- `reporting`: 3
- `styling`: 21

### 11.3 Exclusions

The indexer does not include:

- test files
- `node_modules`
- `.next`
- e2e directories
- `api/openapi.yaml`
- BPMN sample files
- config or environment files
- runtime database contents
- git history

### 11.4 Observation from Sample Runs

For the P2P and O2C scenarios, retrieval returned:

- 7 chunks total
- 5 unique sources
- 4 documentation chunks
- 2 CSS chunks
- 1 backend chunk
- 0 frontend chunks
- 2 duplicate documentation chunks

This is a known retrieval-quality limitation. The current BM25 setup is useful as a baseline, but it needs hybrid retrieval and deduplication before being treated as production-grade grounding.

---

## 12. LLM Providers

The LLM layer is implemented as a factory in `backend/app/core/llm.py`.

| Provider | Client | Notes |
|---|---|---|
| OpenRouter | `ChatOpenAI` with a custom base URL | Supports OpenAI-compatible models and returns usage/cost metadata |
| OpenAI | `ChatOpenAI` | Uses `OPENAI_API_KEY` |
| Google Gemini | `ChatGoogleGenerativeAI` | Includes a fallback chain for certain Gemini models |
| Groq | `ChatGroq`, with an OpenAI-compatible fallback | Uses `GROQ_API_KEY` |
| Ollama | `ChatOllama` or OpenAI-compatible endpoint | Local models through `OLLAMA_BASE_URL` |

Provider selection is controlled by `LLM_PROVIDER`. There is no native DeepSeek SDK in the repository; DeepSeek models can be used through OpenRouter if available in the account.

The OpenRouter path also sends:

- `HTTP-Referer: http://localhost:5173`
- `X-Title: ERP Agentic Planner`
- an optional reasoning budget via `OPENROUTER_REASONING_MAX_TOKENS`

---

## 13. Validation Snapshot

The following numbers come from two manual end-to-end runs on the bundled P2P and O2C samples. They are **preliminary**, use a small sample size (`n = 2`), and are not a formal benchmark.

| Metric | P2P | O2C | Average |
|---|---:|---:|---:|
| Task completion | 1/1 | 1/1 | 2/2 |
| Required plan sections | 6/6 | 6/6 | 100% |
| Delta traceability | 7/8 (88%) | 9/9 (100%) | 94% |
| Existing path references | 2/13 (15%) | 3/11 (27%) | 21% |
| Output size | 24,735 chars | 29,828 chars | ±27,282 chars |
| Prompt tokens | 9,835 | 9,816 | 9,826 |
| Completion tokens | 8,739 | 10,660 | 9,700 |
| Total tokens | 18,574 | 20,476 | 19,525 |
| Latency | 84.76 s | 150.18 s | 117.47 s |
| Cost | $0.00 | $0.00 | $0.00 |

Additional observations:

- BPMN diff latency: 1.4–1.8 ms.
- RAG retrieval latency: 0.4–0.5 ms.
- Manual RAG precision@7 estimate: 5/7 relevant chunks.
- Internal groundedness estimate: approximately 68%, with path-level grounding much weaker than constraint-level grounding.

The largest quality gap is path hallucination. In the P2P run, only 2 of 13 referenced paths existed; the model invented directories such as `application/command/` and files such as `domain/entity.go`.

---

## 14. Known Limitations

- **Not a multi-agent system yet.** The current flow is a single-shot orchestration pipeline.
- **No automated evaluation harness.** The repository does not include test suites, benchmarks, or CI quality gates.
- **Sparse retrieval only.** BM25 is used without embeddings, hybrid search, or a reranker.
- **Retrieval coverage is uneven.** Sample runs retrieved zero frontend chunks and included duplicate documentation chunks.
- **Path grounding is weak.** The model may invent files or directories even when the prompt forbids it.
- **No structured output schema.** Plans are free-form Markdown rather than validated JSON.
- **Long generation latency.** A plan can take 85–150 seconds with the current reasoning model.
- **No persistent memory or run history.** Each request is independent.
- **No authentication or rate limiting.** The API is intended for local development and research use.
- **Configuration drift.** The root scaffold, backend example, and local environment may point to different providers/models.
- **Legacy duplicate scaffold.** The root `app/` directory is an older scaffold; the canonical backend is `backend/app`.
- **Misleading class name.** `RAGVectorStore` is a BM25 inverted index, not a vector store.
- **Index status bug.** Loading the JSON index resets `last_indexed_at` to the current time.

---

## 15. Roadmap

1. **Planning Output Evaluation Module**  
   Add a benchmark-driven evaluation layer with deterministic validators for paths, symbols, migrations, status enums, SQL up/down, and CSS tokens. Track groundedness, path accuracy, delta traceability, latency, token usage, and cost, then integrate the checks into CI.

2. **Anti-Hallucination Prompt & Guardrails**  
   Require citation-first generation, return `INSUFFICIENT_CONTEXT` when evidence is missing, and separate observed facts from proposed changes. Add a pre-generation context check, a post-generation validator, and a bounded auto-repair loop.

3. **Three Agent Setups**  
   Implement single-agent, multi-agent, and multi-agent + RAG configurations in one codebase with a shared `AgentState`, tool registry, prompts, validator, and LangGraph runtime. The current pipeline will serve as the control baseline.

4. **Transparent Thinking & RAG Provenance UI**  
   Add an agent trace timeline and evidence panel showing retrieval events, chunk sources, BM25 scores, tool calls, handoffs, validations, and repairs. Use inline citation badges and provenance labels such as “Retrieved from RAG,” “Observed via tool,” and “Model inference.”

---

## 16. Troubleshooting

| Symptom | Likely Cause | Fix |
|---|---|---|
| `Target codebase directory not found` | `SIMPLE_ERP_PATH` is missing or wrong | Set an absolute path in `backend/.env` |
| `OPENROUTER_API_KEY is not set` | Provider key is missing | Add the key to `backend/.env` |
| LLM returns 0 characters | Reasoning tokens consumed the completion budget | Increase `LLM_MAX_TOKENS` or `OPENROUTER_REASONING_MAX_TOKENS` |
| HTTP 429 or 503 from provider | Rate limit or provider outage | Switch provider/model or retry later |
| `RAG index is empty` | Index has not been built | Call `POST /api/v1/rag/index` |
| `Invalid BPMN XML` | XML is malformed or not well-formed | Validate the BPMN file before uploading |
| CORS error in the browser | Frontend origin is not allowed | Add the origin to `CORS_ORIGINS` |
| Frontend cannot reach API | Backend is not running on port 8000 | Start Uvicorn on port 8000 and check the Vite proxy |
| Plan references non-existent files | Known grounding limitation | Treat the plan as a draft and validate paths before implementation |

---

## 17. Acknowledgements

- **Simple-ERP** is used as the indexed codebase and sample knowledge source.
- The backend is built with **FastAPI**, **Pydantic**, and **LangChain**.
- The optional client uses **React**, **Vite**, **Tailwind CSS**, and **PrismJS**.
- BPMN processing uses Python's standard-library XML parser.
