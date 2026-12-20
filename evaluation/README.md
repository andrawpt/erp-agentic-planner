# Evaluation & Benchmark Suite (L1–L3)

Toolkit evaluasi **weight-free** untuk mengukur kualitas *engineering plan* dan *RAG retrieval* dari `erp-agentic-planner` terhadap implementasi *ground truth* yang terverifikasi oleh *automated tests* (`go test` dan `vitest`/`tsc`) pada repositori target `Simple-Cuti`.

## Struktur Folder

```text
evaluation/
├── evaluate_plan.py          # Evaluator plan 3 skenario (Macro-F1, File Hallucination, Invariants, Patch Applicability)
├── evaluate_retrieval.py     # Evaluator RAG retrieval 2 skenario (MAP, Recall, Graded NDCG, MRR, Noise, Full-Visibility)
├── plan_to_template.py       # Parser deterministik Markdown plan -> manifest JSON
├── run_baselines.py          # Runner Single No-RAG & Single + RAG (L1)
├── run_multi_rag.py          # Runner Multi-Agent + RAG (L1)
├── run_case_benchmark.py     # Runner 3 skenario clean-baseline untuk L2 & L3
├── ground_truth/             # Schema ground truth, retrieval GT, index baseline bersih, dan BPMN pairs (L1-L3)
├── scenarios/                # Output plan (.md) & hasil evaluasi hybrid (.json) per skenario
│   ├── single_no_rag/
│   ├── single_rag/
│   └── multi_rag/
├── retrieval/                # Hasil evaluasi retrieval JSON untuk L1, L2, dan L3
└── meta/                     # Log latensi, model, revisi, dan inspected_files per run
```

## Cara Menjalankan

### 1. Evaluasi End-to-End Plan (`evaluate_plan.py`)
Mode **Hybrid Semantic** (`--llm-match`, `temperature=0` untuk pencocokan nama simbol/API 1-to-1, sementara file, database, dan invariants tetap 100% deterministik):
```bash
python3 evaluation/evaluate_plan.py \
  --ground-truth evaluation/ground_truth/agent_schema_verified.json \
  --plan evaluation/scenarios/multi_rag/planning_multi_agent.md \
  --rag-index backend/data/rag_index.json \
  --llm-match --format json
```

Untuk **L2** atau **L3**, arahkan `--rag-index` ke baseline bersih masing-masing (`evaluation/ground_truth/rag_index_l2_baseline.json` atau `rag_index_l3_baseline.json`).

### 2. Evaluasi RAG Retrieval (`evaluate_retrieval.py`)
Membandingkan `Single + RAG` (BM25) vs. `Multi-Agent + RAG` (+Codebase Researcher):
```bash
python3 evaluation/evaluate_retrieval.py \
  --rag-index evaluation/ground_truth/rag_index_l2_baseline.json \
  --ground-truth evaluation/ground_truth/retrieval_ground_truth_l2_notifications.json \
  --old-bpmn evaluation/ground_truth/bpmn_cases/l2-permintaan-cuti.bpmn \
  --new-bpmn evaluation/ground_truth/bpmn_cases/l2-permintaan-cuti-v2.bpmn \
  --format json
```
Tambahkan `--offline` jika hanya ingin mengevaluasi BM25 tanpa memanggil LLM untuk `Codebase Researcher`.

### 3. Menjalankan Benchmark Clean-Baseline L2 & L3
```bash
python3 evaluation/run_case_benchmark.py --case l2
python3 evaluation/run_case_benchmark.py --case l3
```

## Ringkasan Hasil Evaluasi (Clean Baselines, Hybrid Semantic)

| Kasus | Skenario | Macro-Avg F1 | File Halluc. Rate ($\downarrow$) | Invariants | Patch App. |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **L1** (Quota Deduction) | Single No-RAG | `0.2963` | `1.0000` (3/3) | `1/3` | `0.0000` |
| **L1** (Quota Deduction) | Single + RAG | `0.7403` | `0.0000` (0/8) | `2/3` | `0.0000` |
| **L1** (Quota Deduction) | Multi-Agent + RAG | `0.7688` | `0.0000` (0/9) | `2/3` | `0.0000` |
| **L2** (Notifications) | Single No-RAG | `0.2761` | `1.0000` (5/5) | `2/3` | `0.0000` |
| **L2** (Notifications) | Single + RAG | `0.3968` | `0.1429` (1/7) | `3/3` | `0.0000` |
| **L2** (Notifications) | Multi-Agent + RAG | `0.3047` | `0.0000` (0/3) | `1/3` | `0.0909` |
| **L3** (Quota Check) | Single No-RAG | `0.5185` | `1.0000` (6/6) | `3/3` | `0.0000` |
| **L3** (Quota Check) | Single + RAG | `0.5556` | `0.0000` | `3/3` | `0.0000` |
| **L3** (Quota Check) | Multi-Agent + RAG | `0.5556` | `0.0000` | `3/3` | `0.0000` |
