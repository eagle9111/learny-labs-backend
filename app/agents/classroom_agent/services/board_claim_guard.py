"""Ground continuation speech in successful board operations and visible content."""
import json
import re


def is_continuation(prompt: str) -> bool:
    text = re.sub(r'[.,!?]', ' ', (prompt or '').lower()).strip()
    text = re.sub(r'\s+', ' ', text)
    return bool(re.fullmatch(
        r"(?:okay |ok |yes |please )?(?:let['’]?s continue|continue|go ahead|proceed|resume|yes|okay|ok|sure)|"
        r"(?:لنكمل|نكمل|كمل|تابع|استمر|حسنا|نعم)", text
    ))


def promises_board_action(text: str) -> bool:
    return bool(re.search(
        r"\b(?:let me|i['’]ll|i will|let['’]s|i am going to|i['’]m going to)\b.{0,80}"
        r"\b(?:get|put|bring|restore|add|post|show|draw)\b.{0,80}\b(?:board|screen)\b|"
        r"\b(?:get|put|bring)\b.{0,60}\bback on the board\b", text or '', re.I
    ))


def references_board(text: str) -> bool:
    return bool(re.search(r"\b(?:on|onto|back on)\s+(?:the\s+)?(?:board|blackboard|screen)\b", text or '', re.I))


def unsupported_board_claim(text: str, items: list[dict], mutation_verified: bool) -> bool:
    if promises_board_action(text):
        return not mutation_verified
    if not references_board(text):
        return False
    # An honest failure or absence report is not a claim of a posted visual.
    if re.search(r"\b(?:not|isn['’]t|is not|couldn['’]t|could not|unable|missing)\b.{0,50}\b(?:board|screen)\b", text, re.I):
        return False
    if not items:
        return True
    if re.search(r'\b(?:graph|chart|diagram)\b', text, re.I):
        if not any(item.get('content_type') in {'json_chart', 'mermaid_diagram', 'image'} for item in items):
            return True
    # Image content is a resource URL; its printed givens cannot be read from that URL.
    if any(item.get('content_type') == 'image' for item in items):
        return False
    # A question-only card cannot substantiate a problem's numerical givens.
    numbers = set(re.findall(r'\b\d+(?:\.\d+)?\b', text))
    board_numbers = set(re.findall(r'\b\d+(?:\.\d+)?\b', ' '.join(str(item.get('content', '')) for item in items)))
    return not numbers.issubset(board_numbers)


def apply_board_events(items: list[dict], events: list[str]) -> list[dict]:
    """Consume successful tool events, including replacement removals, in order."""
    visible = list(items)
    for event in events:
        try:
            payload = json.loads(event.removeprefix('data: ').strip())
        except (ValueError, TypeError):
            continue
        if payload.get('type') != 'board_grid_update':
            continue
        action = payload.get('action')
        if action in {'clear', 'replace'}:
            visible = []
        if action == 'remove':
            visible = [item for item in visible if item.get('id') != payload.get('id')]
        elif action in {'add', 'replace'}:
            if payload.get('id'):
                visible = [item for item in visible if item.get('id') != payload['id']]
            visible.append(payload)
    return visible
