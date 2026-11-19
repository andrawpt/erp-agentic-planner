from typing import List, Dict, Optional, Any
from pydantic import BaseModel, Field


class DocumentChunk(BaseModel):
    id: str
    content: str
    source_path: str
    layer: str
    type: str
    domain: str
    bpmn_ids: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    score: Optional[float] = None


class IndexStatusResponse(BaseModel):
    is_indexed: bool
    total_chunks: int
    by_layer: Dict[str, int] = Field(default_factory=dict)
    by_domain: Dict[str, int] = Field(default_factory=dict)
    last_indexed_at: Optional[str] = None
    repo_path: Optional[str] = None
    repo_name: Optional[str] = None


class IndexRepoRequest(BaseModel):
    repo_path: Optional[str] = None


class RepoBPMNFile(BaseModel):
    relative_path: str
    filename: str
    level: str = ""
    process_id: str = ""
    process_name: str = ""
    called_elements: List[str] = Field(default_factory=list)


class SearchRequest(BaseModel):
    query: str
    bpmn_ids: List[str] = Field(default_factory=list)
    layer: Optional[str] = None
    domain: Optional[str] = None
    top_k: int = 8


class RetrievedContextResponse(BaseModel):
    backend_context: str = ""
    frontend_context: str = ""
    css_context: str = ""
    docs_context: str = ""
    total_retrieved: int = 0
    chunks: List[DocumentChunk] = Field(default_factory=list)

