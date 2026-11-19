from typing import Dict, Any, List, Set
from app.schemas.bpmn import (
    BPMNModel,
    BPMNNode,
    BPMNSequenceFlow,
    BPMNDelta,
    BPMNChangeUnit,
    NodeModification,
    FlowModification,
)
from app.services.bpmn.parser import parse_bpmn

ACTIVITY_NODE_TYPES = {
    "task",
    "userTask",
    "serviceTask",
    "sendTask",
    "receiveTask",
    "manualTask",
    "businessRuleTask",
    "scriptTask",
    "callActivity",
    "subProcess",
}

GATEWAY_NODE_TYPES = {
    "exclusiveGateway",
    "parallelGateway",
    "inclusiveGateway",
    "eventBasedGateway",
    "complexGateway",
}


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
            if set(old_n.annotations) != set(new_n.annotations):
                changed["annotations"] = {"old": old_n.annotations, "new": new_n.annotations}
            if old_n.attributes.get("calledElement") != new_n.attributes.get("calledElement"):
                changed["calledElement"] = {
                    "old": old_n.attributes.get("calledElement"),
                    "new": new_n.attributes.get("calledElement"),
                }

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


def _is_semantic_node_change(mod: NodeModification) -> bool:
    semantic_keys = {"name", "type", "lane", "annotations", "calledElement"}
    return bool(semantic_keys & set(mod.changed_fields.keys()))


def _build_unit_delta(
    delta: BPMNDelta,
    node_ids: Set[str],
) -> BPMNDelta:
    added_nodes = [n for n in delta.added_nodes if n.id in node_ids]
    removed_nodes = [n for n in delta.removed_nodes if n.id in node_ids]
    modified_nodes = [m for m in delta.modified_nodes if m.id in node_ids]

    added_flows = [
        f for f in delta.added_flows
        if f.source_ref in node_ids or f.target_ref in node_ids
    ]
    removed_flows = [
        f for f in delta.removed_flows
        if f.source_ref in node_ids or f.target_ref in node_ids
    ]
    modified_flows = [
        fm for fm in delta.modified_flows
        if fm.new_flow.source_ref in node_ids
        or fm.new_flow.target_ref in node_ids
        or fm.old_flow.source_ref in node_ids
        or fm.old_flow.target_ref in node_ids
    ]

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


def split_delta_into_change_units(delta: BPMNDelta) -> List[BPMNChangeUnit]:
    """
    Split a BPMNDelta into focused per-feature Change Units:
    - 1 added/removed/semantically-modified activity -> 1 Change Unit (1 Plan)
    - N distinct changed activities -> N Change Units (N Plans)
    - Adjacent changed gateways/events and incident changed flows are attached to their activity unit.
    - If there are only gateway/flow changes (0 changed activities), return 1 combined unit.
    """
    if delta.summary.get("total_changes", 0) == 0:
        return []

    primary_entries: List[Dict[str, Any]] = []
    for n in delta.added_nodes:
        if n.type in ACTIVITY_NODE_TYPES:
            primary_entries.append({"id": n.id, "name": n.name or n.id, "change_type": "ADDED"})
    for n in delta.removed_nodes:
        if n.type in ACTIVITY_NODE_TYPES:
            primary_entries.append({"id": n.id, "name": n.name or n.id, "change_type": "REMOVED"})
    for m in delta.modified_nodes:
        if m.type in ACTIVITY_NODE_TYPES and _is_semantic_node_change(m):
            primary_entries.append({"id": m.id, "name": m.name or m.id, "change_type": "MODIFIED"})

    # If 0 or 1 primary activity changed, return a single unified change unit containing the full delta
    if len(primary_entries) <= 1:
        if len(primary_entries) == 1:
            p = primary_entries[0]
            title = f"{p['change_type'].title()} Activity: {p['name']}"
            ctype = p["change_type"]
            p_ids = [p["id"]]
        else:
            title = "Workflow Logic & Gateway/Flow Update"
            ctype = "MODIFIED"
            p_ids = (
                [n.id for n in delta.added_nodes]
                + [m.id for m in delta.modified_nodes]
                + [n.id for n in delta.removed_nodes]
            )
        return [
            BPMNChangeUnit(
                unit_id="PLAN-01",
                title=title,
                change_type=ctype,
                primary_node_ids=p_ids,
                delta=delta,
            )
        ]

    # Collect non-primary changed nodes (e.g., gateways/events added or modified alongside activities)
    primary_id_set = {p["id"] for p in primary_entries}
    helper_changed_ids: Set[str] = set()
    for n in delta.added_nodes + delta.removed_nodes:
        if n.id not in primary_id_set:
            helper_changed_ids.add(n.id)
    for m in delta.modified_nodes:
        if m.id not in primary_id_set:
            helper_changed_ids.add(m.id)

    # Build adjacency from all changed flows to attach nearby changed gateways/events to each primary activity
    adj: Dict[str, Set[str]] = {}
    all_changed_flows = (
        list(delta.added_flows)
        + list(delta.removed_flows)
        + [fm.new_flow for fm in delta.modified_flows]
        + [fm.old_flow for fm in delta.modified_flows]
    )
    for fl in all_changed_flows:
        if fl.source_ref and fl.target_ref:
            adj.setdefault(fl.source_ref, set()).add(fl.target_ref)
            adj.setdefault(fl.target_ref, set()).add(fl.source_ref)

    units: List[BPMNChangeUnit] = []
    for idx, p in enumerate(primary_entries, 1):
        pid = p["id"]
        unit_node_ids: Set[str] = {pid}

        # Attach directly adjacent helper changed nodes (e.g. XOR split/join gateway guarding this activity)
        for neighbor in adj.get(pid, set()):
            if neighbor in helper_changed_ids:
                unit_node_ids.add(neighbor)

        unit_delta = _build_unit_delta(delta, unit_node_ids)
        units.append(
            BPMNChangeUnit(
                unit_id=f"PLAN-{idx:02d}",
                title=f"{p['change_type'].title()} Activity: {p['name']}",
                change_type=p["change_type"],
                primary_node_ids=[pid],
                delta=unit_delta,
            )
        )

    return units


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
                "annotations": node.annotations,
                "called_element": node.attributes.get("calledElement"),
            }
            for node in delta.added_nodes
        ],
        "modified_nodes": [
            {
                "id": mod.id,
                "name": mod.name,
                "type": mod.type,
                "changed_fields": mod.changed_fields,
                "annotations": mod.new_node.annotations,
                "called_element": mod.new_node.attributes.get("calledElement"),
            }
            for mod in delta.modified_nodes
        ],
        "removed_nodes": [
            {
                "id": node.id,
                "name": node.name,
                "type": node.type,
                "lane": node.lane,
                "annotations": node.annotations,
                "called_element": node.attributes.get("calledElement"),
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

