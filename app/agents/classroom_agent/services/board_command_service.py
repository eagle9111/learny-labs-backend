"""Recognize complete board commands without guessing from lesson history."""
import re


def normalize_text(prompt: str) -> str:
    text = re.sub(r'[.,!?،؟"\'`]+', ' ', (prompt or '').lower()).strip()
    return re.sub(r'\s+', ' ', text)


def requests_board_clear(prompt: str) -> bool:
    """Recognize a board clearing command even when another task follows it."""
    text = normalize_text(prompt)
    if not text:
        return False

    # Negation: do not clear, don't clear, never clear, etc.
    if re.search(r'\b(?:do\s+not|don[\'’]?t|never|stop|not\s+to|without|refrain\s+from)\b.*\b(?:clear|wipe|erase|clean|empty|reset|blank)\b', text):
        return False
    if re.search(r'\b(?:لا|بدون|توقف\s+عن|إياك\s+أن|اياك\s+ان)\s+(?:تمسح|مسح|تنظف|تنظيف|تفرغ|تفريغ)\b', text):
        return False

    # Indirect quotes or meta-discussion about what was said
    if re.search(r'\b(?:said|saying|says|mentions?|mentioned|quoted?|asking\s+about|explain\s+how)\b', text):
        return False

    # Questions inquiring about clearing the board are inquiries, not clear commands
    if re.search(r'\b(?:what|why|how|when|can a|could a|should i)\b.*\b(?:clear|wipe|erase)\b', text):
        return False
    if re.search(r'\b(?:ماذا|لماذا|كيف|ليه|ليش)\b.*\b(?:امسح|مسح)\b', text):
        return False

    lead = r'(?:^(?:no|nope|nah|just|only|i said|all i want is to|i just want to|i want to|i want you to|can you|could you|would you|please|first|okay|ok|hey|so)\s+)*'
    board = r'(?:the\s+)?(?:board|blackboard|whiteboard|screen|canvas|it|everything(?:\s+on\s+the\s+board)?)'
    board_ar = r'(?:اللوح|اللوحة|السبورة|الشاشة|كل\s+شي(?:\s+على\s+(?:اللوح|اللوحة|السبورة))?)'

    action_en = rf'\b(?:to\s+)?(?:clear|cleared|wipe|erase|clean|empty|reset|blank)\s+(?:to\s+)?{board}'
    phonetic_en = rf'\b(?:hear|here)\s+(?:to\s+)?(?:the\s+)?(?:board|blackboard|whiteboard|canvas|screen)'
    state_en = rf'\b(?:keep|leave|make)\s+{board}\s+(?:empty|blank|clean|clear)'
    just_state_en = r'\b(?:keep|leave|make)\s+it\s+(?:empty|blank|clean|clear)'
    trailing_clear_en = rf'\b(?:then|and|first|after that)?\s*(?:clear|cleared|clean|wipe|erase|reset)(?:\s+(?:the\s+board|it|everything))?$'

    lead_ar = r'(?:^(?:لا|كلا|بس|فقط|قلت لك|بدي|اريد|أريد|اريد منك|ممكن|لو سمحت|من فضلك|يا ريت|اولا|أولا|طيب|حسنا)\s+)*'
    action_ar = rf'(?:امسح|مسح|نظف|تنظيف|فرغ|أفرغ|افرغ|تفريغ|فضي|فضّي)\s+{board_ar}'
    state_ar = rf'(?:خلي|خليه|خليها|اترك|اتركه|اتركها)\s+(?:فاضي|فاضية|فارغ|فارغة|نظيف|نظيفة)'
    trailing_clear_ar = rf'\b(?:ثم|وبعدين|وبعد ذلك|اولا|أولا)?\s*(?:امسح|مسح|نظف|تنظيف|فضي)(?:\s+(?:اللوح|اللوحة|السبورة|الشاشة))?$'

    pattern = rf'(?:{lead}(?:{action_en}|{phonetic_en}|{state_en}|{just_state_en})|{trailing_clear_en}|{lead_ar}(?:{action_ar}|{state_ar})|{trailing_clear_ar})\b'
    return bool(re.search(pattern, text))


def is_clear_board_only(prompt: str) -> bool:
    """Recognize a board clearing command with no other substantive follow-up task."""
    text = normalize_text(prompt)
    if not text:
        return False

    if not requests_board_clear(prompt):
        return False

    if requests_simulation(prompt):
        return False

    # Check if there is an additional substantive command attached
    substantive_en = r'(?:\b(?:and|then|after that|now)\s+(?:(?:let\s+(?:us|\x27s|\'s)\s+)?(?:solve|explain|simulate|show|start|teach|draw|write|do|make|give|open|read|switch|look at))\b|\b(?:solve|explain|simulate|teach)\b|\b(?:make|create|build)\s+(?:a\s+)?(?:simulation|model|table|quiz))'
    substantive_ar = r'\b(?:و|ثم|وبعدين)\s+(?:(?:خلينا\s+)?(?:حل|اشرح|حاكي|سوي|اعمل|ابدا|ابدأ|اكتب|ارسم|افتح|اقرا|اقرأ))\b'

    if re.search(substantive_en, text) or re.search(substantive_ar, text):
        return False

    return True


def requests_simulation(prompt: str) -> bool:
    text = (prompt or '').lower()
    if re.search(r"\b(?:don't|do not|without|stop|cancel|avoid|no)\s+(?:\w+\s+){0,3}(?:simulat\w*)\b|بدون محاكاة|لا تحاك", text):
        return False
    if re.search(r'\b(?:what is|what does .* mean|what are|meaning of|define)\b.*\b(?:simulat\w*)\b|ما هي المحاكاة|ماهي المحاكاة', text):
        return False
    if re.search(r'\b(?:explain|tell me about|how does)\s+(?:the\s+)?(?:current\s+)?simulat(?:ion|or)\b|اشرح المحاكاة الحالية', text):
        return False
    if re.search(r'\bsimulate\b|محاكاة|نموذج تفاعلي', text):
        return not bool(re.search(r'what is|what does .* mean|ما هي|ماهي', text))
    return bool(re.search(r'\bsimulat(?:ion|or)\b', text))


def requests_missing_simulation(prompt: str, recent_dialogue: str) -> bool:
    """A visibility or broken simulation complaint repairs the simulation the tutor just discussed."""
    failed = re.search(
        r"(?:can['’]?t|cannot|don['’]?t|do not)\s+see|not\s+(?:visible|showing|working)|where\s+(?:is\s+it|it\s+is)|"
        r"(?:didn['’]?t|did\s+not|doesn['’]?t|does\s+not)\s+work|broken|failed|repair|fix\s+it|"
        r"لا أرى|لا ارى|مش شايف|لم تعمل|لا تعمل|ما اشتغلت|خربانة|عطلانة",
        prompt or '',
        re.I
    )
    return bool(failed and re.search(r'\bsimulat(?:ion|or)\b|محاكاة', recent_dialogue or '', re.I))


def promises_simulation(text: str) -> bool:
    """Detects if the AI model promised to build, rebuild, create, or replace a simulation."""
    return bool(re.search(
        r"\b(?:rebuild|build|create|make|replace with a|render|code)\b.{0,50}\bsimulat(?:ion|or)\b|"
        r"سأبني|سأقوم بإنشاء محاكاة|سأصنع محاكاة|سأعيد بناء",
        text or '',
        re.I
    ))


def requests_document_action(prompt: str) -> bool:
    """Detects if the student just added, uploaded, or referenced a worksheet or document."""
    text = (prompt or '').lower()
    return bool(re.search(
        r"\b(?:added|upload(?:ed)?|attach(?:ed)?|shared?|put|sent|here(?:'s| is))\b.{0,40}\b(?:worksheet|document|file|sheet|pdf|image|photo|exercise|material|assignment)\b|"
        r"\b(?:check|open|read|look at|examine|see)\b.{0,30}\b(?:the|my|this|new)?\s*(?:worksheet|document|file|sheet|pdf|image|upload)\b|"
        r"رفعت|أضفت|اضفت|شاركت|أرسلت|ارسلت|الملف|الورقة|ورقة العمل|المستند",
        text,
        re.I
    ))


def promises_document_inspection(text: str) -> bool:
    """Detects if the AI model promised to inspect, check, read, or look at a document/worksheet without having done so."""
    return bool(re.search(
        r"\b(?:let me|allow me to|i'll|i will|give me a moment to|let's|i am going to|i'm going to)\s+(?:take a look|have a look|look at|check|inspect|open|read|review|see)\b.{0,50}\b(?:what's on it|what is on it|the worksheet|the document|the file|the sheet|it|what you uploaded|the problems?|the questions?)\b|"
        r"\b(?:taking a look|checking|opening|reading)\b.{0,30}\b(?:what's on it|the worksheet|the document|the file|the sheet)\b|"
        r"خليني (?:أشوف|اشوف|ألقي نظرة|القي نظرة|أراجع|اراجع|أفتح|افتح)|دعني (?:ألقي نظرة|القي نظرة|أتفحص|اتفحص|أراجع|اراجع|أفتح|افتح)|سألقي نظرة|سأفتح الورقة|سأتفحص",
        text or '',
        re.I
    ))


def strip_markdown_tables_for_transcript(text: str) -> str:
    """Removes raw markdown table rows and pipe blocks from transcript text."""
    if not text:
        return ""
    # Remove complete markdown tables or rows
    cleaned = re.sub(r'(\|(?:\s*[^|\n]+\s*\|){2,}(?:[\s\S]*?\|(?:\s*[^|\n]+\s*\|){2,})*)', ' ', text)
    cleaned = re.sub(r'(?:^\s*\|[^\n]+\|\s*$\n?)+', ' ', cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r'\|(?:\s*[^|\n]+\s*\|)+', ' ', cleaned)
    cleaned = re.sub(r'\s+,', ',', cleaned)
    cleaned = re.sub(r',\s*,+', ', ', cleaned)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned)
    return cleaned.strip()
def strip_raw_json_for_transcript(text: str) -> str:
    """Removes raw JSON code blocks and stringified JSON payloads from conversational transcript text."""
    if not text:
        return ""
    # 1. Remove ```json ... ``` code blocks
    cleaned = re.sub(r'```(?:json)?\s*[\{\[][\s\S]*?[\}\]]\s*```', ' ', text, flags=re.IGNORECASE)
    # 2. Remove raw JSON objects or arrays containing typical quiz/table/data keys
    cleaned = re.sub(r'\{\s*"(?:question|questions|options|choices|title|columns|rows|data|entries|summary|concepts)"\s*:[\s\S]*?\}', ' ', cleaned)
    # 3. Clean up extra spaces
    cleaned = re.sub(r'\s{2,}', ' ', cleaned)
    return cleaned.strip()

def extract_board_problem_card(text: str) -> tuple[str | None, str | None, str]:
    """
    Detects if the AI output contains a practice problem, conversion table, or multi-question exercise.
    Returns:
        (card_title, card_content, clean_dialogue)
    where:
        card_title: The title for the Blackboard card (e.g. "Problem 2: Converting Kilometers to Miles")
        card_content: The formatted Markdown content for the card (including table, givens, questions)
        clean_dialogue: The conversational dialogue text with raw table pipes removed.
    Returns (None, None, text) if no problem/table is detected.
    """
    if not text or not text.strip():
        return None, None, text or ""

    # Check for markdown table rows (| col1 | col2 |)
    has_table = bool(re.search(r'\|(?:\s*[^|\n]+\s*\|){2,}', text))
    header_match = re.search(
        r'(?:###?\s*|\b)((?:Problem|Exercise|Question|Task)\s*\d+(?:\s*:[ \t]*[A-Z][a-zA-Z0-9\s]+?(?=\s+(?:The|A|An|In|Let|Given|Complete|Find|Solve|Draw|Calculate|Where|\d+|\||\.|$)))?)',
        text,
        re.I
    )
    if not header_match:
        header_match = re.search(r'(?:###?\s*|\b)((?:Problem|Exercise|Question|Task)\s*\d+[^:\n,]*)', text, re.I)

    if not has_table and not header_match:
        return None, None, text

    # If there's a problem header, the problem starts there; otherwise where table starts
    start_idx = header_match.start() if header_match else text.find('|')
    preamble = text[:start_idx].strip()
    problem_chunk = text[start_idx:].strip()

    # Determine card title
    if header_match:
        card_title = header_match.group(1).strip()
    elif "conversion" in text.lower() or "ratio" in text.lower():
        card_title = "Conversion Graph Practice"
    else:
        card_title = "Practice Problem"

    # Identify conversational outro (e.g. simulation announcements, invitation to start)
    outro_match = re.search(
        r'(?:[.,!?\n]|^)\s*(Here[\'’]?s\s+an?\s+interactive\s+version\b|I[\'’]?ve\s+(?:also\s+)?(?:created|added|submitted|made)\s+an?\s+interactive\b|Here\s+is\s+an?\s+interactive\b)',
        problem_chunk,
        re.I
    )

    if outro_match:
        board_body = problem_chunk[:outro_match.start()].strip()
        outro_text = problem_chunk[outro_match.start():].strip()
    else:
        board_body = problem_chunk.strip()
        outro_text = ""

    # Clean and normalize the table inside board_body:
    # 1. Normalize line breaks between adjacent pipe rows that were glued on a single line
    board_body = re.sub(r'\|\s+(?=\|)', '|\n', board_body)

    # 2. Repair damaged table dividers like "|, |, |, |, |, |, |" into standard markdown "|---|---|..."
    def repair_table_divider(match):
        raw_row = match.group(0)
        cells = [c.strip() for c in raw_row.split('|') if c.strip() or c == '']
        col_count = max(2, len([c for c in raw_row.split('|') if c.strip()]))
        return '|' + '|'.join(['---'] * col_count) + '|'

    board_body = re.sub(r'\|(?:\s*,\s*\|){2,}', repair_table_divider, board_body)

    # 3. Format header in markdown
    if not board_body.startswith('#') and header_match:
        board_body = re.sub(
            r'^(?:Problem|Exercise|Question|Task)\s*\d+[^:\n]*:?',
            lambda m: f"### {m.group(0).strip()}\n",
            board_body,
            count=1
        )

    # 4. Format question labels in bold (e.g. Question 2a: -> **Question 2a:**)
    board_body = re.sub(r'\b(Question\s*\d+[a-z]?|Part\s*\d+[a-z]?):', r'**\1:**', board_body, flags=re.I)

    # Build clean conversational dialogue (without raw table pipes)
    cleaned_preamble = strip_markdown_tables_for_transcript(preamble)
    cleaned_outro = strip_markdown_tables_for_transcript(outro_text)

    dialogue_parts = [p for p in [cleaned_preamble, cleaned_outro] if p]
    if dialogue_parts:
        clean_dialogue = " ".join(dialogue_parts).strip()
    else:
        clean_dialogue = f"I've placed {card_title} and the conversion table on the blackboard for you."

    return card_title, board_body, clean_dialogue


