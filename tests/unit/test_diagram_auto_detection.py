import pytest

from app.modules.diagram_analysis.parsers.parser_factory import ParserFactory
from app.modules.diagram_analysis.service import DiagramTypeDetector, FormatDetector


@pytest.mark.parametrize(
    "header",
    [
        "useCaseDiagram",
        "usecaseDiagram",
        "UseCaseDiagram",
        "USECASEDIAGRAM",
        "usecase-diagram",
        "use-case-diagram",
        "use_case_diagram",
        "use case diagram",
        "Use_Case-Diagram",
    ],
)
def test_mermaid_usecase_header_variants_are_detected_and_parsed(header):
    content = f"""{header}
actor Customer
usecase SignIn
Customer --> SignIn
"""

    detected_format = FormatDetector.detect_format(content)
    detected_type = DiagramTypeDetector.detect_type(content, detected_format)
    diagram = ParserFactory.create_parser(detected_type, detected_format).parse(content)

    assert detected_format == "mermaid"
    assert detected_type == "usecase"
    assert len(diagram.actors) == 1
    assert len(diagram.use_cases) == 1
    assert len(diagram.relationships) == 1


def test_fenced_mermaid_usecase_is_auto_detected_and_parsed():
    content = """```mermaid
useCaseDiagram
actor Customer
usecase SignIn
Customer --> SignIn
```
"""

    detected_format = FormatDetector.detect_format(content)
    detected_type = DiagramTypeDetector.detect_type(content, detected_format)
    diagram = ParserFactory.create_parser(detected_type, detected_format).parse(content)

    assert detected_format == "mermaid"
    assert detected_type == "usecase"
    assert len(diagram.relationships) == 1
