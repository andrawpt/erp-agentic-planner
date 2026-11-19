import xml.etree.ElementTree as ET
from typing import Dict, List, Optional
from app.schemas.bpmn import BPMNModel, BPMNNode, BPMNSequenceFlow, BPMNMessageFlow


class BPMNParser:
    NODE_TAGS = {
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
        "startEvent",
        "endEvent",
        "intermediateCatchEvent",
        "intermediateThrowEvent",
        "boundaryEvent",
        "exclusiveGateway",
        "parallelGateway",
        "inclusiveGateway",
        "eventBasedGateway",
        "complexGateway",
    }

    @staticmethod
    def _strip_ns(tag: str) -> str:
        if "}" in tag:
            return tag.split("}", 1)[1]
        return tag

    def parse(self, xml_content: str) -> BPMNModel:
        if not xml_content or not xml_content.strip():
            raise ValueError("BPMN XML content is empty")

        try:
            root = ET.fromstring(xml_content.strip())
        except ET.ParseError as e:
            raise ValueError(f"Invalid BPMN XML: {str(e)}") from e

        model_id = root.attrib.get("id", "definitions")
        model_name = root.attrib.get("name", "")
        process_id = ""
        process_name = ""

        node_to_lane: Dict[str, str] = {}
        lanes_map: Dict[str, List[str]] = {}
        annotations_map: Dict[str, str] = {}
        associations: List[tuple] = []

        for elem in root.iter():
            tag = self._strip_ns(elem.tag)
            if tag == "process" and not process_id:
                process_id = elem.attrib.get("id", "")
                process_name = elem.attrib.get("name", "")
            elif tag == "lane":
                lane_name = elem.attrib.get("name") or elem.attrib.get("id", "Unknown Lane")
                lanes_map.setdefault(lane_name, [])
                for child in elem:
                    child_tag = self._strip_ns(child.tag)
                    if child_tag == "flowNodeRef":
                        ref_id = (child.text or "").strip()
                        if ref_id:
                            node_to_lane[ref_id] = lane_name
                            lanes_map[lane_name].append(ref_id)
            elif tag == "textAnnotation":
                ann_id = elem.attrib.get("id", "")
                ann_text = ""
                for child in elem:
                    if self._strip_ns(child.tag) == "text" and child.text:
                        ann_text = child.text.strip()
                if ann_id and ann_text:
                    annotations_map[ann_id] = ann_text
            elif tag == "association":
                src = elem.attrib.get("sourceRef", "")
                tgt = elem.attrib.get("targetRef", "")
                if src and tgt:
                    associations.append((src, tgt))

        if process_id:
            model_id = process_id
        if process_name and not model_name:
            model_name = process_name

        nodes: Dict[str, BPMNNode] = {}
        sequence_flows: Dict[str, BPMNSequenceFlow] = {}
        message_flows: Dict[str, BPMNMessageFlow] = {}

        for elem in root.iter():
            tag = self._strip_ns(elem.tag)

            if tag == "sequenceFlow":
                flow_id = elem.attrib.get("id", "")
                if flow_id:
                    cond_text = None
                    for child in elem:
                        if self._strip_ns(child.tag) == "conditionExpression":
                            cond_text = (child.text or "").strip()

                    sequence_flows[flow_id] = BPMNSequenceFlow(
                        id=flow_id,
                        name=elem.attrib.get("name", ""),
                        source_ref=elem.attrib.get("sourceRef", ""),
                        target_ref=elem.attrib.get("targetRef", ""),
                        condition=cond_text,
                    )

            elif tag == "messageFlow":
                flow_id = elem.attrib.get("id", "")
                if flow_id:
                    message_flows[flow_id] = BPMNMessageFlow(
                        id=flow_id,
                        name=elem.attrib.get("name", ""),
                        source_ref=elem.attrib.get("sourceRef", ""),
                        target_ref=elem.attrib.get("targetRef", ""),
                    )

            elif tag in self.NODE_TAGS:
                node_id = elem.attrib.get("id", "")
                if not node_id:
                    continue

                incoming = []
                outgoing = []
                for child in elem:
                    child_tag = self._strip_ns(child.tag)
                    if child_tag == "incoming" and child.text:
                        incoming.append(child.text.strip())
                    elif child_tag == "outgoing" and child.text:
                        outgoing.append(child.text.strip())

                attrs = {k: v for k, v in elem.attrib.items() if k not in ("id", "name")}

                nodes[node_id] = BPMNNode(
                    id=node_id,
                    name=elem.attrib.get("name", ""),
                    type=tag,
                    lane=node_to_lane.get(node_id),
                    incoming=incoming,
                    outgoing=outgoing,
                    attributes=attrs,
                )

        for flow in sequence_flows.values():
            if flow.source_ref in nodes and flow.id not in nodes[flow.source_ref].outgoing:
                nodes[flow.source_ref].outgoing.append(flow.id)
            if flow.target_ref in nodes and flow.id not in nodes[flow.target_ref].incoming:
                nodes[flow.target_ref].incoming.append(flow.id)

        # Attach text annotations (business rules) to their associated nodes
        for src, tgt in associations:
            if src in nodes and tgt in annotations_map:
                note = annotations_map[tgt]
                if note not in nodes[src].annotations:
                    nodes[src].annotations.append(note)
            elif tgt in nodes and src in annotations_map:
                note = annotations_map[src]
                if note not in nodes[tgt].annotations:
                    nodes[tgt].annotations.append(note)

        return BPMNModel(
            id=model_id,
            name=model_name,
            process_id=process_id,
            process_name=process_name,
            nodes=nodes,
            sequence_flows=sequence_flows,
            message_flows=message_flows,
            lanes=lanes_map,
            annotations=annotations_map,
        )


def parse_bpmn(xml_content: str) -> BPMNModel:
    return BPMNParser().parse(xml_content)

