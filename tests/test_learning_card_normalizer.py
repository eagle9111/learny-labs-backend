import json
import pytest
from app.agents.classroom_agent.services.board_content_normalizer import normalize_board_content

@pytest.mark.parametrize('kind', ['vocabulary', 'timeline', 'steps', 'concept_map'])
def test_learning_card_roundtrip(kind):
    data = {'title': 'مرحبا', 'entries': [{'label': 'Hola', 'detail': 'Hello'}]}
    content_type, content = normalize_board_content(kind, json.dumps(data))
    assert content_type == kind
    assert json.loads(content) == data

@pytest.mark.parametrize('kind', ['vocabulary', 'timeline', 'steps', 'concept_map'])
@pytest.mark.parametrize('raw', ['{', 'null', '{"title":"x","entries":[]}', '{"title":"x","entries":[{"label":2,"detail":"x"}]}'])
def test_malformed_learning_card_has_safe_text_fallback(kind, raw):
    content_type, content = normalize_board_content(kind, raw)
    assert content_type == 'text'
    assert 'could not be displayed' in content
