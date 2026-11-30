"""Turn agent Markdown into card blocks.

Pure functions, no Discord imports. A card is a list of blocks: text (Discord
renders Markdown inside it) and dividers. Only block structure is rewritten:
headings open sections, tables become labelled rows, rules become dividers.
Everything else is passed through as the source text, so inline Markdown,
lists and code fences reach Discord unchanged.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from markdown_it import MarkdownIt

# Discord limits for one Components V2 message.
MAX_TEXT_CHARS = 4000
MAX_COMPONENTS = 40

# A table row is written on one line when its "label value" pairs fit this
# display width (wide characters count as two); otherwise as a bullet list.
ROW_LINE_WIDTH = 44

_TIME_RANGE = re.compile(
    r"^(?P<lead>[ \t]*(?:[-*+][ \t]+|\d+[.)][ \t]+)?)"
    r"(?P<start>\d{1,2}:\d{2})[ \t]*[~\-–—][ \t]*(?P<end>\d{1,2}:\d{2})(?=\s|$)",
    re.MULTILINE,
)

_parser = MarkdownIt("commonmark").enable("table")


@dataclass(frozen=True)
class Text:
    content: str


@dataclass(frozen=True)
class Divider:
    pass


Block = Text | Divider


@dataclass(frozen=True)
class _Segment:
    kind: str  # "heading" | "table" | "rule" | "code" | "text"
    text: str = ""
    level: int = 0


def is_card_worthy(markdown: str) -> bool:
    """True when the reply has structure worth a card.

    A heading (level 1-3), a table, or two or more time-range lines. Plain
    conversational replies stay ordinary messages.
    """
    time_lines = 0
    for seg in _segments(markdown):
        if seg.kind == "table" or (seg.kind == "heading" and seg.level <= 3):
            return True
        if seg.kind == "text":
            time_lines += len(_TIME_RANGE.findall(seg.text))
    return time_lines >= 2


def render_blocks(markdown: str) -> list[Block]:
    """Render Markdown into card blocks. Empty input gives an empty list."""
    blocks: list[Block] = []
    parts: list[tuple[str, bool]] = []  # (text, is_heading)

    def flush() -> None:
        if not parts:
            return
        out = parts[0][0]
        for (_, prev_is_heading), (text, _) in zip(parts, parts[1:]):
            out += ("\n" if prev_is_heading else "\n\n") + text
        blocks.append(Text(out))
        parts.clear()

    def divide() -> None:
        flush()
        if blocks and not isinstance(blocks[-1], Divider):
            blocks.append(Divider())

    for seg in _segments(markdown):
        if seg.kind == "rule":
            divide()
        elif seg.kind == "heading":
            # A new section gets a divider, unless it directly follows a heading.
            if seg.level <= 3 and not (parts and parts[-1][1]):
                divide()
            parts.append((_heading(seg.text, seg.level), True))
        elif seg.kind == "text":
            parts.append((_mark_time_ranges(seg.text), False))
        else:  # table (already rendered) or code
            parts.append((seg.text, False))
    flush()
    if blocks and isinstance(blocks[-1], Divider):
        blocks.pop()
    return blocks


def fits(blocks: list[Block]) -> bool:
    """True when the blocks fit in one Components V2 message."""
    if not blocks:
        return False
    chars = sum(len(b.content) for b in blocks if isinstance(b, Text))
    return chars <= MAX_TEXT_CHARS and 1 + len(blocks) <= MAX_COMPONENTS  # 1 = container


def _segments(markdown: str) -> list[_Segment]:
    source = (markdown or "").strip("\n")
    if not source.strip():
        return []
    lines = source.split("\n")
    tokens = _parser.parse(source)
    segments: list[_Segment] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token.level != 0 or token.map is None:
            i += 1
            continue
        start, end = token.map
        raw = "\n".join(lines[start:end]).rstrip()
        close = _closing_index(tokens, i) if token.nesting == 1 else i
        if token.type == "heading_open":
            title = tokens[i + 1].content.strip()
            segments.append(_Segment("heading", title, int(token.tag[1])))
        elif token.type == "hr":
            segments.append(_Segment("rule"))
        elif token.type == "table_open":
            segments.append(_Segment("table", _table(tokens[i:close])))
        elif token.type in ("fence", "code_block"):
            segments.append(_Segment("code", raw))
        elif raw:
            segments.append(_Segment("text", raw))
        i = close + 1
    return segments


def _closing_index(tokens: list, opening: int) -> int:
    """Index of the level-0 token that closes the block opened at ``opening``."""
    for j in range(opening + 1, len(tokens)):
        if tokens[j].level == 0 and tokens[j].nesting == -1:
            return j
    return len(tokens) - 1


def _heading(title: str, level: int) -> str:
    if level <= 2:
        return f"## {title}"
    if level == 3:
        return f"### {title}"
    return f"**{title.replace('**', '')}**"  # Discord renders only three levels


def _mark_time_ranges(text: str) -> str:
    """Put a leading ``HH:MM~HH:MM`` in inline code so timeline lines align."""
    return _TIME_RANGE.sub(lambda m: f"{m['lead']}`{m['start']}~{m['end']}`", text)


def _table(tokens: list) -> str:
    """Render a table as one labelled group per row (the first cell is the label)."""
    rows: list[list[str]] = []
    for index, token in enumerate(tokens):
        if token.type == "tr_open":
            rows.append([])
        elif token.type in ("th_open", "td_open"):
            rows[-1].append(tokens[index + 1].content.strip())
    if not rows:
        return ""
    headers, body = rows[0], rows[1:]
    if not body:
        return " · ".join(f"**{h}**" for h in headers if h)
    if len(headers) == 2:  # key/value table: the header row adds nothing
        return "\n".join(f"- **{r[0] or '—'}**: {_cell(r, 1)}" for r in body)
    groups = []
    for row in body:
        pairs = [(h, _cell(row, n)) for n, h in enumerate(headers[1:], start=1)]
        pairs = [(h, v) for h, v in pairs if v]
        one_line = " · ".join(f"{h} **{v}**" for h, v in pairs)
        width = sum(_width(h) + _width(v) + 1 for h, v in pairs) + 3 * max(len(pairs) - 1, 0)
        if width <= ROW_LINE_WIDTH:
            detail = one_line
        else:
            detail = "\n".join(f"- {h}: {v}" for h, v in pairs)
        label = f"**{(row[0] if row else '') or '—'}**"
        groups.append(f"{label}\n{detail}" if detail else label)
    return "\n\n".join(groups)


def _cell(row: list[str], index: int) -> str:
    return row[index] if index < len(row) else ""


def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)
