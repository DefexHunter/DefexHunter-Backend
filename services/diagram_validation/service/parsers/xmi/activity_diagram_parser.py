# app/parsers/xmi/activity_diagram_parser.py

import xml.etree.ElementTree as ET
from typing import Optional
from services.diagram_validation.service.parsers.base_parser import AbstractDiagramParser
from services.diagram_validation.schemas.activity_diagram_schema import (
    ActivityDiagram, InitialNode, FinalNode, Action,
    DecisionNode, MergeNode, ForkNode, JoinNode, Flow,
    Partition
)


class XMIActivityDiagramParser(AbstractDiagramParser):
    """
    Parser for XMI-formatted UML Activity Diagrams
    
    Supports XMI exports from:
    - ArgoUML
    - Enterprise Architect
    - StarUML
    - Visual Paradigm
    - Other UML tools following OMG XMI standard
    """

    def __init__(self):
        self.nodes = []
        self.flows = []
        self.partitions = []
        self.namespaces = {}

    def parse(self, content: str) -> ActivityDiagram:
        """Parse XMI content and return ActivityDiagram object"""
        try:
            # Validate content is not empty
            if not content or not content.strip():
                raise ValueError("XMI content is empty")
            
            # Reset state for reuse
            self._reset()
            
            root = ET.fromstring(content)
            
            # Extract namespaces from root element
            self._extract_namespaces(root)

            # Parse different node types
            self._parse_initial_nodes(root)
            self._parse_final_nodes(root)
            self._parse_actions(root)
            self._parse_decision_nodes(root)
            self._parse_merge_nodes(root)
            self._parse_fork_nodes(root)
            self._parse_join_nodes(root)
            self._parse_flows(root)
            self._parse_partitions(root)

            return ActivityDiagram(
                name=self._extract_name(root),
                nodes=self.nodes,
                flows=self.flows,
                partitions=self.partitions
            )
        except ET.ParseError as e:
            raise ValueError(f"Failed to parse XMI activity diagram: Invalid XML format - {str(e)}")
        except Exception as e:
            import traceback
            traceback.print_exc()
            raise ValueError(f"Failed to parse XMI activity diagram: {str(e)}")

    def _reset(self):
        """Reset parser state for reuse"""
        self.nodes = []
        self.flows = []
        self.partitions = []
        self.namespaces = {}

    def _extract_namespaces(self, root: ET.Element):
        """Extract namespaces from root element for flexible parsing"""
        # Get namespaces from root tag
        for key, value in root.attrib.items():
            if 'xmlns' in key:
                prefix = key.split(':')[-1] if ':' in key else 'default'
                self.namespaces[prefix] = value

    def _get_element_type(self, elem: ET.Element) -> Optional[str]:
        """Get element type from xmi:type attribute, handling various namespace formats"""
        # Try common xmi:type attribute patterns
        for attr_name, attr_value in elem.attrib.items():
            if 'type' in attr_name.lower() and 'xmi' in attr_name.lower():
                # Extract type after colon (e.g., "uml:InitialNode" -> "InitialNode")
                return attr_value.split(':')[-1]
        
        # Fallback: check tag name
        tag = elem.tag
        if '}' in tag:
            return tag.split('}')[-1]
        return None

    def _get_element_id(self, elem: ET.Element) -> Optional[str]:
        """Get element ID from various possible attributes"""
        # Try xmi:id, id, xmi:uuid
        for attr_name in elem.attrib:
            if 'id' in attr_name.lower():
                return elem.get(attr_name)
        return None

    def _parse_initial_nodes(self, root):
        """Parse InitialNode elements"""
        # Iterate through all elements and check type
        for node in root.iter():
            elem_type = self._get_element_type(node)
            if elem_type == 'InitialNode':
                initial = InitialNode(
                    id=self._get_element_id(node),
                    label=node.get('name')
                )
                self.nodes.append(initial)

    def _parse_final_nodes(self, root):
        """Parse ActivityFinalNode and FlowFinalNode elements"""
        for node in root.iter():
            elem_type = self._get_element_type(node)
            
            # Activity final nodes
            if elem_type == 'ActivityFinalNode':
                final = FinalNode(
                    id=self._get_element_id(node),
                    label=node.get('name'),
                    is_flow_final=False
                )
                self.nodes.append(final)
            
            # Flow final nodes
            elif elem_type == 'FlowFinalNode':
                final = FinalNode(
                    id=self._get_element_id(node),
                    label=node.get('name'),
                    is_flow_final=True
                )
                self.nodes.append(final)

    def _parse_actions(self, root):
        """Parse Action/OpaqueAction elements"""
        for node in root.iter():
            elem_type = self._get_element_type(node)
            # Support both OpaqueAction and generic Action
            if elem_type in ['OpaqueAction', 'Action']:
                action = Action(
                    id=self._get_element_id(node),
                    label=node.get('name'),
                    description=node.get('name')
                )
                self.nodes.append(action)

    def _parse_decision_nodes(self, root):
        """Parse DecisionNode elements"""
        for node in root.iter():
            elem_type = self._get_element_type(node)
            if elem_type == 'DecisionNode':
                decision = DecisionNode(
                    id=self._get_element_id(node),
                    label=node.get('name')
                )
                self.nodes.append(decision)

    def _parse_merge_nodes(self, root):
        """Parse MergeNode elements"""
        for node in root.iter():
            elem_type = self._get_element_type(node)
            if elem_type == 'MergeNode':
                merge = MergeNode(
                    id=self._get_element_id(node),
                    label=node.get('name')
                )
                self.nodes.append(merge)

    def _parse_fork_nodes(self, root):
        """Parse ForkNode elements"""
        for node in root.iter():
            elem_type = self._get_element_type(node)
            if elem_type == 'ForkNode':
                fork = ForkNode(
                    id=self._get_element_id(node),
                    label=node.get('name')
                )
                self.nodes.append(fork)

    def _parse_join_nodes(self, root):
        """Parse JoinNode elements"""
        for node in root.iter():
            elem_type = self._get_element_type(node)
            if elem_type == 'JoinNode':
                join = JoinNode(
                    id=self._get_element_id(node),
                    label=node.get('name')
                )
                self.nodes.append(join)

    def _parse_flows(self, root):
        """Parse ControlFlow/ActivityEdge elements"""
        for edge in root.iter():
            elem_type = self._get_element_type(edge)
            # Support both ControlFlow and generic ActivityEdge
            if elem_type in ['ControlFlow', 'ActivityEdge']:
                flow = Flow(
                    from_node=edge.get('source'),
                    to_node=edge.get('target'),
                    guard=edge.get('guard'),
                    label=edge.get('name')
                )
                self.flows.append(flow)

    def _parse_partitions(self, root):
        """Parse ActivityPartition elements (swimlanes)"""
        for partition in root.iter():
            elem_type = self._get_element_type(partition)
            if elem_type == 'ActivityPartition':
                # Collect node references
                node_refs = []
                for node in partition.findall('.//node'):
                    idref = node.get('idref')
                    if idref:
                        node_refs.append(idref)
                
                part = Partition(
                    name=partition.get('name'),
                    nodes=node_refs
                )
                self.partitions.append(part)

    def _extract_name(self, root):
        """Extract diagram name from root element"""
        return root.get('name', 'activity_diagram')

    def supports_diagram_type(self, diagram_type: str) -> bool:
        """Check if parser supports given diagram type"""
        return diagram_type.lower() == "activity"

    def _preprocess(self, content: str) -> str:
        """Clean up XMI content if needed"""
        return content.strip()