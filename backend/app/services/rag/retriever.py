from typing import List, Optional
from app.schemas.bpmn import BPMNDelta
from app.schemas.rag import DocumentChunk, RetrievedContextResponse
from app.services.rag.vectorstore import rag_store, RAGVectorStore


class BPMNContextRetriever:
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

    def __init__(self, store: Optional[RAGVectorStore] = None):
        self.store = store or rag_store

    def retrieve_for_delta(self, delta: BPMNDelta, top_k_per_layer: int = 8) -> RetrievedContextResponse:
        bpmn_ids: List[str] = []
        search_terms: List[str] = []
        inferred_domains: List[str] = []

        for node in delta.added_nodes:
            bpmn_ids.append(node.id)
            search_terms.append(node.name)
            if node.lane:
                search_terms.append(node.lane)

        for mod in delta.modified_nodes:
            bpmn_ids.append(mod.id)
            search_terms.append(mod.name)

        for node in delta.removed_nodes:
            bpmn_ids.append(node.id)
            search_terms.append(node.name)

        for fl in delta.added_flows:
            if fl.source_ref:
                bpmn_ids.append(fl.source_ref)
            if fl.target_ref:
                bpmn_ids.append(fl.target_ref)
            if fl.condition:
                search_terms.append(fl.condition)

        for bid in bpmn_ids:
            prefix = bid.split("-")[0]
            if prefix in self.DOMAIN_PREFIX_MAP:
                dom = self.DOMAIN_PREFIX_MAP[prefix]
                if dom not in inferred_domains:
                    inferred_domains.append(dom)

        primary_domain = inferred_domains[0] if inferred_domains else None
        query_str = " ".join(search_terms + inferred_domains)

        backend_chunks = self.store.search(
            query=query_str + " domain service store handler migration table status transition",
            bpmn_ids=bpmn_ids,
            layer="backend",
            domain=primary_domain,
            top_k=max(top_k_per_layer, 8),
        )

        frontend_chunks = self.store.search(
            query=query_str + " panel workspace page status action",
            bpmn_ids=bpmn_ids,
            layer="frontend",
            domain=primary_domain,
            top_k=max(top_k_per_layer, 5),
        )

        css_chunks = self.store.search(
            query=query_str + " status-chip button operation-form data-table data-row positive negative",
            layer="css",
            top_k=4,
        )

        docs_chunks = self.store.search(
            query=query_str + " state machine business rule api contract",
            bpmn_ids=bpmn_ids,
            layer="docs",
            domain=primary_domain,
            top_k=max(top_k_per_layer, 6),
        )

        backend_text = self._format_chunks(backend_chunks, max_lines=250)
        frontend_text = self._format_chunks(frontend_chunks, max_lines=120)
        css_text = self._format_chunks(css_chunks, max_lines=60)
        docs_text = self._format_chunks(docs_chunks, max_lines=80)

        all_chunks = backend_chunks + frontend_chunks + css_chunks + docs_chunks

        return RetrievedContextResponse(
            backend_context=backend_text,
            frontend_context=frontend_text,
            css_context=css_text,
            docs_context=docs_text,
            total_retrieved=len(all_chunks),
            chunks=all_chunks,
        )

    def _format_chunks(self, chunks: List[DocumentChunk], max_lines: int = 120) -> str:
        if not chunks:
            return "No specific codebase context retrieved (Status: NOT FOUND)."

        formatted: List[str] = []
        for idx, c in enumerate(chunks, 1):
            lines = c.content.strip().split("\n")
            if len(lines) > max_lines:
                content_preview = (
                    "\n".join(lines[:max_lines])
                    + f"\n... [TRUNCATED: {len(lines) - max_lines} additional lines in {c.source_path} omitted; treat unshown lines as UNVERIFIED]"
                )
            else:
                content_preview = c.content.strip()

            header = f"--- [Snippet {idx}] Source: {c.source_path} (Layer: {c.layer}, Type: {c.type}, Domain: {c.domain}, Lines: {min(len(lines), max_lines)}/{len(lines)}) ---"
            formatted.append(f"{header}\n{content_preview}\n")
        return "\n".join(formatted)


retriever = BPMNContextRetriever()
