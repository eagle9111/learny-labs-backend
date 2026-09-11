import json
import re
import logging
from typing import Any, Tuple

logger = logging.getLogger(__name__)

def _clean_json_string(raw: str) -> str:
    """Strips Markdown code fences and trailing unclosed brackets."""
    text = raw.strip()
    # Remove markdown code fences like ```json ... ``` or ``` ... ```
    text = re.sub(r'^```(?:json|mermaid)?\s*', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\s*```$', '', text)
    text = text.strip()
    return text

def _parse_markdown_table(md_text: str) -> Tuple[list[str], list[list[str]]] | None:
    """Parses standard markdown table (| Header 1 | Header 2 |) into columns and rows."""
    lines = [line.strip() for line in md_text.strip().split('\n') if line.strip()]
    if len(lines) < 2:
        return None
    
    table_lines = [l for l in lines if '|' in l]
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

    # Check if second line is divider (e.g. |---|---|)
    start_row_idx = 1
    if len(table_lines) > 1 and all(set(c.replace(':', '').replace('-', '').strip()) == set() for c in extract_cells(table_lines[1])):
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

def normalize_chart_content(content: str) -> str:
    """
    Normalizes chart data into strict canonical JSON supporting all chart types:
    - cartesian: 4-quadrant math coordinate grid with numeric x and y points
    - scatter: numeric (x, y) scatter plots
    - line: series line graphs
    - bar: categorical bar charts
    - area: area under curve / shaded distributions
    - pie: proportional circle/donut slices
    """
    cleaned = _clean_json_string(content)
    try:
        parsed = json.loads(cleaned)
    except Exception:
        parsed = None

    valid_types = {"line", "cartesian", "scatter", "bar", "pie", "area"}
    type_aliases = {
        "math": "cartesian",
        "coordinate": "cartesian",
        "function": "cartesian",
        "plot": "cartesian",
        "scatter_plot": "scatter",
        "donut": "pie"
    }

    if isinstance(parsed, dict):
        raw_type = str(parsed.get("type") or parsed.get("chart_type") or "bar").lower().strip()
        chart_type = type_aliases.get(raw_type, raw_type)
        if chart_type not in valid_types:
            chart_type = "line" if ("data" in parsed and isinstance(parsed["data"], list) and parsed["data"] and "x" in parsed["data"][0]) else "bar"

        # 1. Format with Cartesian / Scatter coordinate points: [{"x": -3, "y": 2}, ...]
        if "data" in parsed and isinstance(parsed["data"], list) and parsed["data"]:
            first_item = parsed["data"][0]
            if isinstance(first_item, dict) and ("x" in first_item or "y" in first_item):
                clean_data = []
                for d in parsed["data"]:
                    if isinstance(d, dict):
                        try:
                            num_x = float(d.get("x", 0))
                        except (ValueError, TypeError):
                            num_x = 0.0
                        try:
                            num_y = float(d.get("y", 0))
                        except (ValueError, TypeError):
                            num_y = 0.0
                        clean_data.append({
                            "x": num_x,
                            "y": num_y,
                            "name": str(d.get("name", d.get("label", f"({num_x:g}, {num_y:g})")))
                        })
                result: dict = {
                    "type": chart_type if chart_type in ["cartesian", "scatter", "line", "area"] else "cartesian",
                    "data": clean_data
                }
                if "title" in parsed:
                    result["title"] = str(parsed["title"])
                if "x_label" in parsed or "xAxisLabel" in parsed:
                    result["x_label"] = str(parsed.get("x_label", parsed.get("xAxisLabel", "x")))
                if "y_label" in parsed or "yAxisLabel" in parsed:
                    result["y_label"] = str(parsed.get("y_label", parsed.get("yAxisLabel", "y")))
                return json.dumps(result, ensure_ascii=False)

        # 2. Format with categorical items: [{"name": "A", "value": 1}]
        if "data" in parsed and isinstance(parsed["data"], list) and parsed["data"]:
            first_item = parsed["data"][0]
            if isinstance(first_item, dict) and ("name" in first_item or "label" in first_item or "value" in first_item):
                clean_data = []
                for d in parsed["data"]:
                    if isinstance(d, dict):
                        lbl = d.get("name", d.get("label", ""))
                        try:
                            val = float(d.get("value", 0))
                        except (ValueError, TypeError):
                            val = 0.0
                        clean_data.append({
                            "name": str(lbl),
                            "value": val
                        })
                result = {
                    "type": chart_type,
                    "data": clean_data
                }
                if "title" in parsed:
                    result["title"] = str(parsed["title"])
                return json.dumps(result, ensure_ascii=False)

        # 3. Format with labels + datasets: {"labels": ["A", "B"], "datasets": [{"data": [1, 2]}]}
        labels = parsed.get("labels", [])
        datasets = parsed.get("datasets", [])
        if labels and datasets and isinstance(datasets, list) and isinstance(datasets[0], dict):
            raw_vals = datasets[0].get("data", [])
            clean_data = []
            for idx, lbl in enumerate(labels):
                val = raw_vals[idx] if idx < len(raw_vals) else 0
                try:
                    num_val = float(val)
                except (ValueError, TypeError):
                    num_val = 0.0
                clean_data.append({"name": str(lbl), "value": num_val})
            result = {
                "type": chart_type,
                "data": clean_data
            }
            if "title" in parsed:
                result["title"] = str(parsed["title"])
            return json.dumps(result, ensure_ascii=False)

    return json.dumps({
        "type": "bar",
        "data": [{"name": "Sample", "value": 100}]
    }, ensure_ascii=False)

def normalize_quiz_content(content: str) -> str:
    """
    Normalizes interactive quiz JSON into canonical format:
    {"question": "...", "options": ["A", "B", "C", "D"], "correct_index": 0, "explanation": "..."}
    """
    cleaned = _clean_json_string(content)
    try:
        parsed = json.loads(cleaned)
    except Exception:
        parsed = None

    if isinstance(parsed, dict):
        question = str(parsed.get("question", "Quick Knowledge Check"))
        raw_opts = parsed.get("options", ["Option A", "Option B"])
        if isinstance(raw_opts, list):
            options = [str(o) for o in raw_opts]
        else:
            options = ["Option A", "Option B"]

        correct_idx = parsed.get("correct_index", parsed.get("correctIndex", 0))
        if isinstance(correct_idx, str):
            if correct_idx.upper() in ["A", "B", "C", "D"]:
                correct_idx = ord(correct_idx.upper()) - 65
            else:
                try:
                    correct_idx = int(correct_idx)
                except ValueError:
                    correct_idx = 0
        elif not isinstance(correct_idx, int):
            correct_idx = 0

        explanation = str(parsed.get("explanation", ""))
        return json.dumps({
            "question": question,
            "options": options,
            "correct_index": max(0, min(correct_idx, len(options) - 1)),
            "explanation": explanation
        }, ensure_ascii=False)

    return json.dumps({
        "question": "Which statement is correct?",
        "options": ["Option A", "Option B"],
        "correct_index": 0,
        "explanation": "Review the concept above."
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

def normalize_text_content(content: str) -> Tuple[str, str]:
    """
    If the LLM passes a JSON object string when content_type is 'text' or 'formula',
    intelligently unpack it:
    1. If it's a quiz JSON -> promote to json_quiz
    2. If it's a table JSON -> promote to json_table
    3. If it's a chart JSON -> promote to json_chart
    4. If it's Mermaid code -> promote to mermaid_diagram
    5. If it's a direct image URL -> promote to image
    6. If it's a dictionary with title/body/notes/text -> format into clean Markdown
    """
    cleaned = _clean_json_string(content)

    # Check for Mermaid code
    if cleaned.startswith(('graph ', 'flowchart ', 'sequenceDiagram', 'classDiagram', 'stateDiagram', 'erDiagram', 'gantt')):
        return "mermaid_diagram", normalize_mermaid_content(cleaned)

    # Check for standalone image URL (e.g. R2 storage webp/png/jpg or markdown image)
    if re.match(r'^(?:!\[.*?\]\()?https?://[^\s)]+\.(?:png|jpg|jpeg|webp|gif|svg|avif)(?:\?[^\s)]*)?\)?$', cleaned, re.IGNORECASE) or \
       re.match(r'^(?:!\[.*?\]\()?https?://[^\s)]+/(?:images|uploads)/[^\s)]+\.(?:png|jpg|jpeg|webp|gif|svg|avif)(?:\?[^\s)]*)?\)?$', cleaned, re.IGNORECASE):
        return "image", normalize_image_content(cleaned)

    # Check for JSON structure
    if (cleaned.startswith('{') and cleaned.endswith('}')) or (cleaned.startswith('[') and cleaned.endswith(']')):
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                # 0. Image JSON detection
                if any(k in parsed for k in ["image_url", "url", "file_path", "src"]) and any(str(parsed.get(k, '')).endswith(('.webp', '.png', '.jpg', '.jpeg', '.svg')) for k in ["image_url", "url", "file_path", "src"]):
                    return "image", normalize_image_content(cleaned)

                # 1. Quiz detection
                if "question" in parsed and "options" in parsed:
                    return "json_quiz", normalize_quiz_content(cleaned)
                
                # 2. Table detection
                if ("columns" in parsed or "headers" in parsed) and ("rows" in parsed or "data" in parsed):
                    return "json_table", normalize_table_content(cleaned)
                
                # 3. Chart detection
                if ("type" in parsed or "chart_type" in parsed) and ("data" in parsed or "labels" in parsed):
                    return "json_chart", normalize_chart_content(cleaned)

                # 4. Text dictionary unpacking (title, body, notes, description, etc.)
                title = parsed.get("title") or parsed.get("header") or parsed.get("topic") or parsed.get("heading")
                body = parsed.get("body") or parsed.get("text") or parsed.get("content") or parsed.get("notes") or parsed.get("description") or parsed.get("summary")
                
                if title and body:
                    return "text", f"### {title}\n\n{body}".strip()
                elif body:
                    return "text", str(body).strip()
                elif title:
                    return "text", f"### {title}".strip()
                else:
                    # Generic dict formatting: turn key-value pairs into clean bullet points
                    lines = []
                    for k, v in parsed.items():
                        lines.append(f"**{k.replace('_', ' ').capitalize()}**: {v}")
                    return "text", "\n\n".join(lines)
        except Exception:
            pass

    return "text", cleaned

def normalize_board_content(content_type: str, content: str) -> Tuple[str, str]:
    """
    Canonical normalizer for all visual blackboard items.
    Returns (normalized_content_type, normalized_content_string).
    """
    c_type = (content_type or "text").lower().strip()
    raw_content = str(content or "").strip()

    if c_type == "json_table":
        return "json_table", normalize_table_content(raw_content)
    elif c_type == "json_chart":
        return "json_chart", normalize_chart_content(raw_content)
    elif c_type == "json_quiz":
        return "json_quiz", normalize_quiz_content(raw_content)
    elif c_type == "mermaid_diagram":
        return "mermaid_diagram", normalize_mermaid_content(raw_content)
    elif c_type == "image":
        img_url = normalize_image_content(raw_content)
        # Check if it's already an API page image endpoint like /api/v1/documents/.../pages/1
        if '/pages/' in img_url:
            return "image", img_url

        # If it's a raw R2 PDF URL containing a document UUID in filename, convert it into visual page 1 image
        doc_filename = img_url.split('/')[-1]
        hex_uuid_match = re.search(r'([0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12})', doc_filename, re.IGNORECASE)
        if hex_uuid_match and img_url.lower().endswith('.pdf'):
            raw_uuid = hex_uuid_match.group(1).replace('-', '')
            doc_uuid = f"{raw_uuid[:8]}-{raw_uuid[8:12]}-{raw_uuid[12:16]}-{raw_uuid[16:20]}-{raw_uuid[20:]}"
            return "image", f"/api/v1/documents/{doc_uuid}/pages/1"

        return "image", img_url
    elif c_type in ["simulation", "code_node"]:
        return _normalize_code_or_simulation(c_type, raw_content)
    
    # Text or formula: run through text normalizer to catch and unpack JSON or image URLs
    return normalize_text_content(raw_content)

def _normalize_code_or_simulation(c_type: str, raw_content: str) -> tuple[str, str]:
    text = (raw_content or "").strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and ("code" in parsed or "parameters_json" in parsed):
            return c_type, text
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
        normalized = {
            "title": "Interactive Simulation",
            "simulation_type": "canvas",
            "description": "Visual simulation",
            "code": cleaned,
            "parameters_json": "[]"
        }
        return "simulation", json.dumps(normalized)

    return c_type, raw_content
