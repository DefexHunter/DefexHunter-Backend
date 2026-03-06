from typing import List
from services.diagram_validation.service.validators.base_validator import AbstractValidator


class ValidatorFactory:
    """Factory to create validators for diagram types"""

    _validator_sets = {
        'class': [
            #'services.diagram_validation.validators.class_diagram_validators.naming_validator.NamingValidator',
            'services.diagram_validation.validators.class_diagram_validators.structural_validator.StructuralValidator',
            'services.diagram_validation.validators.class_diagram_validators.relationship_validator.RelationshipValidator',
            'services.diagram_validation.validators.class_diagram_validators.semantic_validator.SemanticValidator',
            'services.diagram_validation.validators.class_diagram_validators.completeness_validator.CompletenessValidator',
            'services.diagram_validation.validators.class_diagram_validators.cohesion_coupling_validator.CohesionCouplingValidator',
        ],
        'sequence': [
            'services.diagram_validation.validators.sequence_diagram_validators.message_validator.MessageValidator',
            'services.diagram_validation.validators.sequence_diagram_validators.lifeline_validator.LifelineValidator',
            'services.diagram_validation.validators.sequence_diagram_validators.timing_validator.TimingValidator',
            'services.diagram_validation.validators.sequence_diagram_validators.completeness_validator.CompletenessValidator',
            'services.diagram_validation.validators.sequence_diagram_validators.fragment_validator.FragmentValidator',
            'services.diagram_validation.validators.sequence_diagram_validators.sequence_flow_validator.SequenceFlowValidator',
            'services.diagram_validation.validators.sequence_diagram_validators.activation_validator.ActivationValidator',
        ],
        'activity': [
            'services.diagram_validation.validators.activity_diagram_validators.flow_validator.FlowValidator',
            'services.diagram_validation.validators.activity_diagram_validators.node_validator.NodeValidator',
            'services.diagram_validation.validators.activity_diagram_validators.synchronization_validator.SynchronizationValidator',
            'services.diagram_validation.validators.activity_diagram_validators.completeness_validator.CompletenessValidator',
            'services.diagram_validation.validators.activity_diagram_validators.performance_validator.PerformanceValidator',
            'services.diagram_validation.validators.activity_diagram_validators.loop_detection_validator.LoopDetectionValidator',
            'services.diagram_validation.validators.activity_diagram_validators.guard_completeness_validator.GuardCompletenessValidator',
            'services.diagram_validation.validators.activity_diagram_validators.exception_flow_validator.ExceptionFlowValidator',
            'services.diagram_validation.validators.activity_diagram_validators.cyclomatic_complexity_validator.CyclomaticComplexityValidator',
        ],
        'usecase': [
            'services.diagram_validation.validators.use_case_diagram_validators.actor_validator.ActorValidator',
            'services.diagram_validation.validators.use_case_diagram_validators.use_case_validator.UseCaseValidator',
            'services.diagram_validation.validators.use_case_diagram_validators.relationship_validator.RelationshipValidator',
            'services.diagram_validation.validators.use_case_diagram_validators.completeness_validator.CompletenessValidator',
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