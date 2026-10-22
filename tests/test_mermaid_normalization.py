import pytest
from app.agents.classroom_agent.services.board_content_normalizer import normalize_mermaid_content


@pytest.mark.parametrize('diagram', [
    'mindmap\n  root((Life))\n    Plants\n      Trees\n    Animals',
    'flowchart TD\n A((Root)) --> B[(Storage)]\n A --> C[[Subroutine]]\n A --> D{{Choice}}',
    'classDiagram\n class Tree {\n +insert(value)\n }',
    'erDiagram\n TREE {\n int id\n }',
    'timeline\n title Growth\n Seed : Plant',
    'gitGraph\n commit',
    'journey\n title Learning\n section Start\n Read: 5: Student',
    'quadrantChart\n title Overview',
    '---\ntitle: Life\n---\nmindmap\n  root((Life))\n    Trees',
    '%%{init: {"theme":"base"}}%%\nflowchart TD\n A --> B',
])
def test_diagram_syntax_and_indentation_survive_normalization(diagram):
    assert normalize_mermaid_content(diagram) == diagram
    assert normalize_mermaid_content('```mermaid\n' + diagram + '\n```') == diagram


def test_preface_and_escaped_newlines_are_unwrapped():
    assert normalize_mermaid_content('Here is the tree:\nflowchart TD\\n A --> B') == 'flowchart TD\n A --> B'
