from typing import List, Dict, Optional, Any
from pydantic import BaseModel, Field


class BPMNNode(BaseModel):
    id: str
    name: str = ""
    type: str
    lane: Optional[str] = None
    incoming: List[str] = Field(default_factory=list)
    outgoing: List[str] = Field(default_factory=list)
    annotations: List[str] = Field(default_factory=list)
    attributes: Dict[str, Any] = Field(default_factory=dict)


class BPMNSequenceFlow(BaseModel):
    id: str
    name: Optional[str] = ""
    source_ref: str
    target_ref: str
    condition: Optional[str] = None


class BPMNMessageFlow(BaseModel):
    id: str
    name: Optional[str] = ""
    source_ref: str
    target_ref: str


class BPMNModel(BaseModel):
    id: str
    name: str = ""
    process_id: str = ""
    process_name: str = ""
    nodes: Dict[str, BPMNNode] = Field(default_factory=dict)
    sequence_flows: Dict[str, BPMNSequenceFlow] = Field(default_factory=dict)
    message_flows: Dict[str, BPMNMessageFlow] = Field(default_factory=dict)
    lanes: Dict[str, List[str]] = Field(default_factory=dict)
    annotations: Dict[str, str] = Field(default_factory=dict)


class NodeModification(BaseModel):
    id: str
    name: str
    type: str
    changed_fields: Dict[str, Dict[str, Any]]
    old_node: BPMNNode
    new_node: BPMNNode


class FlowModification(BaseModel):
    id: str
    name: Optional[str]
    changed_fields: Dict[str, Dict[str, Any]]
    old_flow: BPMNSequenceFlow
    new_flow: BPMNSequenceFlow


class BPMNDelta(BaseModel):
    added_nodes: List[BPMNNode] = Field(default_factory=list)
    modified_nodes: List[NodeModification] = Field(default_factory=list)
    removed_nodes: List[BPMNNode] = Field(default_factory=list)
    added_flows: List[BPMNSequenceFlow] = Field(default_factory=list)
    modified_flows: List[FlowModification] = Field(default_factory=list)
    removed_flows: List[BPMNSequenceFlow] = Field(default_factory=list)
    summary: Dict[str, int] = Field(default_factory=dict)


class BPMNChangeUnit(BaseModel):
    unit_id: str
    title: str
    change_type: str  # "ADDED" | "MODIFIED" | "REMOVED"
    primary_node_ids: List[str] = Field(default_factory=list)
    delta: BPMNDelta


class BPMNDiffRequest(BaseModel):
    old_bpmn_xml: str
    new_bpmn_xml: str
    old_label: Optional[str] = "Old BPMN"
    new_label: Optional[str] = "New BPMN"

