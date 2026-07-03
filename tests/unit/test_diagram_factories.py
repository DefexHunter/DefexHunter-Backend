import pytest


def test_parser_factory_lists_supported_formats_types_and_combinations():
    from app.modules.diagram_analysis.parsers.parser_factory import ParserFactory

    assert {"plantuml", "mermaid", "xmi"}.issubset(set(ParserFactory.supported_formats()))
    assert {"class", "sequence", "activity", "usecase"}.issubset(set(ParserFactory.supported_types()))
    assert ("class", "plantuml") in ParserFactory.supported_combinations()


def test_parser_factory_creates_supported_parser_case_insensitively():
    from app.modules.diagram_analysis.parsers.parser_factory import ParserFactory

    parser = ParserFactory.create_parser("CLASS", "MERMAID")

    assert parser.supports_diagram_type("class")


def test_parser_factory_rejects_unsupported_combination():
    from app.modules.diagram_analysis.parsers.parser_factory import ParserFactory

    with pytest.raises(ValueError, match="Unsupported combination"):
        ParserFactory.create_parser("deployment", "mermaid")


def test_validator_factory_creates_validators_for_known_type():
    from app.modules.diagram_analysis.validators.validator_factory import ValidatorFactory

    validators = ValidatorFactory.create_validators("usecase")

    assert validators
    assert all(hasattr(validator, "validate") for validator in validators)


def test_validator_factory_returns_empty_list_for_unknown_type():
    from app.modules.diagram_analysis.validators.validator_factory import ValidatorFactory

    assert ValidatorFactory.create_validators("unknown") == []
