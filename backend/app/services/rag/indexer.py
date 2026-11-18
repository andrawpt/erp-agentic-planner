import os
import re
import glob
from typing import List, Dict, Any, Optional
from app.schemas.rag import DocumentChunk


class CodebaseIndexer:
    DOMAIN_PREFIX_MAP = {
        "PUR": "purchasing",
        "SAL": "sales",
        "INV": "inventory",
        "FIN": "finance",
        "AUTH": "auth",
        "MDM": "masterdata",
        "RPT": "reporting",
        "AUD": "audit",
    }

    def __init__(self, base_dir: str):
        self.base_dir = os.path.abspath(base_dir)

    def extract_bpmn_ids(self, text: str) -> List[str]:
        pattern = r"\b(PUR|SAL|INV|FIN|AUTH|MDM|RPT|AUD)-[A-Z0-9]+-[0-9]{3}\b"
        matches = re.findall(pattern, text)
        full_matches = re.findall(r"\b(?:PUR|SAL|INV|FIN|AUTH|MDM|RPT|AUD)-[A-Z0-9]+-[0-9]{3}\b", text)
        return list(dict.fromkeys(full_matches))

    def infer_domain(self, path: str, content: str = "") -> str:
        lower_path = path.lower()
        for dom in ["purchasing", "sales", "inventory", "finance", "auth", "masterdata", "reporting", "audit"]:
            if f"/{dom}/" in lower_path or f"/{dom}." in lower_path or f"-{dom}." in lower_path or lower_path.startswith(dom):
                return dom

        combined = f"{lower_path} {content.lower()}"
        domain_keywords = [
            ("purchasing", ["purchase_request", "purchase_order", "goods_receipt", "purchasing", "p2p", "procure-to-pay"]),
            ("sales", ["sales_order", "deliveries", "delivery_lines", "order-to-cash", "o2c"]),
            ("inventory", ["inventory_adjustment", "stock_movement", "stock_balance"]),
            ("finance", ["supplier_invoice", "customer_invoice", "payment", "journal_entries", "accounts"]),
            ("auth", ["users", "sessions", "roles", "permissions", "password_reset", "activation_tokens"]),
            ("masterdata", ["products", "customers", "suppliers", "warehouses"]),
        ]
        for dom, keywords in domain_keywords:
            if any(kw in combined for kw in keywords):
                return dom

        bpmn_ids = self.extract_bpmn_ids(content)
        if bpmn_ids:
            prefix = bpmn_ids[0].split("-")[0]
            if prefix in self.DOMAIN_PREFIX_MAP:
                return self.DOMAIN_PREFIX_MAP[prefix]

        return "general"

    def index_all(self) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        chunks.extend(self.index_docs())
        chunks.extend(self.index_backend())
        chunks.extend(self.index_frontend())
        chunks.extend(self.index_css())
        return chunks

    def index_docs(self) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        docs_dir = os.path.join(self.base_dir, "docs")
        if not os.path.isdir(docs_dir):
            return chunks

        for file_path in glob.glob(os.path.join(docs_dir, "*.md")):
            filename = os.path.basename(file_path)
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    content = f.read()
            except Exception:
                continue

            if filename == "PROCESS-MAPPING.md":
                chunks.extend(self._parse_process_mapping(file_path, content))
            elif filename == "STATE-MACHINES.md":
                chunks.extend(self._split_markdown_sections(file_path, content, doc_type="state_machine"))
            elif filename == "API-CONTRACT.md":
                chunks.extend(self._split_markdown_sections(file_path, content, doc_type="api_contract"))
            elif filename == "ERD.md":
                chunks.extend(self._split_markdown_sections(file_path, content, doc_type="erd"))
            elif filename == "BUSINESS-RULES.md":
                chunks.extend(self._split_markdown_sections(file_path, content, doc_type="business_rule"))
            else:
                chunks.extend(self._split_markdown_sections(file_path, content, doc_type="specification"))

        return chunks

    def _parse_process_mapping(self, file_path: str, content: str) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        lines = content.split("\n")
        current_section = "General"

        for line in lines:
            line_str = line.strip()
            if line_str.startswith("## "):
                current_section = line_str.replace("## ", "").strip()
            elif line_str.startswith("|") and not line_str.startswith("|---") and not line_str.startswith("| BPMN ID"):
                cols = [c.strip() for c in line_str.split("|")[1:-1]]
                if len(cols) >= 8:
                    bpmn_id = cols[0]
                    domain = self.infer_domain(current_section, bpmn_id)
                    chunk_text = (
                        f"Process Section: {current_section}\n"
                        f"BPMN Task ID: {bpmn_id}\n"
                        f"Requirement: {cols[1]}\n"
                        f"Actor / Role: {cols[2]}\n"
                        f"UI Route / Action: {cols[3]}\n"
                        f"REST API Endpoint: {cols[4]}\n"
                        f"Go Use Case: {cols[5]}\n"
                        f"Database Operation: {cols[6]}\n"
                        f"State Transition: {cols[7]}\n"
                    )
                    if len(cols) > 8:
                        chunk_text += f"Automated Test: {cols[8]}\n"

                    chunk_id = f"doc:process_mapping:{bpmn_id}"
                    chunks.append(
                        DocumentChunk(
                            id=chunk_id,
                            content=chunk_text,
                            source_path=os.path.relpath(file_path, self.base_dir),
                            layer="docs",
                            type="process_mapping",
                            domain=domain,
                            bpmn_ids=[bpmn_id],
                            metadata={
                                "section": current_section,
                                "bpmn_id": bpmn_id,
                                "actor": cols[2],
                                "api": cols[4],
                                "use_case": cols[5],
                            },
                        )
                    )

        return chunks

    def _split_markdown_sections(self, file_path: str, content: str, doc_type: str) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        sections = re.split(r"\n(?=#{1,3}\s)", content)
        rel_path = os.path.relpath(file_path, self.base_dir)

        for idx, sec in enumerate(sections):
            sec_text = sec.strip()
            if not sec_text:
                continue

            first_line = sec_text.split("\n")[0]
            title = re.sub(r"^#{1,3}\s*", "", first_line).strip()
            bpmn_ids = self.extract_bpmn_ids(sec_text)
            domain = self.infer_domain(rel_path, sec_text)

            chunk_id = f"doc:{doc_type}:{idx}:{title[:30].replace(' ', '_').lower()}"
            chunks.append(
                DocumentChunk(
                    id=chunk_id,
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

    def index_backend(self) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        backend_dir = os.path.join(self.base_dir, "backend")
        if not os.path.isdir(backend_dir):
            return chunks

        migrations_dir = os.path.join(backend_dir, "migrations")
        if os.path.isdir(migrations_dir):
            for sql_file in sorted(glob.glob(os.path.join(migrations_dir, "*.sql"))):
                try:
                    with open(sql_file, "r", encoding="utf-8") as f:
                        sql_content = f.read()
                except Exception:
                    continue

                rel_path = os.path.relpath(sql_file, self.base_dir)
                sql_base = os.path.basename(sql_file)
                # Split on top-level CREATE/ALTER TABLE while keeping *_lines tables paired with their parent table
                table_blocks = re.split(r"(?i)(?=(?:CREATE|ALTER)\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+|IF\s+EXISTS\s+)?(?![a-zA-Z0-9_]+_lines\b))", sql_content)
                for b_idx, block in enumerate(table_blocks):
                    block_str = block.strip()
                    if not block_str:
                        continue

                    tbl_match = re.search(
                        r"(?i)(?:CREATE|ALTER)\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+|IF\s+EXISTS\s+)?([a-zA-Z0-9_]+)",
                        block_str,
                    )
                    tbl_name = tbl_match.group(1) if tbl_match else f"block_{b_idx}"
                    domain = self.infer_domain(tbl_name, block_str)
                    bpmn_ids = self.extract_bpmn_ids(block_str)

                    chunk_id = f"backend:migration:{sql_base}:{b_idx}:{tbl_name}"
                    chunks.append(
                        DocumentChunk(
                            id=chunk_id,
                            content=block_str,
                            source_path=rel_path,
                            layer="backend",
                            type="migration",
                            domain=domain,
                            bpmn_ids=bpmn_ids,
                            metadata={"table_name": tbl_name, "file": sql_base},
                        )
                    )

        internal_dir = os.path.join(backend_dir, "internal")
        if os.path.isdir(internal_dir):
            for go_file in glob.glob(os.path.join(internal_dir, "**/*.go"), recursive=True):
                if go_file.endswith("_test.go"):
                    continue

                try:
                    with open(go_file, "r", encoding="utf-8") as f:
                        go_content = f.read()
                except Exception:
                    continue

                rel_path = os.path.relpath(go_file, self.base_dir)
                domain = self.infer_domain(rel_path, go_content)
                bpmn_ids = self.extract_bpmn_ids(go_content)

                part_type = "service"
                if "/domain/" in rel_path:
                    part_type = "model"
                elif "/adapter/http/" in rel_path or "/handler" in rel_path:
                    part_type = "controller"
                elif "/adapter/postgres/" in rel_path or "/repository" in rel_path:
                    part_type = "model"

                file_base = os.path.basename(go_file).replace(".go", "")
                chunk_id = f"backend:{domain}:{part_type}:{file_base}"

                chunks.append(
                    DocumentChunk(
                        id=chunk_id,
                        content=go_content,
                        source_path=rel_path,
                        layer="backend",
                        type=part_type,
                        domain=domain,
                        bpmn_ids=bpmn_ids,
                        metadata={"file": file_base},
                    )
                )

        return chunks

    def index_frontend(self) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        frontend_dir = os.path.join(self.base_dir, "frontend")
        if not os.path.isdir(frontend_dir):
            return chunks

        scan_targets = [
            (os.path.join(frontend_dir, "features"), "component"),
            (os.path.join(frontend_dir, "components"), "component"),
            (os.path.join(frontend_dir, "app"), "page"),
            (os.path.join(frontend_dir, "lib"), "api_client"),
        ]

        for target_dir, default_type in scan_targets:
            if not os.path.isdir(target_dir):
                continue

            for ext in ("*.tsx", "*.ts"):
                for ts_file in glob.glob(os.path.join(target_dir, f"**/{ext}"), recursive=True):
                    if "node_modules" in ts_file or ".next" in ts_file or "tests" in ts_file or "e2e" in ts_file:
                        continue

                    try:
                        with open(ts_file, "r", encoding="utf-8") as f:
                            ts_content = f.read()
                    except Exception:
                        continue

                    rel_path = os.path.relpath(ts_file, self.base_dir)
                    domain = self.infer_domain(rel_path, ts_content)
                    bpmn_ids = self.extract_bpmn_ids(ts_content)

                    c_type = default_type
                    if ts_file.endswith("page.tsx"):
                        c_type = "page"
                    elif "panel" in ts_file or "form" in ts_file or "modal" in ts_file:
                        c_type = "component"

                    file_base = os.path.basename(ts_file).replace(".tsx", "").replace(".ts", "")
                    chunk_id = f"frontend:{domain}:{c_type}:{file_base}"

                    chunks.append(
                        DocumentChunk(
                            id=chunk_id,
                            content=ts_content,
                            source_path=rel_path,
                            layer="frontend",
                            type=c_type,
                            domain=domain,
                            bpmn_ids=bpmn_ids,
                            metadata={"file": file_base},
                        )
                    )

        return chunks

    def index_css(self) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        frontend_dir = os.path.join(self.base_dir, "frontend")
        if not os.path.isdir(frontend_dir):
            return chunks

        css_files = glob.glob(os.path.join(frontend_dir, "**/*.css"), recursive=True)
        for css_file in css_files:
            if "node_modules" in css_file or ".next" in css_file:
                continue

            try:
                with open(css_file, "r", encoding="utf-8") as f:
                    css_content = f.read()
            except Exception:
                continue

            rel_path = os.path.relpath(css_file, self.base_dir)
            filename = os.path.basename(css_file)

            sections = re.split(r"\n(?=/\*|\.[a-zA-Z0-9_-]+\s*\{)", css_content)
            for s_idx, sec in enumerate(sections):
                sec_str = sec.strip()
                if len(sec_str) < 10:
                    continue

                chunk_id = f"css:{filename}:{s_idx}"
                chunks.append(
                    DocumentChunk(
                        id=chunk_id,
                        content=sec_str,
                        source_path=rel_path,
                        layer="css",
                        type="theme" if "global" in filename else "utility",
                        domain="styling",
                        bpmn_ids=[],
                        metadata={"file": filename},
                    )
                )

        return chunks

