import os
import re
from fastapi import APIRouter, HTTPException, Body, Query, status
from typing import Dict, Any, List, Optional

from app.core.config import settings
from app.schemas.rag import (
    IndexStatusResponse,
    IndexRepoRequest,
    RepoBPMNFile,
    SearchRequest,
)
from app.services.bpmn.parser import parse_bpmn
from app.services.rag.indexer import CodebaseIndexer
from app.services.rag.vectorstore import rag_store

router = APIRouter(prefix="/rag", tags=["rag"])


def resolve_local_repo_path(repo_path: Optional[str]) -> str:
    raw = (repo_path or "").strip()
    if not raw:
        raw = rag_store.indexed_repo_path or settings.SIMPLE_ERP_PATH

    expanded = os.path.expanduser(raw)
    if os.path.isabs(expanded) and os.path.isdir(expanded):
        return os.path.abspath(expanded)

    # Try relative to CWD, parent dir, and workspace grandparent (so "simple-cuti" works easily)
    candidates = [
        expanded,
        os.path.join("..", expanded),
        os.path.join("..", "..", expanded),
        os.path.join("..", "..", "..", expanded),
    ]
    for cand in candidates:
        abs_cand = os.path.abspath(cand)
        if os.path.isdir(abs_cand):
            return abs_cand

    return os.path.abspath(expanded)


def _detect_bpmn_level(rel_path: str) -> str:
    lower = rel_path.replace("\\", "/").lower()
    m = re.search(r"level[-_]?([0-3])", lower)
    if m:
        return f"L{m.group(1)}"
    m2 = re.search(r"/l([0-3])[-_]", "/" + lower)
    if m2:
        return f"L{m2.group(1)}"
    return ""


@router.post("/index", response_model=IndexStatusResponse)
async def trigger_index(
    base_dir: Optional[str] = Query(default=None),
    payload: Optional[IndexRepoRequest] = Body(default=None),
):
    requested_path = (payload.repo_path if payload and payload.repo_path else None) or base_dir
    resolved_path = resolve_local_repo_path(requested_path)
    if not os.path.isdir(resolved_path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Target codebase directory not found: {resolved_path}",
        )

    try:
        indexer = CodebaseIndexer(resolved_path)
        chunks = indexer.index_all()
        rag_store.add_chunks(chunks, repo_path=resolved_path, persist=True)
        return rag_store.get_status()
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Indexing failed: {str(e)}",
        )


@router.get("/status", response_model=IndexStatusResponse)
async def get_index_status():
    return rag_store.get_status()


@router.get("/bpmn-files", response_model=Dict[str, Any])
async def list_repo_bpmn_files(repo_path: Optional[str] = Query(default=None)):
    resolved_path = resolve_local_repo_path(repo_path)
    if not os.path.isdir(resolved_path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Target codebase directory not found: {resolved_path}",
        )

    files: List[RepoBPMNFile] = []
    ignored_dirs = CodebaseIndexer.IGNORED_DIRS

    for root, dirs, filenames in os.walk(resolved_path):
        dirs[:] = sorted(d for d in dirs if d not in ignored_dirs and not d.startswith("."))
        for fname in sorted(filenames):
            if not fname.lower().endswith(".bpmn"):
                continue
            full_path = os.path.join(root, fname)
            rel_path = os.path.relpath(full_path, resolved_path).replace("\\", "/")
            level = _detect_bpmn_level(rel_path)

            process_id = ""
            process_name = ""
            called_elements: List[str] = []
            try:
                with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                    xml_text = f.read()
                parsed = parse_bpmn(xml_text)
                process_id = parsed.process_id or parsed.id
                process_name = parsed.process_name or parsed.name
                for node in parsed.nodes.values():
                    ce = (node.attributes or {}).get("calledElement")
                    if ce and ce not in called_elements:
                        called_elements.append(ce)
            except Exception:
                pass

            files.append(
                RepoBPMNFile(
                    relative_path=rel_path,
                    filename=fname,
                    level=level,
                    process_id=process_id,
                    process_name=process_name,
                    called_elements=called_elements,
                )
            )

    files.sort(key=lambda item: (item.level or "Z", item.relative_path))
    return {
        "repo_path": resolved_path,
        "repo_name": os.path.basename(resolved_path),
        "total": len(files),
        "files": [f.model_dump() for f in files],
    }


@router.get("/bpmn-file", response_model=Dict[str, Any])
async def read_repo_bpmn_file(
    path: str = Query(..., description="Relative path to .bpmn file inside target repository"),
    repo_path: Optional[str] = Query(default=None),
):
    resolved_root = resolve_local_repo_path(repo_path)
    if not os.path.isdir(resolved_root):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Target codebase directory not found: {resolved_root}",
        )

    target_file = os.path.abspath(os.path.join(resolved_root, path))
    if os.path.commonpath([resolved_root, target_file]) != resolved_root:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid BPMN file path outside target repository",
        )

    if not os.path.isfile(target_file) or not target_file.lower().endswith(".bpmn"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"BPMN file not found: {path}",
        )

    try:
        with open(target_file, "r", encoding="utf-8") as f:
            xml_content = f.read()
        parsed = parse_bpmn(xml_content)
        rel_path = os.path.relpath(target_file, resolved_root).replace("\\", "/")
        return {
            "repo_path": resolved_root,
            "repo_name": os.path.basename(resolved_root),
            "relative_path": rel_path,
            "level": _detect_bpmn_level(rel_path),
            "process_id": parsed.process_id or parsed.id,
            "process_name": parsed.process_name or parsed.name,
            "xml_content": xml_content,
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read BPMN file: {str(e)}",
        )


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
