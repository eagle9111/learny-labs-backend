import json
import re
import logging
import math
from typing import Any, Tuple, TypeGuard
from app.agents.classroom_agent.services.board_markdown import normalize_board_markdown

logger = logging.getLogger(__name__)

def _clean_json_string(raw: str) -> str:
    """Strips Markdown code fences and trailing unclosed brackets."""
    text = raw.strip()
    # Remove markdown code fences like ```json ... ``` or ``` ... ```
    text = re.sub(r'^```(?:json|mermaid)?\s*', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\s*```$', '', text)
    text = text.strip()
    return text

def safe_parse_json(raw: str) -> Any:
    """
    Robustly parses JSON strings that may contain Markdown code fences,
    trailing brackets, or unescaped LaTeX backslashes (\\int, \\frac, \\prime, etc.).
    """
    if not raw or not isinstance(raw, str):
        return None
    cleaned = _clean_json_string(raw)
    
    # 1. Direct parse attempt
    try:
        return json.loads(cleaned)
    except Exception:
        pass
        
    # 2. Repair unescaped LaTeX backslashes (e.g. \\int, \\prime, \\frac) that break standard json.loads
    try:
        repaired = re.sub(r'\\(?!["\\/bfnrt]|u[0-9a-fA-F]{4})', r'\\\\', cleaned)
        return json.loads(repaired)
    except Exception:
        pass

    # 3. Aggressive escape: inside quoted strings, double-escape any backslash not already followed by " or \
    try:
        aggressive = re.sub(r'\\(?!["\\])', r'\\\\', cleaned)
        return json.loads(aggressive)
    except Exception:
        pass

    # 4. Truncate trailing garbage/unclosed tokens
    curr = cleaned
    while len(curr) > 5:
        try:
            return json.loads(curr)
        except Exception:
            curr = curr[:-1]

    return None

def extract_first_json_object(raw: str) -> Any:
    """
    Tries parsing full string via safe_parse_json, and if that fails, searches for
    any embedded markdown json fences or balanced { ... } / [ ... ] substrings.
    """
    if not raw or not isinstance(raw, str):
        return None
        
    direct = safe_parse_json(raw)
    if direct is not None:
        return direct
        
    # Check for markdown code fences
    fence_match = re.search(r'```(?:json)?\s*([\{\[][\s\S]+?[\}\]])\s*```', raw, flags=re.IGNORECASE)
    if fence_match:
        parsed_fence = safe_parse_json(fence_match.group(1))
        if parsed_fence is not None:
            return parsed_fence
            
    # Search for outermost matching braces { ... }
    first_brace = raw.find('{')
    last_brace = raw.rfind('}')
    if first_brace != -1 and last_brace > first_brace:
        parsed_brace = safe_parse_json(raw[first_brace:last_brace+1])
        if parsed_brace is not None:
            return parsed_brace
            
    # Search for outermost matching brackets [ ... ]
    first_bracket = raw.find('[')
    last_bracket = raw.rfind(']')
    if first_bracket != -1 and last_bracket > first_bracket:
        parsed_bracket = safe_parse_json(raw[first_bracket:last_bracket+1])
        if parsed_bracket is not None:
            return parsed_bracket
            
    return None

def extract_quiz_from_html(html_str: str) -> dict[str, Any] | None:
    """
    Extracts question and multiple-choice options from HTML quiz snippets
    (e.g., generated in render_code_node instead of present_quiz).
    """
    if not html_str or not isinstance(html_str, str):
        return None
    
    text = html_str.strip()
    if not any(k in text.lower() for k in ["quiz", "question", "radio", "option"]):
        return None
        
    question = ""
    # 1. Prefer element containing '?'
    q_with_mark = re.search(r'<(?:p|h[1-4]|div|span)[^>]*>([^<]*\?[^<]*)</(?:p|h[1-4]|div|span)>', text, re.I)
    if q_with_mark:
        question = re.sub(r'<[^>]+>', ' ', q_with_mark.group(1)).strip()

    # 2. Check element with class/id containing question
    if not question:
        q_match = re.search(r'<(?:h[2-4]|p|div)[^>]*(?:class=["\'](?:[^"\']*question[^"\']*)["\']|id=["\'](?:[^"\']*question[^"\']*)["\'])[^>]*>([\s\S]*?)</(?:h[2-4]|p|div)>', text, re.I)
        if q_match:
            question = re.sub(r'<[^>]+>', ' ', q_match.group(1)).strip()

    # 3. Fallback to paragraph or heading
    if not question:
        for tag in ["p", "h3", "h2", "h4"]:
            m = re.search(rf'<{tag}[^>]*>([\s\S]*?)</{tag}>', text, re.I)
            if m:
                cand = re.sub(r'<[^>]+>', ' ', m.group(1)).strip()
                if cand and cand.lower() not in {"practice question", "quiz", "question"}:
                    question = cand
                    break
            
    options: list[str] = []
    radio_opts = re.findall(r'<label[^>]*>([\s\S]*?)</label>', text, re.I)
    for ro in radio_opts:
        cleaned_ro = re.sub(r'<input[^>]*>', '', ro, flags=re.I)
        cleaned_ro = re.sub(r'<[^>]+>', ' ', cleaned_ro).strip()
        cleaned_ro = re.sub(r'^[A-D][\)\.\:\-]\s*', '', cleaned_ro).strip()
        if cleaned_ro and len(cleaned_ro) > 1 and cleaned_ro.lower() not in {"submit", "next", "check"}:
            options.append(cleaned_ro)
            
    if len(options) < 2:
        btn_opts = re.findall(r'<(?:button|li|div)[^>]*class=["\'][^"\']*(?:option|choice)[^"\']*["\'][^>]*>([\s\S]*?)</(?:button|li|div)>', text, re.I)
        for bo in btn_opts:
            cleaned_bo = re.sub(r'<[^>]+>', ' ', bo).strip()
            cleaned_bo = re.sub(r'^[A-D][\)\.\:\-]\s*', '', cleaned_bo).strip()
            if cleaned_bo and len(cleaned_bo) > 1 and cleaned_bo.lower() not in {"submit", "next", "check"}:
                options.append(cleaned_bo)
                
    if question and len(options) >= 2:
        return {
            "question": question,
            "options": options,
            "correct_index": 0,
            "explanation": "Practice check"
        }
    return None

def _parse_markdown_table(md_text: str) -> Tuple[list[str], list[list[str]]] | None:
    """Parses standard markdown table (| Header 1 | Header 2 |) into columns and rows."""
    first_pipe = md_text.find("|")
    last_pipe = md_text.rfind("|")
    if first_pipe == -1 or last_pipe <= first_pipe:
        return None

    table_raw = md_text[first_pipe:last_pipe+1]
    # Split rows separated by whitespace between closing and opening pipes: | ... | | ... |
    table_raw = re.sub(r'\|\s+(?=\|)', '|\n', table_raw)
    table_lines = [line.strip() for line in table_raw.split('\n') if line.strip() and line.strip().startswith('|')]
    if len(table_lines) < 2:
        return None

    def extract_cells(row_line: str) -> list[str]:
        cells = row_line.split('|')
        if cells and not cells[0].strip():
            cells = cells[1:]
        if cells and not cells[-1].strip():
            cells = cells[:-1]
        return [c.strip() for c in cells]

    raw_headers = extract_cells(table_lines[0])
    if not raw_headers:
        return None

    # Check if second line is divider (e.g. |---|---| or |:, |:, |)
    start_row_idx = 1
    if len(table_lines) > 1 and all(set(c.strip()) <= set(":-|,= ") for c in extract_cells(table_lines[1])):
        start_row_idx = 2

    rows = []
    for line in table_lines[start_row_idx:]:
        cells = extract_cells(line)
        # Pad or trim cells to match header length
        if len(cells) < len(raw_headers):
            cells = cells + [""] * (len(raw_headers) - len(cells))
        elif len(cells) > len(raw_headers):
            cells = cells[:len(raw_headers)]
        rows.append(cells)

    return raw_headers, rows

def normalize_table_content(content: str) -> str:
    """
    Normalizes any table representation (JSON with headers/columns, array of objects,
    list of lists, or Markdown table) into strict canonical JSON:
    {"columns": [...], "rows": [[...], ...]}
    """
    cleaned = _clean_json_string(content)

    # 1. Try parsing Markdown table first if content clearly has pipes
    if '|' in cleaned and not cleaned.startswith('{') and not cleaned.startswith('['):
        md_res = _parse_markdown_table(cleaned)
        if md_res:
            cols, rows = md_res
            return json.dumps({"columns": cols, "rows": rows}, ensure_ascii=False)

    # 2. Try parsing JSON
    parsed = None
    curr = cleaned
    while len(curr) > 5:
        try:
            parsed = json.loads(curr)
            break
        except Exception:
            curr = curr[:-1]

    if parsed is not None:
        # Case A: Dict with columns/headers and rows
        if isinstance(parsed, dict):
            cols = parsed.get("columns") or parsed.get("headers") or parsed.get("col_names") or []
            rows = parsed.get("rows") or parsed.get("data") or []
            
            # Ensure columns is list of str
            if isinstance(cols, list):
                clean_cols = [str(c) for c in cols]
            else:
                clean_cols = ["Column 1"]

            # Ensure rows is list of lists
            clean_rows: list[list[str]] = []
            if isinstance(rows, list):
                for r in rows:
                    if isinstance(r, list):
                        clean_rows.append([str(cell) for cell in r])
                    elif isinstance(r, dict):
                        clean_rows.append([str(r.get(c, "")) for c in clean_cols])
                    else:
                        clean_rows.append([str(r)])
            
            if clean_cols or clean_rows:
                return json.dumps({"columns": clean_cols, "rows": clean_rows}, ensure_ascii=False)

        # Case B: Array of objects [{"Col 1": "Val 1", "Col 2": "Val 2"}, ...]
        elif isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
            clean_cols = list(parsed[0].keys())
            clean_rows = []
            for item in parsed:
                if isinstance(item, dict):
                    clean_rows.append([str(item.get(c, "")) for c in clean_cols])
            return json.dumps({"columns": clean_cols, "rows": clean_rows}, ensure_ascii=False)

        # Case C: Array of arrays [["Col 1", "Col 2"], ["Val 1", "Val 2"], ...]
        elif isinstance(parsed, list) and parsed and isinstance(parsed[0], list):
            clean_cols = [str(c) for c in parsed[0]]
            clean_rows = [[str(cell) for cell in r] for r in parsed[1:]]
            return json.dumps({"columns": clean_cols, "rows": clean_rows}, ensure_ascii=False)

    # 3. Fallback Markdown parser attempt
    md_res = _parse_markdown_table(cleaned)
    if md_res:
        cols, rows = md_res
        return json.dumps({"columns": cols, "rows": rows}, ensure_ascii=False)

    # 4. Safe fallback table
    logger.warning(f"[BoardContentNormalizer] Failed to parse table content: {content[:100]}")
    return json.dumps({
        "columns": ["Item", "Description"],
        "rows": [["Information", cleaned.strip()]]
    }, ensure_ascii=False)

class InvalidChartContent(ValueError):
    """Invalid chart data must be repaired, never replaced with invented values."""


def is_legacy_placeholder_chart(content: str) -> bool:
    try:
        return json.loads(_clean_json_string(content)) == {"type": "bar", "data": [{"name": "Sample", "value": 100}]}
    except (ValueError, TypeError):
        return False


def normalize_chart_content(content: str) -> str:
    """Canonicalize supported chart formats without inventing missing measurements."""
    try:
        parsed = json.loads(_clean_json_string(content))
    except (ValueError, TypeError) as exc:
        raise InvalidChartContent("Chart content must be valid JSON with actual numeric data.") from exc
    if not isinstance(parsed, dict):
        raise InvalidChartContent("Chart content must be an object with nonempty data.")
    if is_legacy_placeholder_chart(content):
        raise InvalidChartContent("The Sample/100 placeholder is not chart data. Supply the requested measurements.")

    aliases = {"math": "cartesian", "coordinate": "cartesian", "function": "cartesian",
               "plot": "cartesian", "scatter_plot": "scatter", "donut": "pie", "column": "bar"}
    raw_type = str(parsed.get("type") or parsed.get("chart_type") or "bar").lower().strip()
    chart_type = aliases.get(raw_type, raw_type)
    if chart_type not in {"line", "cartesian", "scatter", "bar", "pie", "area"}:
        raise InvalidChartContent("Unsupported chart type. Use line, cartesian, scatter, bar, pie, or area.")

    def number(value):
        try:
            if isinstance(value, bool) or value is None:
                raise ValueError()
            result = float(value)
            if not math.isfinite(result):
                raise ValueError()
            return result
        except (ValueError, TypeError, OverflowError) as exc:
            raise InvalidChartContent("Each chart point needs finite numeric values; missing values cannot be replaced with zero.") from exc

    data = parsed.get("data")
    result: dict[str, Any] = {"type": chart_type}
    if isinstance(data, list) and data:
        if not all(isinstance(point, dict) for point in data):
            raise InvalidChartContent("Each chart data point must be an object.")
        coordinates = any("x" in point or "y" in point for point in data)
        if coordinates:
            clean_data = []
            for point in data:
                x, y = number(point.get("x")), number(point.get("y"))
                clean_data.append({"x": x, "y": y, "name": str(point.get("name", point.get("label", f"({x:g}, {y:g})")))})
            result["type"] = chart_type if chart_type in {"cartesian", "scatter", "line", "area"} else "cartesian"
            for target, alias in (("x_label", "xAxisLabel"), ("y_label", "yAxisLabel")):
                if target in parsed or alias in parsed:
                    result[target] = str(parsed.get(target, parsed.get(alias)))
        else:
            clean_data = [{"name": str(point.get("name", point.get("label", ""))),
                           "value": number(point.get("value"))} for point in data]
        result["data"] = clean_data
    else:
        labels, datasets = parsed.get("labels"), parsed.get("datasets")
        if not isinstance(labels, list) or not labels or not isinstance(datasets, list) or not datasets or not isinstance(datasets[0], dict):
            raise InvalidChartContent("Chart requires nonempty data or labels with a matching dataset.")
        values = datasets[0].get("data")
        if not isinstance(values, list) or len(values) != len(labels):
            raise InvalidChartContent("Every chart label must have a corresponding numeric value.")
        result["data"] = [{"name": str(label), "value": number(value)} for label, value in zip(labels, values)]
    if "title" in parsed:
        result["title"] = str(parsed["title"])
    return json.dumps(result, ensure_ascii=False, allow_nan=False)

def extract_canonical_quiz(parsed: Any) -> dict[str, Any] | None:
    """
    Extracts a canonical multiple-choice quiz dict from arbitrary parsed JSON structures:
    - Standard: {"question": "...", "options": ["A", "B", ...], "correct_index": 0, "explanation": "..."}
    - Wrapped: {"title": "...", "questions": [{"text": "...", "options": [{"id": "a", "text": "..."}]}]}
    - Root array: [{"question": "...", "options": [...]}]
    - Key-value dicts: {"question": "...", "options": {"A": "...", "B": "..."}}
    - Alternate keys: prompt, text, q, question_text, choices, opts, answer, correct_answer, solution
    """
    if not parsed:
        return None

    if isinstance(parsed, str):
        extracted_obj = extract_first_json_object(parsed)
        if extracted_obj and extracted_obj != parsed:
            canonical = extract_canonical_quiz(extracted_obj)
            if canonical:
                return canonical
        html_quiz = extract_quiz_from_html(parsed)
        if html_quiz:
            return html_quiz
        return None

    # Case 1: Root array of questions -> take first question
    if isinstance(parsed, list) and len(parsed) > 0:
        first = parsed[0]
        if isinstance(first, dict):
            return extract_canonical_quiz(first)
        return None

    if not isinstance(parsed, dict):
        return None

    # Case 2: Wrapped in "questions" array
    if "questions" in parsed and isinstance(parsed["questions"], list) and len(parsed["questions"]) > 0:
        first_q = parsed["questions"][0]
        if isinstance(first_q, dict):
            extracted = extract_canonical_quiz(first_q)
            if extracted:
                return extracted

    # Extract question text
    question = str(
        parsed.get("question")
        or parsed.get("question_text")
        or parsed.get("prompt")
        or parsed.get("text")
        or parsed.get("q")
        or ""
    ).strip()

    # Extract options
    raw_opts = parsed.get("options") or parsed.get("choices") or parsed.get("opts")
    options: list[str] = []

    if isinstance(raw_opts, list):
        for o in raw_opts:
            if isinstance(o, dict):
                opt_text = str(o.get("text") or o.get("value") or o.get("content") or o.get("label") or "").strip()
                if opt_text:
                    options.append(opt_text)
            elif isinstance(o, (str, int, float)):
                opt_str = str(o).strip()
                if opt_str:
                    options.append(opt_str)
    elif isinstance(raw_opts, dict):
        for k in sorted(raw_opts.keys()):
            val = str(raw_opts[k]).strip()
            if val:
                options.append(val)

    if not question or len(options) < 2:
        return None

    # Check if options are all dummy placeholders like "Option A", "Option B", "A", "B", "Choice A"
    dummy_pattern = re.compile(r'^(?:option\s*[a-e]|choice\s*[a-e]|[a-e])$', re.IGNORECASE)
    if all(dummy_pattern.match(o) for o in options):
        return None

    # Extract correct index
    correct_idx = 0
    raw_ans = (
        parsed.get("correct_index")
        or parsed.get("correctIndex")
        or parsed.get("correct_answer")
        or parsed.get("correct_option")
        or parsed.get("correct_option_id")
        or parsed.get("answer")
        or parsed.get("correct")
        or parsed.get("solution")
        or parsed.get("a")
    )

    if isinstance(raw_ans, int):
        correct_idx = raw_ans
    elif isinstance(raw_ans, str):
        raw_ans = raw_ans.strip()
        if raw_ans.upper() in ["A", "B", "C", "D", "E"]:
            correct_idx = ord(raw_ans.upper()) - 65
        else:
            try:
                correct_idx = int(raw_ans)
            except ValueError:
                matched = False
                for idx, opt in enumerate(options):
                    if raw_ans.lower() == opt.lower():
                        correct_idx = idx
                        matched = True
                        break
                if not matched:
                    correct_idx = 0

    correct_idx = max(0, min(correct_idx, len(options) - 1))
    explanation = str(parsed.get("explanation") or parsed.get("explain") or "").strip()

    return {
        "question": question,
        "options": options,
        "correct_index": correct_idx,
        "explanation": explanation
    }

def is_meaningful_quiz(parsed: Any) -> TypeGuard[dict[str, Any]]:
    """Validates whether a parsed structure contains a valid, solvable quiz."""
    return extract_canonical_quiz(parsed) is not None

def normalize_quiz_content(content: str) -> str:
    """
    Normalizes interactive quiz JSON into canonical format:
    {"question": "...", "options": ["A", "B", "C", "D"], "correct_index": 0, "explanation": "..."}
    """
    parsed = safe_parse_json(content)
    canonical = extract_canonical_quiz(parsed)
    if canonical:
        return json.dumps(canonical, ensure_ascii=False)

    return json.dumps({
        "question": "Practice Check",
        "options": [],
        "correct_index": 0,
        "explanation": ""
    }, ensure_ascii=False)

def normalize_mermaid_content(content: str) -> str:
    """
    Cleans, repairs, and sanitizes Mermaid diagram syntax deterministically (non-AI):
    1. Strips markdown code fences (```mermaid ... ```)
    2. Removes any conversational preface before diagram definition
    3. Guarantees diagram header exists (defaults to graph TD)
    4. Auto-quotes unquoted bracket, paren, and curly node labels containing spaces or special characters
    """
    cleaned = _clean_json_string(content)
    if not cleaned:
        return 'graph TD\n  A["Overview"] --> B["Key Concepts"]'

    # Remove any conversational text before diagram header if present
    header_match = re.search(r'^(graph\s+[A-Za-z]{2}|flowchart\s+[A-Za-z]{2}|sequenceDiagram|classDiagram|stateDiagram|erDiagram|gantt|pie|mindmap)', cleaned, re.MULTILINE | re.IGNORECASE)
    if header_match:
        cleaned = cleaned[header_match.start():].strip()
    else:
        # Default header if missing
        cleaned = f"graph TD\n{cleaned}"

    # Auto-quote unquoted bracket node labels: A[Label (with parens)] -> A["Label (with parens)"]
    def quote_brackets(m: re.Match) -> str:
        node_id = m.group(1)
        text = m.group(2).strip()
        if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
            return m.group(0)
        safe_text = text.replace('"', "'")
        return f'{node_id}["{safe_text}"]'

    cleaned = re.sub(r'([A-Za-z0-9_-]+)\[([^\[\]\n]+)\]', quote_brackets, cleaned)

    # Auto-quote unquoted round node labels: A(Label) -> A("Label")
    def quote_parens(m: re.Match) -> str:
        node_id = m.group(1)
        text = m.group(2).strip()
        if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
            return m.group(0)
        safe_text = text.replace('"', "'")
        return f'{node_id}("{safe_text}")'

    cleaned = re.sub(r'([A-Za-z0-9_-]+)\(([^()\n]+)\)', quote_parens, cleaned)

    # Auto-quote unquoted curly node labels: A{Label} -> A{"Label"}
    def quote_curlies(m: re.Match) -> str:
        node_id = m.group(1)
        text = m.group(2).strip()
        if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
            return m.group(0)
        safe_text = text.replace('"', "'")
        return f'{node_id}{{"{safe_text}"}}'

    cleaned = re.sub(r'([A-Za-z0-9_-]+)\{([^{}\n]+)\}', quote_curlies, cleaned)

    return cleaned

def normalize_image_content(content: str) -> str:
    """
    Extracts raw image URL from markdown ![alt](url), JSON {"url": "..."}, or plain URL string.
    """
    cleaned = _clean_json_string(content)
    # 1. Markdown image ![alt](url)
    md_match = re.search(r'!\[.*?\]\((https?://[^\s)]+)\)', cleaned)
    if md_match:
        return md_match.group(1).strip()
    
    # 2. JSON with url / image_url / src
    if cleaned.startswith('{') and cleaned.endswith('}'):
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                url = parsed.get("url") or parsed.get("image_url") or parsed.get("src") or parsed.get("image") or parsed.get("file_path")
                if url:
                    return str(url).strip()
        except Exception:
            pass
    
    # 3. Direct URL
    url_match = re.search(r'(https?://[^\s\'"<>]+)', cleaned)
    if url_match:
        return url_match.group(1).strip()
        
    return cleaned

def format_nested_data_to_markdown(data: Any, indent_level: int = 0) -> str:
    """
    Recursively transforms arbitrary nested dictionaries, lists, and primitives into
    clean, human-readable Markdown with zero JSON syntax (no braces, brackets, quotes).
    """
    indent = "  " * indent_level
    if isinstance(data, dict):
        lines = []
        for k, v in data.items():
            key_label = str(k).replace("_", " ").strip().capitalize()
            if isinstance(v, (dict, list)):
                nested_str = format_nested_data_to_markdown(v, indent_level + 1)
                lines.append(f"{indent}- **{key_label}**:\n{nested_str}")
            else:
                lines.append(f"{indent}- **{key_label}**: {str(v).strip()}")
        return "\n".join(lines)
    elif isinstance(data, list):
        lines = []
        for item in data:
            if isinstance(item, dict):
                title_key = next((k for k in ["text", "question", "name", "title", "label", "topic", "id"] if k in item), None)
                if title_key:
                    item_title = str(item[title_key]).strip()
                    rest = {k: v for k, v in item.items() if k != title_key and k not in ["id", "type"]}
                    if rest:
                        sub = format_nested_data_to_markdown(rest, indent_level + 1)
                        lines.append(f"{indent}- **{item_title}**\n{sub}")
                    else:
                        lines.append(f"{indent}- **{item_title}**")
                else:
                    lines.append(format_nested_data_to_markdown(item, indent_level))
            elif isinstance(item, list):
                lines.append(format_nested_data_to_markdown(item, indent_level + 1))
            else:
                lines.append(f"{indent}- {str(item).strip()}")
        return "\n".join(lines)
    else:
        return f"{indent}{str(data).strip()}"

def format_dict_to_markdown_card(parsed: dict[str, Any]) -> str:
    """
    Unpacks an arbitrary dictionary into an elegant human-readable Markdown card.
    Guarantees that raw JSON braces, brackets, and quotes are never shown to users.
    """
    title = parsed.get("title") or parsed.get("header") or parsed.get("topic") or parsed.get("heading")
    body = parsed.get("body") or parsed.get("text") or parsed.get("content") or parsed.get("notes") or parsed.get("description") or parsed.get("summary")
    
    if title and isinstance(body, str):
        return normalize_board_markdown(f"### {title}\n\n{body}")
    elif isinstance(body, str) and not title:
        return normalize_board_markdown(body)
        
    remaining = {k: v for k, v in parsed.items() if k not in ["title", "header", "topic", "heading"]}
    md = format_nested_data_to_markdown(remaining) if remaining else (str(body) if body else "")
    if title:
        return normalize_board_markdown(f"### {title}\n\n{md}")
    return normalize_board_markdown(md)

def unpack_embedded_json_in_markdown(content: str) -> str:
    """
    Finds any ```json ... ``` or raw JSON blocks within markdown text and converts
    them to clean, human-readable Markdown lists/sections with ZERO JSON syntax.
    """
    def replace_json_block(match: re.Match) -> str:
        block_content = match.group(1).strip()
        parsed = extract_first_json_object(block_content)
        if isinstance(parsed, dict):
            return "\n\n" + format_dict_to_markdown_card(parsed) + "\n\n"
        elif isinstance(parsed, list):
            return "\n\n" + format_nested_data_to_markdown(parsed) + "\n\n"
        return block_content

    return re.sub(r'```(?:json)?\s*([\{\[][\s\S]+?[\}\]])\s*```', replace_json_block, content, flags=re.IGNORECASE)

def normalize_text_content(content: str) -> Tuple[str, str]:
    """
    If the LLM passes a JSON object string when content_type is 'text' or 'formula',
    intelligently unpack it:
    1. If it's a quiz JSON -> promote to json_quiz
    2. If it's a table JSON -> promote to json_table
    3. If it's a chart JSON -> promote to json_chart
    4. If it's Mermaid code -> promote to mermaid_diagram
    5. If it's a direct image URL -> promote to image
    6. If it's an HTML quiz -> promote to json_quiz
    7. If it's a dictionary or list -> format into clean Markdown (ZERO JSON syntax)
    """
    cleaned = content.strip()
    candidate = _clean_json_string(content)
    if re.match(r'^```(?:json|mermaid)\b', cleaned, re.I) or candidate.startswith(('{', '[')):
        cleaned = candidate

    # Check for Mermaid code
    if cleaned.startswith(('graph ', 'flowchart ', 'sequenceDiagram', 'classDiagram', 'stateDiagram', 'erDiagram', 'gantt')):
        return "mermaid_diagram", normalize_mermaid_content(cleaned)

    # Check for standalone image URL (e.g. R2 storage webp/png/jpg or markdown image)
    if re.match(r'^(?:!\[.*?\]\()?https?://[^\s)]+\.(?:png|jpg|jpeg|webp|gif|svg|avif)(?:\?[^\s)]*)?\)?$', cleaned, re.IGNORECASE) or \
       re.match(r'^(?:!\[.*?\]\()?https?://[^\s)]+/(?:images|uploads)/[^\s)]+\.(?:png|jpg|jpeg|webp|gif|svg|avif)(?:\?[^\s)]*)?\)?$', cleaned, re.IGNORECASE):
        return "image", normalize_image_content(cleaned)

    # Check for HTML quiz
    html_quiz = extract_quiz_from_html(cleaned)
    if html_quiz:
        return "json_quiz", json.dumps(html_quiz, ensure_ascii=False)

    # Check for JSON structure anywhere in candidate or cleaned
    parsed = extract_first_json_object(cleaned)
    if isinstance(parsed, dict) or isinstance(parsed, list):
        try:
            # 0. Image JSON detection
            if isinstance(parsed, dict) and any(k in parsed for k in ["image_url", "url", "file_path", "src"]) and any(str(parsed.get(k, '')).endswith(('.webp', '.png', '.jpg', '.jpeg', '.svg')) for k in ["image_url", "url", "file_path", "src"]):
                return "image", normalize_image_content(cleaned)

            # 1. Quiz detection
            canonical_quiz = extract_canonical_quiz(parsed)
            if canonical_quiz:
                return "json_quiz", json.dumps(canonical_quiz, ensure_ascii=False)
            
            # 2. Table detection
            if isinstance(parsed, dict) and ("columns" in parsed or "headers" in parsed) and ("rows" in parsed or "data" in parsed):
                return "json_table", normalize_table_content(cleaned)
            
            # 2.5 Simulation detection
            if isinstance(parsed, dict) and "code" in parsed and ("simulation_type" in parsed or "parameters_json" in parsed or "parameters" in parsed):
                return "simulation", _normalize_code_or_simulation("simulation", cleaned)[1]

            # 3. Chart detection
            if isinstance(parsed, dict) and ("type" in parsed or "chart_type" in parsed) and ("data" in parsed or "labels" in parsed) and "code" not in parsed and "simulation_type" not in parsed:
                return "json_chart", normalize_chart_content(cleaned)

            # 4. If the entire content was this JSON object/array, format as Markdown card
            if (cleaned.startswith('{') and cleaned.endswith('}')) or (cleaned.startswith('[') and cleaned.endswith(']')):
                if isinstance(parsed, dict):
                    return "text", format_dict_to_markdown_card(parsed)
                elif isinstance(parsed, list):
                    return "text", normalize_board_markdown(format_nested_data_to_markdown(parsed))
        except InvalidChartContent:
            raise
        except Exception:
            pass

    # Unpack any embedded ```json ... ``` blocks within the markdown
    unpacked = unpack_embedded_json_in_markdown(cleaned)
    return "text", normalize_board_markdown(unpacked)

def normalize_board_content(content_type: str, content: str) -> Tuple[str, str]:
    """
    Canonical normalizer for all visual blackboard items.
    Returns (normalized_content_type, normalized_content_string).
    """
    c_type = (content_type or "text").lower().strip()
    raw_content = str(content or "").strip()

    alias_map = {
        "quiz": "json_quiz",
        "mcq": "json_quiz",
        "multiple_choice": "json_quiz",
        "table": "json_table",
        "data_table": "json_table",
        "comparison_table": "json_table",
        "chart": "json_chart",
        "graph": "json_chart",
        "plot": "json_chart",
        "diagram": "mermaid_diagram",
        "flowchart": "mermaid_diagram",
        "mindmap": "mermaid_diagram",
        "sim": "simulation",
        "code": "code_node",
        "flashcards": "vocabulary",
        "flashcard": "vocabulary",
    }
    c_type = alias_map.get(c_type, c_type)

    if c_type in {"vocabulary", "timeline", "steps", "concept_map"}:
        try:
            parsed = extract_first_json_object(raw_content)
            if not isinstance(parsed, dict) or not isinstance(parsed.get("title"), str):
                raise ValueError("Learning card needs a string title")
            entries = parsed.get("entries")
            if not isinstance(entries, list) or not entries:
                raise ValueError("Learning card needs nonempty entries")
            if any(not isinstance(entry, dict) or not isinstance(entry.get("label"), str) or not isinstance(entry.get("detail"), str) for entry in entries):
                raise ValueError("Learning entries need label and detail strings")
            return c_type, json.dumps(parsed, ensure_ascii=False)
        except (ValueError, TypeError):
            return "text", "This learning card could not be displayed. Ask your tutor to redraw it."
    if c_type == "json_table":
        return "json_table", normalize_table_content(raw_content)
    elif c_type == "json_chart":
        return "json_chart", normalize_chart_content(raw_content)
    elif c_type == "json_quiz":
        parsed = extract_first_json_object(raw_content)
        canonical = extract_canonical_quiz(parsed)
        if canonical:
            return "json_quiz", json.dumps(canonical, ensure_ascii=False)
        html_quiz = extract_quiz_from_html(raw_content)
        if html_quiz:
            return "json_quiz", json.dumps(html_quiz, ensure_ascii=False)
        if isinstance(parsed, dict):
            return "text", format_dict_to_markdown_card(parsed)
        elif isinstance(parsed, list):
            return "text", normalize_board_markdown(format_nested_data_to_markdown(parsed))
        cleaned_text = re.sub(r'^[{\[\s"]+|[}\]\s"]+$', '', raw_content.strip())
        return "text", normalize_board_markdown(f"### Practice Question\n\n{cleaned_text}")
    elif c_type == "mermaid_diagram":
        return "mermaid_diagram", normalize_mermaid_content(raw_content)
    elif c_type == "image":
        img_url = normalize_image_content(raw_content)
        if '/pages/' in img_url:
            return "image", img_url

        if img_url.lower().endswith('.pdf'):
            doc_filename = img_url.split('/')[-1]
            hex_uuid_match = re.search(r'([0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12})', doc_filename, re.IGNORECASE)
            if hex_uuid_match:
                raw_uuid = hex_uuid_match.group(1).replace('-', '')
                doc_uuid = f"{raw_uuid[:8]}-{raw_uuid[8:12]}-{raw_uuid[12:16]}-{raw_uuid[16:20]}-{raw_uuid[20:]}"
                return "image", f"/api/v1/documents/{doc_uuid}/pages/1"
            return "image", f"/api/v1/documents/{doc_filename}/pages/1"

        return "image", img_url
    elif c_type in ["simulation", "code_node"]:
        return _normalize_code_or_simulation(c_type, raw_content)
    
    # Text or formula: run through text normalizer to catch and unpack JSON or image URLs
    return normalize_text_content(raw_content)

def _normalize_code_or_simulation(c_type: str, raw_content: str) -> tuple[str, str]:
    text = (raw_content or "").strip()
    try:
        parsed = extract_first_json_object(text)
        if isinstance(parsed, dict):
            # Check if it contains an interactive quiz
            quiz = extract_canonical_quiz(parsed.get("code") or parsed)
            if quiz:
                return "json_quiz", json.dumps(quiz, ensure_ascii=False)

            # Check if code contains an HTML quiz
            code_candidate = parsed.get("code") or ""
            html_quiz = extract_quiz_from_html(code_candidate)
            if html_quiz:
                return "json_quiz", json.dumps(html_quiz, ensure_ascii=False)

            # If language is JSON or code is pure JSON, unpack into clean Markdown card
            if parsed.get("language") == "json" or (isinstance(code_candidate, str) and code_candidate.strip().startswith(("{", "["))):
                inner = extract_first_json_object(code_candidate) or parsed
                if isinstance(inner, dict):
                    return "text", format_dict_to_markdown_card(inner)
                elif isinstance(inner, list):
                    return "text", normalize_board_markdown(format_nested_data_to_markdown(inner))

            if "code" in parsed and isinstance(parsed["code"], str) and parsed["code"].strip():
                code_inner = parsed["code"].strip()
                if code_inner.startswith("{") and code_inner.endswith("}"):
                    try:
                        inner_p = json.loads(code_inner)
                        if isinstance(inner_p, dict) and "code" in inner_p:
                            parsed["code"] = inner_p["code"]
                    except Exception:
                        pass
                return c_type, json.dumps(parsed)
            elif "parameters_json" in parsed and "code" in parsed:
                return c_type, text
            elif c_type == "simulation" and not parsed.get("code"):
                card_title = parsed.get("title") or "Simulation Overview"
                card_desc = parsed.get("description") or ""
                card_body = f"### {card_title}\n\n{card_desc}" if card_desc else f"### {card_title}"
                return "text", card_body
    except Exception:
        pass

    # If it's code_node but not JSON:
    if c_type == "code_node":
        lang = "html"
        code_body = text
        fence_match = re.search(r"^```([a-zA-Z0-9_-]*)\s*([\s\S]*?)\s*```$", text)
        if fence_match:
            if fence_match.group(1):
                lang = fence_match.group(1).lower()
            code_body = fence_match.group(2).strip()
        else:
            if any(kw in text for kw in ["def ", "import ", "print(", "class ", "elif "]):
                lang = "python"
            elif any(kw in text for kw in ["function", "const ", "let ", "console."]):
                lang = "javascript"
            elif "<html" in text.lower() or "<div" in text.lower():
                lang = "html"
        
        # Check if the code body is an HTML quiz
        html_quiz = extract_quiz_from_html(code_body)
        if html_quiz:
            return "json_quiz", json.dumps(html_quiz, ensure_ascii=False)

        # Check if the code body is a JSON quiz
        quiz = extract_canonical_quiz(code_body)
        if quiz:
            return "json_quiz", json.dumps(quiz, ensure_ascii=False)

        # If language is json, unpack into Markdown card
        if lang == "json" or code_body.strip().startswith(("{", "[")):
            parsed_inner = extract_first_json_object(code_body)
            if isinstance(parsed_inner, dict):
                return "text", format_dict_to_markdown_card(parsed_inner)
            elif isinstance(parsed_inner, list):
                return "text", normalize_board_markdown(format_nested_data_to_markdown(parsed_inner))

        normalized = {
            "title": "Code Snippet",
            "language": lang,
            "code": code_body,
            "editable": True
        }
        return "code_node", json.dumps(normalized)

    # If it's simulation but not JSON:
    if c_type == "simulation":
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", text)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()
        if cleaned.startswith("{") and cleaned.endswith("}"):
            try:
                p_obj = json.loads(cleaned)
                if isinstance(p_obj, dict):
                    if p_obj.get("code") and isinstance(p_obj["code"], str):
                        cleaned = p_obj["code"].strip()
                    else:
                        card_title = p_obj.get("title") or "Simulation Overview"
                        card_desc = p_obj.get("description") or ""
                        card_body = f"### {card_title}\n\n{card_desc}" if card_desc else f"### {card_title}"
                        return "text", card_body
            except Exception:
                pass

        normalized = {
            "title": "Interactive Simulation",
            "simulation_type": "canvas",
            "description": "Visual simulation",
            "code": cleaned,
            "parameters_json": "[]"
        }
        return "simulation", json.dumps(normalized)

    return c_type, raw_content
