from typing import List, Optional
from app.schemas.bpmn import BPMNDelta
from app.schemas.rag import DocumentChunk, RetrievedContextResponse
from app.services.rag.vectorstore import rag_store, RAGVectorStore


class BPMNContextRetriever:
    # Optional fallback prefix hints for legacy ERP diagrams
    DOMAIN_PREFIX_MAP = {
        "PUR": "purchasing",
        "SAL": "sales",
        "INV": "inventory",
        "FIN": "finance",
        "AUTH": "auth",
        "MDM": "masterdata",
        "RPT": "reporting",
        "AUD": "audit",
        "LV": "leave",
        "CUTI": "leave",
    }

    def __init__(self, store: Optional[RAGVectorStore] = None):
        self.store = store or rag_store

    def _infer_primary_domain(self, bpmn_ids: List[str], search_terms: List[str]) -> Optional[str]:
        available_domains = set(self.store.domain_index.keys()) - {"general"}
        if not available_domains:
            return None

        # 1. Check direct match of BPMN IDs in indexed chunks
        domain_votes: dict = {}
        for bid in bpmn_ids:
            for cid in self.store.bpmn_index.get(bid, set()):
                dom = self.store.chunks[cid].domain
                if dom in available_domains:
                    domain_votes[dom] = domain_votes.get(dom, 0) + 3

        # 2. Check prefix hints only if that domain actually exists in the indexed repo
        for bid in bpmn_ids:
            prefix = bid.split("-")[0].upper()
            hinted = self.DOMAIN_PREFIX_MAP.get(prefix)
            if hinted and hinted in available_domains:
                domain_votes[hinted] = domain_votes.get(hinted, 0) + 2

        # 3. Match search terms directly against discovered repo domain names
        combined = " ".join(search_terms).lower()
        for dom in available_domains:
            if dom in combined:
                domain_votes[dom] = domain_votes.get(dom, 0) + 2

        if domain_votes:
            return max(domain_votes.items(), key=lambda x: x[1])[0]
        return None

    def retrieve_for_delta(self, delta: BPMNDelta, top_k_per_layer: int = 8) -> RetrievedContextResponse:
        bpmn_ids: List[str] = []
        search_terms: List[str] = []

        for node in delta.added_nodes + delta.removed_nodes:
            bpmn_ids.append(node.id)
            if node.name:
                search_terms.append(node.name)
            if node.lane:
                search_terms.append(node.lane)
            for ann in getattr(node, "annotations", []) or []:
                search_terms.append(ann)
            called = (node.attributes or {}).get("calledElement")
            if called:
                bpmn_ids.append(called)
                search_terms.append(called)

        for mod in delta.modified_nodes:
            bpmn_ids.append(mod.id)
            if mod.name:
                search_terms.append(mod.name)
            if mod.new_node.lane:
                search_terms.append(mod.new_node.lane)
            for ann in getattr(mod.new_node, "annotations", []) or []:
                search_terms.append(ann)
            called = (mod.new_node.attributes or {}).get("calledElement")
            if called:
                bpmn_ids.append(called)
                search_terms.append(called)

        for fl in delta.added_flows + delta.removed_flows:
            if fl.source_ref:
                bpmn_ids.append(fl.source_ref)
            if fl.target_ref:
                bpmn_ids.append(fl.target_ref)
            if fl.name:
                search_terms.append(fl.name)
            if fl.condition:
                search_terms.append(fl.condition)

        for fm in delta.modified_flows:
            if fm.name:
                search_terms.append(fm.name)
            if fm.new_flow.condition:
                search_terms.append(fm.new_flow.condition)

        primary_domain = self._infer_primary_domain(bpmn_ids, search_terms)
        query_str = " ".join(search_terms + ([primary_domain] if primary_domain else []))

        backend_chunks = self.store.search(
            query=query_str + " domain service store handler controller model migration table status transition",
            bpmn_ids=bpmn_ids,
            layer="backend",
            domain=primary_domain,
            top_k=max(top_k_per_layer, 10),
        )

        frontend_chunks = self.store.search(
            query=query_str + " component panel workspace page form status action api client types",
            bpmn_ids=bpmn_ids,
            layer="frontend",
            domain=primary_domain,
            top_k=max(top_k_per_layer, 8),
        )

        css_chunks = self.store.search(
            query=query_str + " status badge button form table",
            layer="css",
            top_k=4,
        )

        docs_chunks = self.store.search(
            query=query_str + " state machine business rule api contract bpmn trace",
            bpmn_ids=bpmn_ids,
            layer="docs",
            domain=primary_domain,
            top_k=max(top_k_per_layer, 6),
        )

        backend_text = self._format_chunks(backend_chunks, max_lines=300)
        frontend_text = self._format_chunks(frontend_chunks, max_lines=220)
        css_text = self._format_chunks(css_chunks, max_lines=60)
        docs_text = self._format_chunks(docs_chunks, max_lines=120)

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
