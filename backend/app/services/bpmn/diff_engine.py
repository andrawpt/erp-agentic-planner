from typing import Dict, Any, List
from app.schemas.bpmn import (
    BPMNModel,
    BPMNNode,
    BPMNSequenceFlow,
    BPMNDelta,
    NodeModification,
    FlowModification,
)
from app.services.bpmn.parser import parse_bpmn


class BPMNDiffEngine:
    def diff_models(self, old_model: BPMNModel, new_model: BPMNModel) -> BPMNDelta:
        added_nodes: List[BPMNNode] = []
        removed_nodes: List[BPMNNode] = []
        modified_nodes: List[NodeModification] = []

        old_node_ids = set(old_model.nodes.keys())
        new_node_ids = set(new_model.nodes.keys())

        for nid in new_node_ids - old_node_ids:
            added_nodes.append(new_model.nodes[nid])

        for nid in old_node_ids - new_node_ids:
            removed_nodes.append(old_model.nodes[nid])

        for nid in old_node_ids & new_node_ids:
            old_n = old_model.nodes[nid]
            new_n = new_model.nodes[nid]
            changed: Dict[str, Dict[str, Any]] = {}

            if old_n.name != new_n.name:
                changed["name"] = {"old": old_n.name, "new": new_n.name}
            if old_n.type != new_n.type:
                changed["type"] = {"old": old_n.type, "new": new_n.type}
            if old_n.lane != new_n.lane:
                changed["lane"] = {"old": old_n.lane, "new": new_n.lane}
            if set(old_n.incoming) != set(new_n.incoming):
                changed["incoming"] = {"old": old_n.incoming, "new": new_n.incoming}
            if set(old_n.outgoing) != set(new_n.outgoing):
                changed["outgoing"] = {"old": old_n.outgoing, "new": new_n.outgoing}

            if changed:
                modified_nodes.append(
                    NodeModification(
                        id=nid,
                        name=new_n.name or old_n.name,
                        type=new_n.type,
                        changed_fields=changed,
                        old_node=old_n,
                        new_node=new_n,
                    )
                )

        added_flows: List[BPMNSequenceFlow] = []
        removed_flows: List[BPMNSequenceFlow] = []
        modified_flows: List[FlowModification] = []

        old_flow_ids = set(old_model.sequence_flows.keys())
        new_flow_ids = set(new_model.sequence_flows.keys())

        for fid in new_flow_ids - old_flow_ids:
            added_flows.append(new_model.sequence_flows[fid])

        for fid in old_flow_ids - new_flow_ids:
            removed_flows.append(old_model.sequence_flows[fid])

        for fid in old_flow_ids & new_flow_ids:
            old_f = old_model.sequence_flows[fid]
            new_f = new_model.sequence_flows[fid]
            changed_f: Dict[str, Dict[str, Any]] = {}

            if old_f.source_ref != new_f.source_ref:
                changed_f["source_ref"] = {"old": old_f.source_ref, "new": new_f.source_ref}
            if old_f.target_ref != new_f.target_ref:
                changed_f["target_ref"] = {"old": old_f.target_ref, "new": new_f.target_ref}
            if old_f.name != new_f.name:
                changed_f["name"] = {"old": old_f.name, "new": new_f.name}
            if old_f.condition != new_f.condition:
                changed_f["condition"] = {"old": old_f.condition, "new": new_f.condition}

            if changed_f:
                modified_flows.append(
                    FlowModification(
                        id=fid,
                        name=new_f.name or old_f.name,
                        changed_fields=changed_f,
                        old_flow=old_f,
                        new_flow=new_f,
                    )
                )

        summary = {
            "added_nodes": len(added_nodes),
            "modified_nodes": len(modified_nodes),
            "removed_nodes": len(removed_nodes),
            "added_flows": len(added_flows),
            "modified_flows": len(modified_flows),
            "removed_flows": len(removed_flows),
            "total_changes": (
                len(added_nodes)
                + len(modified_nodes)
                + len(removed_nodes)
                + len(added_flows)
                + len(modified_flows)
                + len(removed_flows)
            ),
        }

        return BPMNDelta(
            added_nodes=added_nodes,
            modified_nodes=modified_nodes,
            removed_nodes=removed_nodes,
            added_flows=added_flows,
            modified_flows=modified_flows,
            removed_flows=removed_flows,
            summary=summary,
        )

    def diff_xml(self, old_xml: str, new_xml: str) -> BPMNDelta:
        old_model = parse_bpmn(old_xml)
        new_model = parse_bpmn(new_xml)
        return self.diff_models(old_model, new_model)


def diff_bpmn(old_xml: str, new_xml: str) -> BPMNDelta:
    return BPMNDiffEngine().diff_xml(old_xml, new_xml)


def delta_to_spec_format(delta: BPMNDelta) -> Dict[str, Any]:
    return {
        "added_nodes": [
            {
                "id": node.id,
                "name": node.name,
                "type": node.type,
                "lane": node.lane,
                "incoming": node.incoming,
                "outgoing": node.outgoing,
            }
            for node in delta.added_nodes
        ],
        "modified_nodes": [
            {
                "id": mod.id,
                "name": mod.name,
                "type": mod.type,
                "changed_fields": mod.changed_fields,
            }
            for mod in delta.modified_nodes
        ],
        "removed_nodes": [
            {
                "id": node.id,
                "name": node.name,
                "type": node.type,
                "lane": node.lane,
            }
            for node in delta.removed_nodes
        ],
        "added_flows": [
            {
                "id": flow.id,
                "name": flow.name,
                "source": flow.source_ref,
                "target": flow.target_ref,
                "condition": flow.condition,
            }
            for flow in delta.added_flows
        ],
        "modified_flows": [
            {
                "id": fmod.id,
                "name": fmod.name,
                "changed_fields": fmod.changed_fields,
            }
            for fmod in delta.modified_flows
        ],
        "removed_flows": [
            {
                "id": flow.id,
                "name": flow.name,
                "source": flow.source_ref,
                "target": flow.target_ref,
                "condition": flow.condition,
            }
            for flow in delta.removed_flows
        ],
        "summary": delta.summary,
    }

