# Deterministic Planner Evaluation Toolkit

Toolkit ini mengukur kualitas hasil generate plan dari `erp-agentic-planner` secara **100% deterministik (tanpa LLM-as-a-judge)** dengan membandingkannya terhadap **Ground Truth** yang dihasilkan oleh **Frontier Agent** setelah benar-benar mengimplementasikan BPMN menjadi fitur nyata di repository target.

## Komponen

1. **`template_schema.json`** — Schema JSON kanonik yang dipakai bersama.
2. **`frontier_agent_prompt.md`** — Prompt siap pakai untuk diberikan ke Frontier Agent setiap kali mengimplementasikan BPMN menjadi fitur, agar selain menulis kode ia juga menghasilkan `ground_truth.json`.
3. **`plan_to_template.py`** — Converter deterministik yang mem-parsing output baku 10-section Markdown dari planner menjadi JSON kanonik yang identik.
4. **`evaluate_plan.py`** — Comparator & scorer deterministik (`0–100`) dengan metrik Precision, Recall, F1, dan cek invarian engineering (`single_transaction_atomic`, `new_entity_initialized`, `has_read_display_symmetry`).

## Cara Pakai

### 1. Buat Ground Truth dengan Frontier Agent
Kirim file BPMN + isi prompt dari `frontier_agent_prompt.md` ke Frontier Agent. Simpan JSON yang dihasilkan sebagai `ground_truth.json`.

### 2. (Opsional) Inspect Hasil Konversi Planner Markdown
```bash
python3 backend/evaluation/plan_to_template.py path/to/plan.md -o predicted.json
```

### 3. Jalankan Evaluasi Deterministik
Langsung dari file Markdown plan:
```bash
python3 backend/evaluation/evaluate_plan.py \
  --ground-truth path/to/ground_truth.json \
  --plan path/to/plan.md
```

Atau output JSON mentah untuk agregasi benchmark:
```bash
python3 backend/evaluation/evaluate_plan.py \
  --ground-truth path/to/ground_truth.json \
  --plan path/to/plan.md \
  --format json
```

### 4. Mode Hybrid Semantic (`--llm-match`)
Untuk mencocokkan perbedaan ejaan pada item yang penamaannya bebas (`api.endpoints`, `api.error_codes`, `code_symbols`) dengan LLM (`temperature=0`, membaca konfigurasi dari `backend/.env`), sambil tetap menjaga `plan_status`, `files_changed`, `database`, dan `invariants` 100% deterministik:
```bash
python3 backend/evaluation/evaluate_plan.py \
  --ground-truth backend/evaluation/agent_schema.json \
  --plan path/to/plan.md \
  --llm-match
```
