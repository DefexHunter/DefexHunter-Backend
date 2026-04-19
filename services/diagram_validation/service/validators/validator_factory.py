from typing import List
from services.diagram_validation.service.validators.base_validator import AbstractValidator


class ValidatorFactory:
    """Factory to create validators for diagram types"""

    _BASE_PACKAGE = "services.diagram_validation.service.validators"

    _validator_sets = {
        'class': [
            #f'{_BASE_PACKAGE}.class_diagram_validators.naming_validator.NamingValidator',
            f'{_BASE_PACKAGE}.class_diagram_validators.structural_validator.StructuralValidator',
            f'{_BASE_PACKAGE}.class_diagram_validators.relationship_validator.RelationshipValidator',
            f'{_BASE_PACKAGE}.class_diagram_validators.semantic_validator.SemanticValidator',
            f'{_BASE_PACKAGE}.class_diagram_validators.completeness_validator.CompletenessValidator',
            f'{_BASE_PACKAGE}.class_diagram_validators.cohesion_coupling_validator.CohesionCouplingValidator',
        ],
        'sequence': [
            f'{_BASE_PACKAGE}.sequence_diagram_validators.message_validator.MessageValidator',
            f'{_BASE_PACKAGE}.sequence_diagram_validators.lifeline_validator.LifelineValidator',
            f'{_BASE_PACKAGE}.sequence_diagram_validators.timing_validator.TimingValidator',
            f'{_BASE_PACKAGE}.sequence_diagram_validators.completeness_validator.CompletenessValidator',
            f'{_BASE_PACKAGE}.sequence_diagram_validators.fragment_validator.FragmentValidator',
            f'{_BASE_PACKAGE}.sequence_diagram_validators.sequence_flow_validator.SequenceFlowValidator',
            f'{_BASE_PACKAGE}.sequence_diagram_validators.activation_validator.ActivationValidator',
        ],
        'activity': [
            f'{_BASE_PACKAGE}.activity_diagram_validators.flow_validator.FlowValidator',
            f'{_BASE_PACKAGE}.activity_diagram_validators.node_validator.NodeValidator',
            f'{_BASE_PACKAGE}.activity_diagram_validators.synchronization_validator.SynchronizationValidator',
            f'{_BASE_PACKAGE}.activity_diagram_validators.completeness_validator.CompletenessValidator',
            f'{_BASE_PACKAGE}.activity_diagram_validators.performance_validator.PerformanceValidator',
            f'{_BASE_PACKAGE}.activity_diagram_validators.loop_detection_validator.LoopDetectionValidator',
            f'{_BASE_PACKAGE}.activity_diagram_validators.guard_completeness_validator.GuardCompletenessValidator',
            f'{_BASE_PACKAGE}.activity_diagram_validators.exception_flow_validator.ExceptionFlowValidator',
            f'{_BASE_PACKAGE}.activity_diagram_validators.cyclomatic_complexity_validator.CyclomaticComplexityValidator',
        ],
        'usecase': [
            f'{_BASE_PACKAGE}.use_case_diagram_validators.actor_validator.ActorValidator',
            f'{_BASE_PACKAGE}.use_case_diagram_validators.use_case_validator.UseCaseValidator',
            f'{_BASE_PACKAGE}.use_case_diagram_validators.relationship_validator.RelationshipValidator',
            f'{_BASE_PACKAGE}.use_case_diagram_validators.completeness_validator.CompletenessValidator',
        ],
    }

    @classmethod
    def create_validators(cls, diagram_type: str) -> List[AbstractValidator]:
        validator_paths = cls._validator_sets.get(diagram_type.lower(), [])
        validators = []

        for path in validator_paths:
            module_path, class_name = path.rsplit('.', 1)
            module = __import__(module_path, fromlist=[class_name])
            validator_class = getattr(module, class_name)
            validators.append(validator_class())

        return validators