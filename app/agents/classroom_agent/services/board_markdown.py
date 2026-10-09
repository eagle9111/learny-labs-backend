"""Canonical board Markdown. Keep formula bodies intact; never infer missing numbers."""
import re
from typing import Any


def normalize_board_markdown(value: Any) -> str:
    if isinstance(value, list):
        blocks = []
        for block in value:
            if not isinstance(block, dict):
                blocks.append(normalize_board_markdown(block))
            elif block.get("type") == "math":
                latex = str(block.get("latex") or block.get("content") or "").strip().strip("$").strip()
                if latex:
                    blocks.append(f"$$\n{latex}\n$$")
            else:
                blocks.append(normalize_board_markdown(block.get("content") or block.get("text") or ""))
        return "\n\n".join(block for block in blocks if block)

    text = str(value or "")
    protected: list[str] = []

    def hold(content: str) -> str:
        protected.append(content)
        return f"\ue000{len(protected) - 1}\ue001"

    def fence(match: re.Match) -> str:
        language, body = match.group(1).strip().lower(), match.group(2).strip()
        if language in {"math", "latex", "tex"}:
            return hold(f"\n\n$$\n{body}\n$$\n\n")
        return hold(match.group(0))

    text = re.sub(r"```([^\n`]*)\n([\s\S]*?)```", fence, text)
    text = re.sub(r"`[^`\n]+`", lambda m: hold(m.group(0)), text)
    text = re.sub(r"\\\[([\s\S]*?)\\\]", lambda m: f"$$\n{m.group(1).strip()}\n$$", text)
    text = re.sub(r"\\\((.*?)\\\)", lambda m: f"${m.group(1).strip()}$", text)
    # Protect paired delimiters FIRST. Removing all standalone $$ lines destroys valid math.
    text = re.sub(r"\$\$([\s\S]*?)\$\$", lambda m: hold(f"\n\n$$\n{m.group(1).strip()}\n$$\n\n"), text)
    text = re.sub(r"(?<!\$)\$([^$\n]+)\$(?!\$)", lambda m: hold(m.group(0)), text)
    text = text.replace(r"\*\*", "**").replace(r"\*", "*")
    text = re.sub(r"\s+---\s+(?=#{1,6}\s)", "\n\n---\n\n", text)
    text = re.sub(r"(?<=\S)[ \t]+(?=#{1,6}\s)", "\n\n", text)
    lines: list[str] = []
    for line in text.splitlines():
        if line.strip() in {"$", "$$"}:
            continue
        # Repair bare formula lines and an unclosed inline formula, without touching prose/code.
        formula = line.strip().lstrip("$").strip()
        prefix = ""
        if "$" in line:
            prefix, formula = line.split("$", 1)
            formula = formula.strip()
        if "\ue000" not in formula and re.match(r"(?:[A-Za-z][\w]*\s*=|\\(?:frac|dfrac|sqrt|left))", formula) and "\\" in formula:
            split = re.search(r"\s+(?=(?:and need|and we|the governing|which means|this means|we need|then|Let)\b)", formula, re.I)
            math = (formula[:split.start()] if split else formula).rstrip("$ ")
            prose = formula[split.start():].strip() if split else ""
            lines.append(f"{prefix.strip()}\n\n$$\n{math}\n$$\n\n{prose}".strip())
        else:
            lines.append(line)
    text = "\n".join(lines)
    text = re.sub(r"\ue000(\d+)\ue001", lambda m: protected[int(m.group(1))], text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()
