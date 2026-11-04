import os
from fastapi import APIRouter, HTTPException, status
from typing import Dict, Any

from app.core.config import settings
from app.schemas.rag import IndexStatusResponse, SearchRequest, RetrievedContextResponse
from app.services.rag.indexer import CodebaseIndexer
from app.services.rag.vectorstore import rag_store

router = APIRouter(prefix="/rag", tags=["rag"])


@router.post("/index", response_model=IndexStatusResponse)
async def trigger_index(base_dir: str = settings.SIMPLE_ERP_PATH):
    resolved_path = os.path.abspath(base_dir)
    if not os.path.isdir(resolved_path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Target codebase directory not found: {resolved_path}",
        )

    try:
        indexer = CodebaseIndexer(resolved_path)
        chunks = indexer.index_all()
        rag_store.add_chunks(chunks)
        return rag_store.get_status()
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Indexing failed: {str(e)}",
        )


@router.get("/status", response_model=IndexStatusResponse)
async def get_index_status():
    return rag_store.get_status()


@router.post("/search", response_model=Dict[str, Any])
async def search_index(request: SearchRequest):
    if not rag_store.chunks:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="RAG index is empty. Please call POST /api/v1/rag/index first.",
        )

    results = rag_store.search(
        query=request.query,
        bpmn_ids=request.bpmn_ids,
        layer=request.layer,
        domain=request.domain,
        top_k=request.top_k,
    )

    return {
        "query": request.query,
        "count": len(results),
        "results": [r.model_dump() for r in results],
    }

