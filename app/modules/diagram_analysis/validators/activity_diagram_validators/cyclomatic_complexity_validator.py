from app.modules.diagram_analysis.validators.base_validator import AbstractValidator
from app.modules.diagram_analysis.diagram_defs.activity_diagram_schema import ActivityDiagram, NodeType
from typing import List, Dict
import networkx as nx


class CyclomaticComplexityValidator(AbstractValidator):
    """Validates cyclomatic complexity of activity diagrams"""

    def validate(self, diagram: ActivityDiagram) -> List[Dict]:
        self.reset()

        self._calculate_cyclomatic_complexity(diagram)
        self._check_cognitive_complexity(diagram)

        return self.violations

    def _calculate_cyclomatic_complexity(self, diagram: ActivityDiagram):
        """
        Calculate McCabe's Cyclomatic Complexity
        Formula: M = E - N + 2P
        where E = edges, N = nodes, P = connected components

        Simplified: M = Number of decision points + 1
        """
        decision_nodes = [n for n in diagram.nodes if n.node_type == NodeType.DECISION]

        # Basic cyclomatic complexity
        complexity = len(decision_nodes) + 1

        # Thresholds based on industry standards
        if complexity > 20:
            self._add_violation(
                severity='high',
                category='complexity',
                element='diagram',
                description=f"Very high cyclomatic complexity: {complexity}",
                suggestion="Complexity > 20 is considered very high risk. Break into sub-processes."
            )
        elif complexity > 10:
            self._add_violation(
                severity='medium',
                category='complexity',
                element='diagram',
                description=f"High cyclomatic complexity: {complexity}",
                suggestion="Complexity 11-20 is moderate-high risk. Consider refactoring."
            )
        elif complexity > 5:
            self._add_violation(
                severity='low',
                category='complexity',
                element='diagram',
                description=f"Moderate cyclomatic complexity: {complexity}",
                suggestion="Complexity 6-10 is acceptable but monitor growth."
            )

    def _check_cognitive_complexity(self, diagram: ActivityDiagram):
        """
        Check cognitive complexity (nesting and structural complexity)
        """
        # Count nested structures
        max_nesting = self._calculate_max_nesting_depth(diagram)

        if max_nesting > 4:
            self._add_violation(
                severity='high',
                category='complexity',
                element='diagram',
                description=f"Deep nesting detected: {max_nesting} levels",
                suggestion="Nesting > 4 levels significantly increases cognitive load. Refactor to reduce nesting."
            )
        elif max_nesting > 3:
            self._add_violation(
                severity='low',
                category='complexity',
                element='diagram',
                description=f"Moderate nesting: {max_nesting} levels",
                suggestion="Consider flattening nested structures for better readability."
            )

        # Check for multiple concurrent parallel flows
        fork_nodes = [n for n in diagram.nodes if n.node_type == NodeType.FORK]

        total_parallel_paths = 0
        for fork in fork_nodes:
            outgoing = diagram.get_outgoing_flows(fork.id)
            total_parallel_paths += len(outgoing)

        if total_parallel_paths > 5:
            self._add_violation(
                severity='medium',
                category='complexity',
                element='diagram',
                description=f"Many parallel paths: {total_parallel_paths} total branches",
                suggestion="Many concurrent paths increase cognitive complexity. Consider grouping related activities."
            )

    def _calculate_max_nesting_depth(self, diagram: ActivityDiagram) -> int:
        """Calculate structural depth without enumerating every simple path."""
        graph = nx.DiGraph()
        graph.add_nodes_from(node.id for node in diagram.nodes)
        graph.add_edges_from((flow.from_node, flow.to_node) for flow in diagram.flows)

        initial_ids = [
            node.id for node in diagram.nodes if node.node_type == NodeType.INITIAL
        ]
        if not initial_ids:
            return 0

        nesting_nodes = {
            node.id
            for node in diagram.nodes
            if node.node_type in [NodeType.DECISION, NodeType.FORK]
        }

        # Condensation collapses cycles into a DAG. Dynamic programming over
        # that DAG is linear in graph size instead of exponential in paths.
        condensed = nx.condensation(graph)
        component_by_node = condensed.graph['mapping']
        weights = {
            component: sum(node_id in nesting_nodes for node_id in data['members'])
            for component, data in condensed.nodes(data=True)
        }
        initial_components = {component_by_node[node_id] for node_id in initial_ids}
        depths = {component: -1 for component in condensed.nodes}
        for component in initial_components:
            depths[component] = weights[component]

        for component in nx.topological_sort(condensed):
            if depths[component] < 0:
                continue
            for successor in condensed.successors(component):
                depths[successor] = max(
                    depths[successor],
                    depths[component] + weights[successor],
                )

        return max(depths.values(), default=0)
