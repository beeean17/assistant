"""Turn agent Markdown into card blocks.

Pure functions, no Discord imports. A card is a list of blocks: text (Discord
renders Markdown inside it) and dividers. Only block structure is rewritten:
headings open sections, rules become dividers, and tables become aligned
tables in a fixed-width code block (wide tables become labelled rows instead).
A schedule (a run of time-range lines, or a table whose first column holds
time ranges) is drawn as a day grid: one row per 30 minutes, with each entry
filling the rows it spans. Everything else is passed through as the source
text, so inline Markdown, lists and code fences reach Discord unchanged.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from markdown_it import MarkdownIt

# Discord limits for one Components V2 message.
MAX_TEXT_CHARS = 4000
MAX_COMPONENTS = 40

# Widest aligned table, in display columns (wide characters count as two).
# Phones wrap longer code-block lines, which breaks the alignment; a wider
# table is written as labelled rows instead.
MAX_TABLE_WIDTH = 40
COLUMN_GAP = 2

# Day grid: minutes per row, and the most rows one grid may have (24 hours).
# A schedule that does not fit (overlapping entries, longer span) is written as
# an aligned table instead.
SLOT_MINUTES = 30
MAX_GRID_ROWS = 48
_DAY = 24 * 60
_GRID_PREFIX_WIDTH = 8  # "HH:MM " + bar + " "

# In the labelled-row fallback a row is written on one line when its
# "label value" pairs fit this display width; otherwise as a bullet list.
ROW_LINE_WIDTH = 44

_TIME_RANGE = re.compile(
    r"^(?P<lead>[ \t]*(?:[-*+][ \t]+|\d+[.)][ \t]+)?)"
    r"(?P<start>\d{1,2}:\d{2})[ \t]*[~\-–—][ \t]*(?P<end>\d{1,2}:\d{2})(?=\s|$)",
    re.MULTILINE,
)

_WHOLE_TIME_RANGE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*[~\-–—]\s*(\d{1,2}):(\d{2})\s*$")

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
    boxed: bool = False  # an aligned table: set apart from the text before it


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

    def add(text: str, boxed: bool) -> None:
        # An aligned table is divided from the text that introduces it.
        if boxed and parts and not parts[-1][1]:
            divide()
        parts.append((text, False))

    for seg in _segments(markdown):
        if seg.kind == "rule":
            divide()
        elif seg.kind == "heading":
            # A new section gets a divider, unless it directly follows a heading.
            if seg.level <= 3 and not (parts and parts[-1][1]):
                divide()
            parts.append((_heading(seg.text, seg.level), True))
        elif seg.kind == "text":
            for text, boxed in _timeline_parts(seg.text):
                add(text, boxed)
        else:  # table (already rendered) or code
            add(seg.text, seg.boxed)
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
            text, boxed = _table(tokens[i:close])
            segments.append(_Segment("table", text, boxed=boxed))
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
    """Put a leading ``HH:MM~HH:MM`` in inline code so a lone timeline line stands out."""
    return _TIME_RANGE.sub(lambda m: f"{m['lead']}`{m['start']}~{m['end']}`", text)


def _timeline_parts(text: str) -> list[tuple[str, bool]]:
    """Split text into (part, boxed): a run of two or more time-range lines
    becomes a day grid (or an aligned table when it does not fit a grid), the
    rest stays text."""
    parts: list[tuple[str, bool]] = []
    plain: list[str] = []
    run: list[list[str]] = []
    run_source: list[str] = []

    def end_plain() -> None:
        if plain:
            parts.append((_mark_time_ranges("\n".join(plain)), False))
            plain.clear()

    def end_run() -> None:
        table = (_day_grid(run) or _aligned(run)) if len(run) >= 2 else None
        if table is None:
            plain.extend(run_source)
        else:
            end_plain()
            parts.append((table, True))
        run.clear()
        run_source.clear()

    for line in text.split("\n"):
        match = _TIME_RANGE.match(line)
        if match:
            run.append([f"{match['start']}~{match['end']}", _plain(line[match.end():])])
            run_source.append(line)
        else:
            end_run()
            plain.append(line)
    end_run()
    end_plain()
    return parts


def _table(tokens: list) -> tuple[str, bool]:
    """Render a table as (text, boxed): aligned in a code block when it is narrow
    enough, otherwise one labelled group per row (the first cell is the label)."""
    rows: list[list[str]] = []
    plain_rows: list[list[str]] = []
    for index, token in enumerate(tokens):
        if token.type == "tr_open":
            rows.append([])
            plain_rows.append([])
        elif token.type in ("th_open", "td_open"):
            cell = tokens[index + 1]
            rows[-1].append(cell.content.strip())
            plain_rows[-1].append(_plain_tokens(cell.children or []))
    if not rows:
        return "", False
    body = plain_rows[1:]
    if body and all(row and _WHOLE_TIME_RANGE.match(row[0]) for row in body):
        grid = _day_grid([[row[0], " · ".join(c for c in row[1:] if c)] for row in body])
        if grid is not None:
            return grid, True
    aligned = _aligned(plain_rows)
    if aligned is not None:
        return aligned, True
    return _labelled_rows(rows), False


def _aligned(rows: list[list[str]]) -> str | None:
    """Rows as left-aligned columns in a code block, or None when too wide."""
    columns = max(len(row) for row in rows)
    cells = [[_code_safe(c) for c in row] + [""] * (columns - len(row)) for row in rows]
    widths = [max(_width(row[n]) for row in cells) for n in range(columns)]
    if sum(widths) + COLUMN_GAP * (columns - 1) > MAX_TABLE_WIDTH:
        return None
    gap = " " * COLUMN_GAP
    lines = [
        gap.join(c + " " * (w - _width(c)) for c, w in zip(row, widths)).rstrip()
        for row in cells
    ]
    return "```\n" + "\n".join(lines) + "\n```"


def _day_grid(entries: list[list[str]]) -> str | None:
    """Entries ``[time range, title]`` in day order as a vertical time grid.

    One row per SLOT_MINUTES. An entry fills the rows it spans (start rounded
    down, end rounded up, at least one row); its first row carries the exact
    start time and the title, its second row the exact range. Rows without an
    entry are free time. Times run forward: a time earlier than the one before
    it, or an end not after its start, is on the next day. Returns None when
    the entries overlap or the grid would be too long.
    """
    spans: list[tuple[int, int, str, str]] = []  # (start, end, range label, title)
    offset = 0
    previous_start = -1
    for time_range, title in entries:
        match = _WHOLE_TIME_RANGE.match(time_range)
        if not match:
            return None
        h1, m1, h2, m2 = (int(g) for g in match.groups())
        if h1 > 24 or h2 > 24 or m1 > 59 or m2 > 59:
            return None
        start = h1 * 60 + m1 + offset
        if start < previous_start:
            offset += _DAY
            start += _DAY
        end = h2 * 60 + m2 + offset
        if end <= start:
            end += _DAY
        previous_start = start
        spans.append((start, end, f"{h1:02d}:{m1:02d}~{h2:02d}:{m2:02d}", title))
    if not spans:
        return None

    first_slot = spans[0][0] // SLOT_MINUTES
    last_slot = max(-(-end // SLOT_MINUTES) for _, end, _, _ in spans)
    row_count = last_slot - first_slot
    if row_count > MAX_GRID_ROWS:
        return None
    bars = ["·"] * row_count
    labels = [""] * row_count
    notes = [""] * row_count
    taken = [False] * row_count
    title_width = MAX_TABLE_WIDTH - _GRID_PREFIX_WIDTH
    for start, end, label, title in spans:
        top = start // SLOT_MINUTES - first_slot
        bottom = max(-(-end // SLOT_MINUTES) - first_slot, top + 1)
        if any(taken[top:bottom]):
            return None  # overlapping entries cannot share one column
        for row in range(top, bottom):
            taken[row] = True
            bars[row] = "┃"
        labels[top] = _clock(start)
        if bottom - top == 1:
            bars[top] = "■"
            notes[top] = _fit(title, title_width - len(label) - 1) + " " + label if title else label
        else:
            bars[top], bars[bottom - 1] = "┏", "┗"
            notes[top] = _fit(title, title_width)
            notes[top + 1] = label
    lines = []
    for row in range(row_count):
        minute = (first_slot + row) * SLOT_MINUTES
        label = labels[row] or (_clock(minute) if minute % 60 == 0 else "")
        lines.append(f"{label:<5} {bars[row]} {_code_safe(notes[row])}".rstrip())
    return "```\n" + "\n".join(lines) + "\n```"


def _clock(minute: int) -> str:
    minute %= _DAY
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _fit(text: str, width: int) -> str:
    """Cut text to a display width, marking the cut with an ellipsis."""
    if _width(text) <= width:
        return text
    out = ""
    for ch in text:
        if _width(out + ch) > width - 1:
            break
        out += ch
    return out.rstrip() + "…"


def _labelled_rows(rows: list[list[str]]) -> str:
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


def _plain(inline_markdown: str) -> str:
    """Inline Markdown as plain text (a code block does not render markup)."""
    tokens = _parser.parseInline(inline_markdown.strip())
    return _plain_tokens(tokens[0].children or []) if tokens else ""


def _plain_tokens(children: list) -> str:
    out = []
    for child in children:
        if child.type in ("text", "code_inline", "image"):
            out.append(child.content)
        elif child.type in ("softbreak", "hardbreak"):
            out.append(" ")
    return " ".join("".join(out).split())


def _code_safe(text: str) -> str:
    return text.replace("`", "'")


def _cell(row: list[str], index: int) -> str:
    return row[index] if index < len(row) else ""


def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)
