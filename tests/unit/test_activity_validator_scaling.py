from app.modules.diagram_analysis.diagram_defs.activity_diagram_schema import (
    Action,
    ActivityDiagram,
    DecisionNode,
    FinalNode,
    Flow,
    InitialNode,
    MergeNode,
)
from app.modules.diagram_analysis.validators.activity_diagram_validators.cyclomatic_complexity_validator import (
    CyclomaticComplexityValidator,
)
from app.modules.diagram_analysis.validators.activity_diagram_validators.flow_validator import (
    FlowValidator,
)
from app.modules.diagram_analysis.validators.activity_diagram_validators.loop_detection_validator import (
    LoopDetectionValidator,
)
from app.modules.diagram_analysis.validators.activity_diagram_validators.performance_validator import (
    PerformanceValidator,
)


def _high_path_count_diagram(branches: int = 30) -> ActivityDiagram:
    """Build a small DAG with 2**branches distinct start-to-end paths."""
    nodes = [InitialNode(id="start")]
    flows = []
    previous = "start"

    for index in range(branches):
        decision_id = f"decision_{index}"
        left_id = f"left_{index}"
        right_id = f"right_{index}"
        merge_id = f"merge_{index}"
        nodes.extend(
            [
                DecisionNode(id=decision_id),
                Action(id=left_id),
                Action(id=right_id),
                MergeNode(id=merge_id),
            ]
        )
        flows.extend(
            [
                Flow(previous, decision_id),
                Flow(decision_id, left_id),
                Flow(decision_id, right_id),
                Flow(left_id, merge_id),
                Flow(right_id, merge_id),
            ]
        )
        previous = merge_id

    nodes.append(FinalNode(id="end"))
    flows.append(Flow(previous, "end"))
    return ActivityDiagram(name="branching", nodes=nodes, flows=flows)


def test_performance_validator_does_not_enumerate_all_execution_paths():
    violations = PerformanceValidator().validate(_high_path_count_diagram())

    assert any("more than 15 actions" in item["description"] for item in violations)


def test_cognitive_complexity_does_not_enumerate_all_execution_paths():
    violations = CyclomaticComplexityValidator().validate(
        _high_path_count_diagram()
    )

    assert any("Deep nesting" in item["description"] for item in violations)


def test_cycle_validators_do_not_enumerate_every_cycle():
    diagram = _high_path_count_diagram()
    diagram.flows.append(Flow("end", "start"))

    assert FlowValidator().validate(diagram)
    assert LoopDetectionValidator().validate(diagram)
