import os
import json
import math
import re
from typing import List, Dict, Optional, Set
from datetime import datetime

from app.schemas.rag import DocumentChunk, IndexStatusResponse


class RAGVectorStore:
    def __init__(self, storage_dir: str = "data"):
        self.storage_dir = storage_dir
        self.index_file = os.path.join(storage_dir, "rag_index.json")
        self.chunks: Dict[str, DocumentChunk] = {}
        self.bpmn_index: Dict[str, Set[str]] = {}
        self.layer_index: Dict[str, Set[str]] = {}
        self.domain_index: Dict[str, Set[str]] = {}
        self.doc_term_freqs: Dict[str, Dict[str, int]] = {}
        self.doc_lengths: Dict[str, int] = {}
        self.corpus_term_doc_count: Dict[str, int] = {}
        self.avg_doc_len: float = 0.0
        self.last_indexed_at: Optional[str] = None
        self.indexed_repo_path: Optional[str] = None

        if os.path.isfile(self.index_file):
            self.load()

    def _tokenize(self, text: str) -> List[str]:
        cleaned = re.sub(r"[^a-zA-Z0-9_\-\./]", " ", text.lower())
        tokens = [t.strip() for t in cleaned.split() if len(t.strip()) > 1]
        return tokens

    def add_chunks(
        self,
        chunks: List[DocumentChunk],
        repo_path: Optional[str] = None,
        persist: bool = True,
    ):
        self.chunks.clear()
        self.bpmn_index.clear()
        self.layer_index.clear()
        self.domain_index.clear()
        self.doc_term_freqs.clear()
        self.doc_lengths.clear()
        self.corpus_term_doc_count.clear()
        if repo_path is not None:
            self.indexed_repo_path = os.path.abspath(repo_path)

        total_tokens = 0
        for chunk in chunks:
            self.chunks[chunk.id] = chunk

            for bid in chunk.bpmn_ids:
                self.bpmn_index.setdefault(bid, set()).add(chunk.id)

            self.layer_index.setdefault(chunk.layer, set()).add(chunk.id)
            self.domain_index.setdefault(chunk.domain, set()).add(chunk.id)

            tokens = self._tokenize(chunk.content + " " + chunk.source_path + " " + chunk.domain)
            doc_len = len(tokens)
            self.doc_lengths[chunk.id] = doc_len
            total_tokens += doc_len

            tf: Dict[str, int] = {}
            for t in tokens:
                tf[t] = tf.get(t, 0) + 1
            self.doc_term_freqs[chunk.id] = tf

            for t in tf.keys():
                self.corpus_term_doc_count[t] = self.corpus_term_doc_count.get(t, 0) + 1

        self.avg_doc_len = (total_tokens / len(chunks)) if chunks else 0.0
        if persist:
            self.last_indexed_at = datetime.utcnow().isoformat() + "Z"
            self.save()

    def search(
        self,
        query: str,
        bpmn_ids: Optional[List[str]] = None,
        layer: Optional[str] = None,
        domain: Optional[str] = None,
        top_k: int = 10,
    ) -> List[DocumentChunk]:
        candidate_ids: Set[str] = set()

        if layer and layer in self.layer_index:
            candidate_ids = set(self.layer_index[layer])
        else:
            candidate_ids = set(self.chunks.keys())

        if domain and domain in self.domain_index and layer != "css":
            domain_candidates = self.domain_index[domain]
            general_candidates = self.domain_index.get("general", set())
            filtered = candidate_ids & (domain_candidates | general_candidates)
            if filtered:
                candidate_ids = filtered

        query_tokens = self._tokenize(query)
        if bpmn_ids:
            for bid in bpmn_ids:
                query_tokens.extend(self._tokenize(bid))

        scores: Dict[str, float] = {}
        k1 = 1.5
        b = 0.75
        N = max(len(self.chunks), 1)

        for cid in candidate_ids:
            chunk = self.chunks[cid]
            tf_map = self.doc_term_freqs.get(cid, {})
            doc_len = self.doc_lengths.get(cid, 1)

            bm25_score = 0.0
            for qt in query_tokens:
                if qt in tf_map:
                    f = tf_map[qt]
                    n_q = self.corpus_term_doc_count.get(qt, 1)
                    idf = math.log((N - n_q + 0.5) / (n_q + 0.5) + 1.0)
                    denom = f + k1 * (1.0 - b + b * (doc_len / max(self.avg_doc_len, 1.0)))
                    bm25_score += idf * ((f * (k1 + 1.0)) / max(denom, 0.001))

            if bpmn_ids and any(bid in chunk.bpmn_ids for bid in bpmn_ids):
                bm25_score += 50.0

            if domain and chunk.domain == domain:
                bm25_score += 10.0

            if bm25_score > 0:
                scores[cid] = bm25_score

        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]
        results: List[DocumentChunk] = []
        for cid, score in ranked:
            c = self.chunks[cid].model_copy()
            c.score = round(score, 4)
            results.append(c)

        return results

    def get_status(self) -> IndexStatusResponse:
        by_layer: Dict[str, int] = {}
        for l, ids in self.layer_index.items():
            by_layer[l] = len(ids)

        by_domain: Dict[str, int] = {}
        for d, ids in self.domain_index.items():
            by_domain[d] = len(ids)

        repo_name = (
            os.path.basename(self.indexed_repo_path)
            if self.indexed_repo_path
            else None
        )

        return IndexStatusResponse(
            is_indexed=len(self.chunks) > 0,
            total_chunks=len(self.chunks),
            by_layer=by_layer,
            by_domain=by_domain,
            last_indexed_at=self.last_indexed_at,
            repo_path=self.indexed_repo_path,
            repo_name=repo_name,
        )

    def save(self):
        os.makedirs(self.storage_dir, exist_ok=True)
        data = {
            "last_indexed_at": self.last_indexed_at,
            "indexed_repo_path": self.indexed_repo_path,
            "avg_doc_len": self.avg_doc_len,
            "chunks": [c.model_dump() for c in self.chunks.values()],
        }
        with open(self.index_file, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def load(self):
        try:
            with open(self.index_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            chunks = [DocumentChunk(**c) for c in data.get("chunks", [])]
            self.last_indexed_at = data.get("last_indexed_at")
            self.indexed_repo_path = data.get("indexed_repo_path")
            self.add_chunks(chunks, repo_path=self.indexed_repo_path, persist=False)
        except Exception:
            pass


rag_store = RAGVectorStore()

