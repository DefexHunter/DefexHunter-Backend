from lark import Lark, Transformer, Token, Tree
from app.modules.diagram_analysis.parsers.base_parser import AbstractDiagramParser
from app.modules.diagram_analysis.diagram_defs.sequence_diagram_schema import *
import re

SEQUENCE_GRAMMAR = r"""
    start: statement+

    statement:   title_def
             | participant_def
             | message
             | activation
             | note
             | alt_block
             | loop_block
             | par_block

    title_def: TITLE_KW label

    participant_def:  PARTICIPANT_KW participant_name (AS participant_name)?
                   | ACTOR_KW participant_name (AS participant_name)?
                   | DATABASE_KW participant_name (AS participant_name)?
                   | ENTITY_KW participant_name (AS participant_name)?
                   | BOUNDARY_KW participant_name (AS participant_name)?
                   | CONTROL_KW participant_name (AS participant_name)?
                   | COLLECTIONS_KW participant_name (AS participant_name)?

    participant_name: NAME | QUOTED_STRING

    message: participant_name arrow participant_name ":" label    -> message_with_label
           | participant_name arrow participant_name ":"          -> message_empty_label  
           | participant_name arrow participant_name              -> message_no_label

    arrow:  SYNC_ARROW | ASYNC_ARROW | RETURN_ARROW | CREATE_ARROW | LEFT_RETURN_ARROW | LEFT_SYNC_ARROW

    activation: ACTIVATE_KW participant_name
              | DEACTIVATE_KW participant_name

    note: NOTE_KW position OF_KW participant_name ":" label
        | NOTE_KW position participant_name ":" label
        | NOTE_KW OVER_KW participant_name "," participant_name ":" label
        | NOTE_KW OVER_KW participant_name ":" label

    alt_block: ALT_KW label statement* (ELSE_KW label statement*)? END_KW

    loop_block: LOOP_KW label statement* END_KW

    par_block: PAR_KW label? statement* (AND_KW label? statement*)* END_KW

    position: LEFT_KW | RIGHT_KW

    label:  LABEL_TEXT

    TITLE_KW: "title"i
    PARTICIPANT_KW: "participant"i
    ACTOR_KW:  "actor"i
    DATABASE_KW: "database"i
    ENTITY_KW: "entity"i
    BOUNDARY_KW: "boundary"i
    CONTROL_KW: "control"i
    COLLECTIONS_KW: "collections"i
    AS:  "as"i
    ACTIVATE_KW: "activate"i
    DEACTIVATE_KW: "deactivate"i
    NOTE_KW: "note"i
    LEFT_KW: "left"i
    RIGHT_KW: "right"i
    OVER_KW: "over"i
    OF_KW: "of"i
    ALT_KW: "alt"i
    ELSE_KW: "else"i
    LOOP_KW: "loop"i
    PAR_KW: "par"i
    AND_KW: "and"i
    END_KW: "end"i

    SYNC_ARROW: "->"
    LEFT_SYNC_ARROW: "<-"
    ASYNC_ARROW: "->>"
    RETURN_ARROW: "-->"
    LEFT_RETURN_ARROW: "<--"
    CREATE_ARROW:  "->*"

    QUOTED_STRING: /"[^"]+"/
    NAME: /[A-Za-z_][A-Za-z0-9_]*/
    LABEL_TEXT. 2: /[^\n]+/

    %import common.WS
    %ignore WS
    %ignore /@startuml/
    %ignore /@enduml/
    %ignore /'[^\n]*/
"""


class SequenceDiagramTransformer(Transformer):
    """Transform parsed tree into SequenceDiagram objects"""

    def __init__(self):
        self.participants = []
        self.messages = []
        self.activations = []
        self.notes = []
        self.line_number = 0
        self.title = None

    def reset(self):
        self.participants = []
        self.messages = []
        self.activations = []
        self.notes = []
        self.line_number = 0
        self.title = None

    def start(self, items):
        """Create final SequenceDiagram object"""
        diagram_name = self.title if self.title else "sequence_diagram"
        return SequenceDiagram(
            name=diagram_name,
            participants=self.participants,
            messages=self.messages,
            activations=self.activations,
            notes=self.notes
        )

    def title_def(self, items):
        """Parse title definition"""
        for item in items:
            if isinstance(item, Token) and item.type == 'LABEL_TEXT':
                self.title = str(item).strip()
            elif isinstance(item, Tree) and item.data == 'label':
                self.title = self._extract_label(item)
        return None

    def participant_def(self, items):
        """Parse participant or actor definition"""
        name = None
        alias = None
        stereotype = 'participant'  # default

        for item in items:
            if isinstance(item, Token):
                if item.type == 'ACTOR_KW':
                    stereotype = 'actor'
                elif item.type == 'PARTICIPANT_KW':
                    stereotype = 'participant'
                elif item.type == 'DATABASE_KW':
                    stereotype = 'database'
                elif item.type == 'ENTITY_KW':
                    stereotype = 'entity'
                elif item.type == 'BOUNDARY_KW':
                    stereotype = 'boundary'
                elif item.type == 'CONTROL_KW':
                    stereotype = 'control'
                elif item.type == 'COLLECTIONS_KW':
                    stereotype = 'collections'
                elif item.type == 'NAME':
                    if name is None:
                        name = str(item)
                    else:
                        alias = str(item)
                elif item.type == 'QUOTED_STRING':
                    quoted_name = str(item).strip('"')
                    if name is None:
                        name = quoted_name
                    else:
                        alias = quoted_name
            elif isinstance(item, Tree) and item.data == 'participant_name':
                # Extract name from participant_name tree
                extracted_name = self._extract_participant_name(item)
                if name is None:
                    name = extracted_name
                else:
                    alias = extracted_name

        # If alias is provided, use alias as the primary name
        if alias:
            participant_name = alias
        else:
            participant_name = name

        participant = Participant(
            name=participant_name,
            alias=name if alias else None,
            stereotype=stereotype
        )

        self.participants.append(participant)
        return participant

    def participant_name(self, items):
        """Return participant_name tree for later extraction"""
        return Tree('participant_name', items)

    def _extract_participant_name(self, tree: Tree) -> str:
        """Extract participant name from tree (handles NAME or QUOTED_STRING)"""
        for child in tree.children:
            if isinstance(child, Token):
                if child.type == 'QUOTED_STRING':
                    return str(child).strip('"').strip()
                elif child.type == 'NAME':
                    return str(child).strip()
        return "Unknown"

    def message_with_label(self, items):
        """Handle message with label"""
        return self._build_message(items)

    def message_empty_label(self, items):
        """Handle message with colon but no label"""
        return self._build_message(items, force_empty_label=True)

    def message_no_label(self, items):
        """Handle message without colon"""
        return self._build_message(items, force_empty_label=True)

    def _build_message(self, items, force_empty_label=False):
        """Build message from items"""
        from_participant = None
        to_participant = None
        arrow_type = None
        label = None

        for item in items:
            if isinstance(item, Token):
                if item.type == 'NAME':
                    if from_participant is None:
                        from_participant = str(item)
                    else:
                        to_participant = str(item)
                elif item.type == 'QUOTED_STRING':
                    quoted_name = str(item).strip('"')
                    if from_participant is None:
                        from_participant = quoted_name
                    else:
                        to_participant = quoted_name
                elif item.type in ['SYNC_ARROW', 'ASYNC_ARROW', 'RETURN_ARROW', 'CREATE_ARROW', 'LEFT_RETURN_ARROW',
                                   'LEFT_SYNC_ARROW']:
                    arrow_type = str(item)
                elif item.type == 'LABEL_TEXT':
                    label = str(item).strip()
            elif isinstance(item, Tree):
                if item.data == 'arrow':
                    for child in item.children:
                        if isinstance(child, Token):
                            arrow_type = str(child)
                elif item.data == 'label':
                    label = self._extract_label(item)
                elif item.data == 'participant_name':
                    extracted_name = self._extract_participant_name(item)
                    if from_participant is None:
                        from_participant = extracted_name
                    else:
                        to_participant = extracted_name

        if force_empty_label:
            label = ""

        # Handle left arrows (swap from and to)
        if arrow_type in ['<--', '<-']:
            from_participant, to_participant = to_participant, from_participant

        # Resolve participant names to their aliases if they exist
        from_participant = self._resolve_participant(from_participant)
        to_participant = self._resolve_participant(to_participant)

        message_type = self._arrow_to_message_type(arrow_type)
        self.line_number += 1

        message = Message(
            from_participant=from_participant or "Unknown",
            to_participant=to_participant or "Unknown",
            label=label or "",
            message_type=message_type,
            sequence_number=self.line_number
        )

        self.messages.append(message)
        return message

    def _resolve_participant(self, name: str) -> str:
        """Resolve participant name to the canonical name used in participants list"""
        if not name:
            return name

        name = name.strip()

        # Check if this name matches any participant's name or alias
        for p in self.participants:
            if p.name == name:
                return p.name
            if p.alias == name:
                return p.name

        # If not found, return as-is
        return name

    def activation(self, items):
        """Parse activation/deactivation"""
        participant = None
        is_activate = False

        for item in items:
            if isinstance(item, Token):
                if item.type == 'ACTIVATE_KW':
                    is_activate = True
                elif item.type == 'DEACTIVATE_KW':
                    is_activate = False
                elif item.type == 'NAME':
                    participant = str(item)
                elif item.type == 'QUOTED_STRING':
                    participant = str(item).strip('"')
            elif isinstance(item, Tree) and item.data == 'participant_name':
                participant = self._extract_participant_name(item)

        if participant:
            participant = self._resolve_participant(participant)
            if is_activate:
                activation = ActivationBox(
                    participant=participant,
                    start_line=self.line_number,
                    end_line=-1  # To be determined later
                )
                self.activations.append(activation)
            else:
                for act in reversed(self.activations):
                    if act.participant == participant and act.end_line == -1:
                        act.end_line = self.line_number
                        break

        return None

    def note(self, items):
        """Parse note"""
        position = None
        participant = None
        content = None

        for item in items:
            if isinstance(item, Token):
                if item.type in ['LEFT_KW', 'RIGHT_KW', 'OVER_KW']:
                    position = str(item).lower()
                elif item.type == 'NAME':
                    participant = str(item)
                elif item.type == 'QUOTED_STRING':
                    participant = str(item).strip('"')
                elif item.type == 'LABEL_TEXT':
                    content = str(item).strip()
            elif isinstance(item, Tree):
                if item.data == 'position':
                    for child in item.children:
                        if isinstance(child, Token):
                            position = str(child).lower()
                elif item.data == 'label':
                    content = self._extract_label(item)
                elif item.data == 'participant_name':
                    participant = self._extract_participant_name(item)

        if participant:
            participant = self._resolve_participant(participant)

        note = Note(
            content=content or "",
            position=position or "right",
            participant=participant
        )

        self.notes.append(note)
        return note

    def label(self, items):
        """Return label tree for later extraction"""
        return Tree('label', items)

    def par_block(self, items):
        """Parse par/and/end block - just process statements inside"""
        # For now, we'll just process the statements inside the par block
        # and ignore the parallel semantics (as they're visual/organizational)
        return None

    def alt_block(self, items):
        """Parse alt/else/end block - just process statements inside"""
        return None

    def loop_block(self, items):
        """Parse loop/end block - just process statements inside"""
        return None

    def _extract_label(self, tree: Tree) -> str:
        """Extract label text from tree"""
        for child in tree.children:
            if isinstance(child, Token):
                return str(child).strip()
        return ""

    def _arrow_to_message_type(self, arrow: str) -> MessageType:
        """Map arrow symbol to MessageType enum"""
        if not arrow:
            return MessageType.SYNC
        mapping = {
            '->': MessageType.SYNC,
            '<-': MessageType.SYNC,
            '->>': MessageType.ASYNC,
            '-->': MessageType.RETURN,
            '<--': MessageType.RETURN,
            '->*': MessageType.CREATE
        }
        return mapping.get(arrow, MessageType.SYNC)


class SequenceDiagramParser(AbstractDiagramParser):
    """Parser for PlantUML sequence diagrams"""

    def __init__(self):
        # Use Earley parser to handle keyword ambiguity better
        self.parser = Lark(SEQUENCE_GRAMMAR, parser='earley', start='start')
        self.transformer = SequenceDiagramTransformer()

    def parse(self, content: str) -> SequenceDiagram:
        """Parse sequence diagram content"""
        try:
            self.transformer.reset()

            # Preprocess content
            content = self._preprocess(content)

            # Parse
            tree = self.parser.parse(content)

            # Transform
            diagram = self.transformer.transform(tree)

            return diagram

        except Exception as e:
            import traceback
            traceback.print_exc()
            raise ValueError(f"Failed to parse sequence diagram: {str(e)}")

    def supports_diagram_type(self, diagram_type: str) -> bool:
        """Check if parser supports given diagram type"""
        return diagram_type.lower() == "sequence"

    def _preprocess(self, content: str) -> str:
        """Clean and prepare content for parsing"""
        # Remove comments
        content = re.sub(r"'.*?$", '', content, flags=re.MULTILINE)

        # Remove empty lines
        content = '\n'.join(line for line in content.split('\n') if line.strip())

        return content

