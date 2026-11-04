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

    def retrieve_for_delta(self, delta: BPMNDelta, top_k_per_layer: int = 2) -> RetrievedContextResponse:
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

        for bid in bpmn_ids:
            prefix = bid.split("-")[0]
            if prefix in self.DOMAIN_PREFIX_MAP:
                dom = self.DOMAIN_PREFIX_MAP[prefix]
                if dom not in inferred_domains:
                    inferred_domains.append(dom)

        primary_domain = inferred_domains[0] if inferred_domains else None
        query_str = " ".join(search_terms)

        backend_chunks = self.store.search(
            query=query_str,
            bpmn_ids=bpmn_ids,
            layer="backend",
            domain=primary_domain,
            top_k=top_k_per_layer,
        )

        frontend_chunks = self.store.search(
            query=query_str,
            bpmn_ids=bpmn_ids,
            layer="frontend",
            domain=primary_domain,
            top_k=top_k_per_layer,
        )

        css_chunks = self.store.search(
            query=query_str + " status badge button alert color",
            layer="css",
            top_k=2,
        )

        docs_chunks = self.store.search(
            query=query_str,
            bpmn_ids=bpmn_ids,
            layer="docs",
            domain=primary_domain,
            top_k=top_k_per_layer,
        )

        backend_text = self._format_chunks(backend_chunks, max_lines=40)
        frontend_text = self._format_chunks(frontend_chunks, max_lines=40)
        css_text = self._format_chunks(css_chunks, max_lines=25)
        docs_text = self._format_chunks(docs_chunks, max_lines=40)

        all_chunks = backend_chunks + frontend_chunks + css_chunks + docs_chunks

        return RetrievedContextResponse(
            backend_context=backend_text,
            frontend_context=frontend_text,
            css_context=css_text,
            docs_context=docs_text,
            total_retrieved=len(all_chunks),
            chunks=all_chunks,
        )

    def _format_chunks(self, chunks: List[DocumentChunk], max_lines: int = 40) -> str:
        if not chunks:
            return "No specific codebase context retrieved."

        formatted: List[str] = []
        for idx, c in enumerate(chunks, 1):
            lines = c.content.strip().split("\n")
            if len(lines) > max_lines:
                content_preview = "\n".join(lines[:max_lines]) + f"\n... [{len(lines) - max_lines} more lines in {c.source_path}]"
            else:
                content_preview = c.content.strip()

            header = f"--- [Snippet {idx}] Source: {c.source_path} (Layer: {c.layer}, Type: {c.type}, Domain: {c.domain}) ---"
            formatted.append(f"{header}\n{content_preview}\n")
        return "\n".join(formatted)


retriever = BPMNContextRetriever()
