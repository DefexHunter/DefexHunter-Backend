import pytest
from app.modules.diagram_analysis.parsers.puml.sequence_diagram_parser import SequenceDiagramParser
from app.modules.diagram_analysis.validators.sequence_diagram_validators.message_validator import MessageValidator
from app.modules.diagram_analysis.validators.sequence_diagram_validators.completeness_validator import CompletenessValidator
from app.modules.diagram_analysis.validators.sequence_diagram_validators.activation_validator import ActivationValidator

def test_puml_sequence_diagram_participant_whitespace():
    puml = """@startuml
participant Customer
participant WebApp
participant OrderService
participant PaymentService
database Database

Customer -> WebApp : submit cart
activate WebApp
WebApp -> OrderService : create order
activate OrderService
OrderService -> Database : save pending order
Database --> OrderService : order saved

OrderService -> PaymentService : authorize payment
activate PaymentService
PaymentService -> Database : store transaction
Database --> PaymentService : transaction stored
PaymentService --> OrderService : authorization result
deactivate PaymentService

alt payment approved
  OrderService -> Database : mark order paid
  OrderService --> WebApp : order confirmation
else payment rejected
  OrderService -> Database : mark order failed
  OrderService --> WebApp : payment error
end

loop each cart item
  OrderService -> Database : reserve inventory
  Database --> OrderService : reservation result
end

WebApp --> Customer : checkout response
deactivate OrderService
deactivate WebApp
@enduml"""

    parser = SequenceDiagramParser()
    diagram = parser.parse(puml)

    assert [p.name for p in diagram.participants] == ['Customer', 'WebApp', 'OrderService', 'PaymentService', 'Database']

    for msg in diagram.messages:
        assert not msg.from_participant.endswith(' '), f"Trailing space in from_participant: {repr(msg.from_participant)}"
        assert not msg.to_participant.endswith(' '), f"Trailing space in to_participant: {repr(msg.to_participant)}"

    msg_errors = MessageValidator().validate(diagram)
    assert len(msg_errors) == 0, f"Unexpected message errors: {msg_errors}"

    comp_errors = CompletenessValidator().validate(diagram)
    assert len(comp_errors) == 0, f"Unexpected completeness errors: {comp_errors}"

    act_errors = ActivationValidator().validate(diagram)
    assert len(act_errors) == 0, f"Unexpected activation errors: {act_errors}"
