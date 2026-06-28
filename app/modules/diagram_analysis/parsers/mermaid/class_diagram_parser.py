# app/parsers/mermaid/class_diagram_parser.py

from lark import Lark, Transformer, Token
from app.modules.diagram_analysis.diagram_defs.class_diagram_schema import (
    Diagram, Class, Attribute, Method, Relationship,
    Visibility, RelationshipType
)
from app.modules.diagram_analysis.parsers.base_parser import AbstractDiagramParser
import re

# Mermaid Class Diagram Grammar
MERMAID_CLASS_GRAMMAR = r"""
    start: statement*

    statement: diagram_directive
             | relationship_stmt
             | class_member_external
             | class_decl
             | class_stereotype

    diagram_directive: "classDiagram"

    class_decl: "class" NAME class_body?

    class_stereotype: "class" NAME class_body? stereotype

    stereotype: "<<interface>>" | "<<abstract>>" | "<<enumeration>>" | "<<service>>"

    class_body: "{" class_member_internal* "}"

    class_member_internal: stereotype                                       -> class_stereotype_internal
                         | visibility? NAME "(" param_list ")" return_type?  -> method
                         | visibility? NAME NAME                       -> attribute

    class_member_external: NAME ":" visibility? NAME "(" param_list ")" return_type? -> external_method
                         | NAME ":" visibility? NAME NAME                      -> external_attribute

    return_type: NAME generic_params?
    generic_params: "~" NAME ("," NAME)* "~"

    relationship_stmt: NAME arrow NAME label?

    // Define arrow as a terminal token
    arrow: ARROW_TOKEN

    ARROW_TOKEN: "<|--" | "--|>" | "*--" | "--*" | "o--" | "--o" 
               | "-->" | "<--" | "..>" | "<.." | "--"

    param_list: (param ("," param)*)?
    param: NAME (":" NAME)?

    visibility: VISIBILITY_TOKEN
    VISIBILITY_TOKEN: "+" | "-" | "#" | "~"

    label: ":" LABEL_TEXT
    LABEL_TEXT: /[^\n]+/

    NAME: /[A-Za-z_][A-Za-z0-9_]*/

    COMMENT: /%%[^\n]*/

    %import common.WS
    %ignore WS
    %ignore COMMENT
"""


class MermaidClassTransformer(Transformer):
    """Transform Mermaid syntax into Class Diagram objects"""

    def __init__(self):
        super().__init__()
        self.class_dict = {}
        self.relationships = []

    def reset(self):
        self.class_dict = {}
        self.relationships = []

    def start(self, items):
        return Diagram(
            name="mermaid_class_diagram",
            classes=list(self.class_dict.values()),
            relationships=self.relationships
        )

    def diagram_directive(self, items):
        return None

    def class_decl(self, items):
        """Parse: class ClassName { members }"""
        class_name = None
        members = []
        is_interface = False
        is_abstract = False

        for item in items:
            if isinstance(item, Token) and item.type == 'NAME':
                class_name = str(item)
                break

        # Check for stereotypes in members
        for item in items:
            if isinstance(item, str):
                if 'interface' in item:
                    is_interface = True
                elif 'abstract' in item:
                    is_abstract = True

        # Collect members
        for item in items:
            if isinstance(item, list):
                members.extend(item)
            elif isinstance(item, (Attribute, Method)):
                members.append(item)

        if class_name:
            self._ensure_class(class_name, is_interface=is_interface, is_abstract=is_abstract)
            for member in members:
                if isinstance(member, Attribute):
                    self.class_dict[class_name].attributes.append(member)
                elif isinstance(member, Method):
                    self.class_dict[class_name].methods.append(member)

        return None

    def class_stereotype_internal(self, items):
        """Handle stereotype inside class body (e.g., <<interface>>)"""
        # Return the stereotype type for the parent class to handle
        for item in items:
            if isinstance(item, str):
                return item
            elif isinstance(item, Token):
                return str(item)
        return None

    def class_stereotype(self, items):
        """Parse: class ClassName { members } <<interface>>"""
        class_name = None
        members = []
        is_interface = False
        is_abstract = False

        for item in items:
            if isinstance(item, Token):
                if item.type == 'NAME':
                    class_name = str(item)
                elif item.type == 'stereotype':
                    stereotype_value = str(item)
                    if 'interface' in stereotype_value:
                        is_interface = True
                    elif 'abstract' in stereotype_value:
                        is_abstract = True
            elif isinstance(item, str):
                if 'interface' in item:
                    is_interface = True
                elif 'abstract' in item:
                    is_abstract = True
            elif isinstance(item, list):
                members.extend(item)
            elif isinstance(item, (Attribute, Method)):
                members.append(item)

        if class_name:
            self._ensure_class(class_name, is_interface=is_interface, is_abstract=is_abstract)
            for member in members:
                if isinstance(member, Attribute):
                    self.class_dict[class_name].attributes.append(member)
                elif isinstance(member, Method):
                    self.class_dict[class_name].methods.append(member)

        return None

    def stereotype(self, items):
        """Extract stereotype"""
        if items:
            return str(items[0])
        return None

    def class_body(self, items):
        return [item for item in items if item is not None]

    def visibility(self, items):
        """Extract visibility token"""
        if items and isinstance(items[0], Token):
            return str(items[0])
        return None

    def attribute(self, items):
        """Parse: [+/-/#/~] type name"""
        visibility = Visibility.PUBLIC
        names = []

        for item in items:
            if isinstance(item, str) and item in ['+', '-', '#', '~']:
                visibility = self._str_to_visibility(item)
            elif isinstance(item, Token) and item.type == 'NAME':
                names.append(str(item))

        type_name = names[0] if len(names) > 0 else "unknown"
        attr_name = names[1] if len(names) > 1 else "unknown"

        return Attribute(name=attr_name, type=type_name, visibility=visibility)

    def method(self, items):
        """Parse: [+/-/#/~] name(params) returnType"""
        visibility = Visibility.PUBLIC
        method_name = "unknown"
        return_type = "void"
        params = []

        for item in items:
            if isinstance(item, str) and item in ['+', '-', '#', '~']:
                visibility = self._str_to_visibility(item)
            elif isinstance(item, Token) and item.type == 'NAME':
                method_name = str(item)
            elif isinstance(item, list):
                params = item
            elif isinstance(item, dict) and 'return_type' in item:
                return_type = item['return_type']

        return Method(
            name=method_name,
            parameters=params,
            return_type=return_type,
            visibility=visibility
        )

    def external_attribute(self, items):
        """Parse: ClassName : [+/-/#/~] type name"""
        class_name = None
        visibility = Visibility.PUBLIC
        names = []

        for item in items:
            if isinstance(item, str) and item in ['+', '-', '#', '~']:
                visibility = self._str_to_visibility(item)
            elif isinstance(item, Token) and item.type == 'NAME':
                names.append(str(item))

        if len(names) >= 3:
            class_name = names[0]
            type_name = names[1]
            attr_name = names[2]
        elif len(names) >= 2:
            class_name = names[0]
            attr_name = names[1]
            type_name = "unknown"
        else:
            return None

        if class_name:
            self._ensure_class(class_name)
            attr = Attribute(name=attr_name, type=type_name, visibility=visibility)
            self.class_dict[class_name].attributes.append(attr)

        return None

    def external_method(self, items):
        """Parse: ClassName : [+/-/#/~] name(params) returnType"""
        class_name = None
        visibility = Visibility.PUBLIC
        method_name = "unknown"
        return_type = "void"
        params = []
        names = []

        for item in items:
            if isinstance(item, str) and item in ['+', '-', '#', '~']:
                visibility = self._str_to_visibility(item)
            elif isinstance(item, Token) and item.type == 'NAME':
                names.append(str(item))
            elif isinstance(item, list):
                params = item
            elif isinstance(item, dict) and 'return_type' in item:
                return_type = item['return_type']

        if len(names) >= 2:
            class_name = names[0]
            method_name = names[1]

        if class_name:
            self._ensure_class(class_name)
            method = Method(
                name=method_name,
                parameters=params,
                return_type=return_type,
                visibility=visibility
            )
            self.class_dict[class_name].methods.append(method)

        return None

    def param(self, items):
        """Parse single parameter: name or name: type"""
        param_name = None
        param_type = None

        for item in items:
            if isinstance(item, Token) and item.type == 'NAME':
                if param_name is None:
                    param_name = str(item)
                else:
                    param_type = str(item)

        return {"name": param_name or "unknown", "type": param_type}

    def param_list(self, items):
        """Parse parameter list"""
        params = []
        for item in items:
            if isinstance(item, dict):
                params.append(item)
        return params

    def return_type(self, items):
        """Parse return type with optional generics"""
        type_name = None
        generics = []

        for item in items:
            if isinstance(item, Token) and item.type == 'NAME':
                if type_name is None:
                    type_name = str(item)
            elif isinstance(item, list):
                generics = item

        if generics:
            return {"return_type": f"{type_name}~{'~'.join(generics)}~"}
        return {"return_type": type_name or "void"}

    def generic_params(self, items):
        """Parse generic parameters: ~Type1, Type2~"""
        generics = []
        for item in items:
            if isinstance(item, Token) and item.type == 'NAME':
                generics.append(str(item))
        return generics

    def arrow(self, items):
        """Extract arrow token"""
        if items and isinstance(items[0], Token):
            return str(items[0])
        return None

    def label(self, items):
        """Extract label text"""
        if items:
            for item in items:
                if isinstance(item, Token) and item.type == 'LABEL_TEXT':
                    return str(item)
        return None

    def relationship_stmt(self, items):
        """Parse: ClassName arrow ClassName [label]"""
        source = None
        target = None
        arrow_type = None
        label_text = None

        for item in items:
            if isinstance(item, Token) and item.type == 'NAME':
                if source is None:
                    source = str(item)
                else:
                    target = str(item)
            elif isinstance(item, str):
                # Arrow comes as string from arrow() method
                if arrow_type is None:
                    arrow_type = item
                else:
                    # Must be label
                    label_text = item

        if source and target and arrow_type:
            self._ensure_class(source)
            self._ensure_class(target)

            rel_type = self._arrow_to_relationship_type(arrow_type)

            rel = Relationship(
                source=source,
                target=target,
                type=rel_type,
                label=label_text
            )
            self.relationships.append(rel)

        return None

    def _ensure_class(self, class_name: str, is_interface: bool = False, is_abstract: bool = False):
        if class_name not in self.class_dict:
            self.class_dict[class_name] = Class(
                name=class_name,
                attributes=[],
                methods=[],
                is_abstract=is_abstract,
                is_interface=is_interface
            )

    def _str_to_visibility(self, vis_str: str) -> Visibility:
        mapping = {
            "+": Visibility.PUBLIC,
            "-": Visibility.PRIVATE,
            "#": Visibility.PROTECTED,
            "~": Visibility.PACKAGE
        }
        return mapping.get(vis_str, Visibility.PUBLIC)

    def _arrow_to_relationship_type(self, arrow_str: str) -> RelationshipType:
        mapping = {
            "<|--": RelationshipType.INHERITANCE,
            "--|>": RelationshipType.INHERITANCE,
            "*--": RelationshipType.COMPOSITION,
            "--*": RelationshipType.COMPOSITION,
            "o--": RelationshipType.AGGREGATION,
            "--o": RelationshipType.AGGREGATION,
            "-->": RelationshipType.ASSOCIATION,
            "<--": RelationshipType.ASSOCIATION,
            "..>": RelationshipType.DEPENDENCY,
            "<..": RelationshipType.DEPENDENCY,
            "--": RelationshipType.ASSOCIATION
        }
        return mapping.get(arrow_str, RelationshipType.ASSOCIATION)


class MermaidClassDiagramParser(AbstractDiagramParser):
    """Parser for Mermaid class diagrams"""

    def __init__(self):
        # Try LALR first (faster), fallback to Earley if needed
        try:
            self.parser = Lark(MERMAID_CLASS_GRAMMAR, start='start', parser='lalr', maybe_placeholders=False)
        except Exception:
            # If LALR fails due to ambiguity, use Earley
            self.parser = Lark(MERMAID_CLASS_GRAMMAR, start='start', parser='earley')

        self.transformer = MermaidClassTransformer()

    def parse(self, content: str) -> Diagram:
        """Parse Mermaid class diagram content"""
        content = self._preprocess(content)

        # ✅ STRICT CHECK: Mermaid MUST have "classDiagram" header
        if not re.search(r'^\s*classDiagram\s*$', content, re.MULTILINE | re.IGNORECASE):
            raise ValueError(
                "Invalid Mermaid class diagram: Missing 'classDiagram' header. "
                "If this is a PlantUML diagram, please specify format='plantuml' or add @startuml/@enduml tags."
            )

        try:
            tree = self.parser.parse(content)
            self.transformer.reset()
            diagram = self.transformer.transform(tree)
            return diagram
        except Exception as e:
            import traceback
            traceback.print_exc()
            raise ValueError(f"Failed to parse Mermaid class diagram: {str(e)}")

    def _preprocess(self, content: str) -> str:
        """Clean up Mermaid content"""
        lines = [line.strip() for line in content.split('\n')]
        lines = [line for line in lines if line]
        return '\n'.join(lines)

    def supports_diagram_type(self, diagram_type: str) -> bool:
        return diagram_type.lower() == 'class'
