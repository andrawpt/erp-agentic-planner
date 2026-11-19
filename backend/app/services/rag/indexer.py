import os
import re
from typing import List, Set
from app.schemas.rag import DocumentChunk


class CodebaseIndexer:
    IGNORED_DIRS: Set[str] = {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "vendor",
        "dist",
        "build",
        "out",
        ".next",
        ".nuxt",
        "__pycache__",
        ".venv",
        "venv",
        "env",
        "target",
        "coverage",
        ".idea",
        ".vscode",
        "bin",
        "obj",
    }

    BACKEND_EXTS: Set[str] = {
        ".go", ".py", ".php", ".java", ".kt", ".rb", ".rs", ".cs", ".sql", ".prisma", ".graphql",
    }
    FRONTEND_EXTS: Set[str] = {
        ".tsx", ".jsx", ".vue", ".svelte", ".html",
    }
    JS_TS_EXTS: Set[str] = {".ts", ".js", ".mjs", ".cjs"}
    CSS_EXTS: Set[str] = {".css", ".scss", ".sass", ".less"}
    DOC_EXTS: Set[str] = {".md", ".txt", ".rst"}

    MAX_FILE_BYTES = 200_000  # 200 KB safety cap per source file

    def __init__(self, base_dir: str):
        self.base_dir = os.path.abspath(base_dir)

    def extract_bpmn_ids(self, text: str) -> List[str]:
        """Extract BPMN trace IDs generically (e.g., LV-001, PUR-PR-004, CUTI-L2-PERMINTAAN)."""
        patterns = [
            r"\b[A-Z]{2,12}(?:-[A-Z0-9]{1,12})*-\d{2,4}\b",
            r"\b[A-Z]{2,12}-L[0-3]-[A-Z0-9_]+\b",
        ]
        found: List[str] = []
        for pat in patterns:
            for m in re.findall(pat, text):
                if m not in found:
                    found.append(m)
        return found

    def infer_domain(self, rel_path: str, content: str = "") -> str:
        """Dynamically infer domain/module name from repository folder structure."""
        norm = rel_path.replace("\\", "/").lower()
        parts = [p for p in norm.split("/") if p]

        # Common modular path patterns across Go, TS/JS, Python, Laravel, Java, etc.
        anchor_dirs = {
            "internal", "modules", "features", "domains", "domain",
            "apps", "packages", "services", "controllers", "models", "pages",
        }
        skip_names = {
            "backend", "frontend", "src", "app", "lib", "api", "v1", "http",
            "adapter", "postgres", "repository", "application", "components",
            "utils", "helpers", "shared", "common", "config", "core", "migrations", "docs",
        }

        for idx, part in enumerate(parts[:-1]):
            if part in anchor_dirs and idx + 1 < len(parts) - 1:
                cand = parts[idx + 1]
                if cand not in skip_names and not cand.startswith("."):
                    return cand

        # Fallback: check parent folder name if meaningful
        if len(parts) >= 2:
            parent = parts[-2]
            if parent not in skip_names and not parent.startswith("."):
                return parent

        # Fallback: infer from filename stem for migrations / models
        stem = os.path.splitext(parts[-1])[0] if parts else ""
        stem_clean = re.sub(r"^\d+_", "", stem)
        if stem_clean and stem_clean not in skip_names and len(stem_clean) > 2:
            return stem_clean.split("_")[0]

        return "general"

    def _classify_layer(self, rel_path: str, ext: str) -> str:
        norm = rel_path.replace("\\", "/").lower()
        if ext in self.DOC_EXTS:
            return "docs"
        if ext in self.CSS_EXTS:
            return "css"
        if ext in self.FRONTEND_EXTS:
            return "frontend"
        if ext in self.BACKEND_EXTS:
            return "backend"
        if ext in self.JS_TS_EXTS:
            if any(seg in norm for seg in ("/backend/", "/server/", "/api/", "backend/", "server/")):
                return "backend"
            return "frontend"
        return ""

    def index_all(self) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        seen_ids: Set[str] = set()

        for root, dirs, files in os.walk(self.base_dir):
            dirs[:] = sorted(
                d for d in dirs
                if d not in self.IGNORED_DIRS and not d.startswith(".")
            )

            for filename in sorted(files):
                if filename.startswith("."):
                    continue
                # Skip test & lock files to keep RAG context high-signal
                lower_name = filename.lower()
                if (
                    lower_name.endswith("_test.go")
                    or lower_name.endswith(".test.ts")
                    or lower_name.endswith(".test.tsx")
                    or lower_name.endswith(".spec.ts")
                    or lower_name.endswith(".min.js")
                    or lower_name.endswith(".min.css")
                    or lower_name in ("package-lock.json", "yarn.lock", "pnpm-lock.yaml")
                ):
                    continue

                ext = os.path.splitext(lower_name)[1]
                file_path = os.path.join(root, filename)
                rel_path = os.path.relpath(file_path, self.base_dir).replace("\\", "/")

                layer = self._classify_layer(rel_path, ext)
                if not layer:
                    continue

                try:
                    if os.path.getsize(file_path) > self.MAX_FILE_BYTES:
                        continue
                    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                        content = f.read()
                except Exception:
                    continue

                if not content.strip():
                    continue

                if layer == "docs":
                    new_chunks = self._index_doc_file(rel_path, filename, content)
                elif ext == ".sql":
                    new_chunks = self._index_sql_file(rel_path, filename, content)
                else:
                    new_chunks = self._index_source_file(rel_path, filename, content, layer)

                for ch in new_chunks:
                    if ch.id in seen_ids:
                        ch.id = f"{ch.id}_{len(seen_ids)}"
                    seen_ids.add(ch.id)
                    chunks.append(ch)

        return chunks

    def _index_doc_file(self, rel_path: str, filename: str, content: str) -> List[DocumentChunk]:
        if filename == "PROCESS-MAPPING.md":
            return self._parse_process_mapping(rel_path, content)

        doc_type = "specification"
        upper = filename.upper()
        if "STATE" in upper:
            doc_type = "state_machine"
        elif "API" in upper:
            doc_type = "api_contract"
        elif "ERD" in upper or "SCHEMA" in upper:
            doc_type = "erd"
        elif "RULE" in upper:
            doc_type = "business_rule"
        elif "README" in upper:
            doc_type = "readme"

        return self._split_markdown_sections(rel_path, content, doc_type=doc_type)

    def _parse_process_mapping(self, rel_path: str, content: str) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        lines = content.split("\n")
        current_section = "General"

        for idx, line in enumerate(lines):
            line_str = line.strip()
            if line_str.startswith("## "):
                current_section = line_str.replace("## ", "").strip()
            elif line_str.startswith("|") and not line_str.startswith("|---") and not line_str.startswith("| BPMN ID"):
                cols = [c.strip() for c in line_str.split("|")[1:-1]]
                if len(cols) >= 5:
                    bpmn_id = cols[0]
                    domain = self.infer_domain(current_section, bpmn_id)
                    chunk_text = f"Process Section: {current_section}\nBPMN Task ID: {bpmn_id}\nRow: {' | '.join(cols[1:])}\n"
                    chunks.append(
                        DocumentChunk(
                            id=f"doc:process_mapping:{bpmn_id}:{idx}",
                            content=chunk_text,
                            source_path=rel_path,
                            layer="docs",
                            type="process_mapping",
                            domain=domain,
                            bpmn_ids=self.extract_bpmn_ids(chunk_text) or [bpmn_id],
                            metadata={"section": current_section},
                        )
                    )
        return chunks

    def _split_markdown_sections(self, rel_path: str, content: str, doc_type: str) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        sections = re.split(r"(?m)^(?=#{1,3}\s)", content)

        for idx, sec in enumerate(sections):
            sec_text = sec.strip()
            if not sec_text:
                continue

            first_line = sec_text.split("\n")[0]
            title = re.sub(r"^#{1,3}\s*", "", first_line).strip()
            bpmn_ids = self.extract_bpmn_ids(sec_text)
            domain = self.infer_domain(rel_path, sec_text)

            slug = re.sub(r"[^a-z0-9_]+", "_", title[:30].lower()).strip("_") or f"sec_{idx}"
            chunks.append(
                DocumentChunk(
                    id=f"doc:{doc_type}:{rel_path}:{idx}:{slug}",
                    content=sec_text,
                    source_path=rel_path,
                    layer="docs",
                    type=doc_type,
                    domain=domain,
                    bpmn_ids=bpmn_ids,
                    metadata={"title": title},
                )
            )
        return chunks

    def _index_sql_file(self, rel_path: str, filename: str, content: str) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        table_blocks = re.split(
            r"(?i)(?=(?:CREATE|ALTER)\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+|IF\s+EXISTS\s+)?(?![a-zA-Z0-9_]+_lines\b))",
            content,
        )
        for b_idx, block in enumerate(table_blocks):
            block_str = block.strip()
            if not block_str:
                continue
            tbl_match = re.search(
                r"(?i)(?:CREATE|ALTER)\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+|IF\s+EXISTS\s+)?([a-zA-Z0-9_]+)",
                block_str,
            )
            tbl_name = tbl_match.group(1) if tbl_match else f"block_{b_idx}"
            domain = self.infer_domain(rel_path, block_str)
            bpmn_ids = self.extract_bpmn_ids(block_str)

            chunks.append(
                DocumentChunk(
                    id=f"backend:migration:{rel_path}:{b_idx}:{tbl_name}",
                    content=block_str,
                    source_path=rel_path,
                    layer="backend",
                    type="migration",
                    domain=domain,
                    bpmn_ids=bpmn_ids,
                    metadata={"table_name": tbl_name, "file": filename},
                )
            )
        return chunks

    def _index_source_file(
        self, rel_path: str, filename: str, content: str, layer: str
    ) -> List[DocumentChunk]:
        domain = self.infer_domain(rel_path, content)
        bpmn_ids = self.extract_bpmn_ids(content)
        norm = rel_path.lower()

        part_type = "source"
        if layer == "css":
            part_type = "stylesheet"
        elif layer == "frontend":
            part_type = "component"
        elif any(k in norm for k in ("/domain/", "/model", "/entity", "schema.prisma")):
            part_type = "model"
        elif any(k in norm for k in ("/http/", "/handler", "/controller", "/route", "/endpoint")):
            part_type = "controller"
        elif any(k in norm for k in ("/postgres/", "/repo", "/store", "/dao")):
            part_type = "repository"
        elif any(k in norm for k in ("/service", "/application/", "/usecase")):
            part_type = "service"

        # If a source file is very large, split into line windows so BM25 retrieval stays crisp
        lines = content.split("\n")
        if len(lines) <= 300:
            return [
                DocumentChunk(
                    id=f"{layer}:{domain}:{rel_path}",
                    content=content,
                    source_path=rel_path,
                    layer=layer,
                    type=part_type,
                    domain=domain,
                    bpmn_ids=bpmn_ids,
                    metadata={"file": filename},
                )
            ]

        chunks: List[DocumentChunk] = []
        window = 220
        step = 180
        for idx, start in enumerate(range(0, len(lines), step)):
            part = "\n".join(lines[start : start + window])
            if not part.strip():
                continue
            chunks.append(
                DocumentChunk(
                    id=f"{layer}:{domain}:{rel_path}#p{idx}",
                    content=part,
                    source_path=rel_path,
                    layer=layer,
                    type=part_type,
                    domain=domain,
                    bpmn_ids=self.extract_bpmn_ids(part) or bpmn_ids,
                    metadata={"file": filename, "part": idx, "start_line": start + 1},
                )
            )
        return chunks
