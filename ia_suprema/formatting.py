from __future__ import annotations

import re
import textwrap


_INLINE_MARKERS = (
    ("***", ("md_bold", "md_italic")),
    ("___", ("md_bold", "md_italic")),
    ("**", ("md_bold",)),
    ("__", ("md_bold",)),
    (chr(96), ("md_code",)),
    ("*", ("md_italic",)),
    ("_", ("md_italic",)),
)


def _boundary(char: str) -> bool:
    return not (char.isalnum() or char == "_")


def _is_opening(
    text: str, index: int, marker: str, *, allow_empty: bool = False
) -> bool:
    after = index + len(marker)
    if after >= len(text):
        return allow_empty
    if text[after].isspace():
        return False
    before_char = text[index - 1] if index else ""
    return not before_char or _boundary(before_char)


def _is_closing(text: str, index: int, marker: str) -> bool:
    if index <= 0 or text[index - 1].isspace():
        return False
    after = index + len(marker)
    return after >= len(text) or _boundary(text[after])


def _append(parts: list[tuple[str, tuple[str, ...]]], value: str,
            tags: tuple[str, ...]) -> None:
    if not value:
        return
    if parts and parts[-1][1] == tags:
        previous, previous_tags = parts[-1]
        parts[-1] = (previous + value, previous_tags)
    else:
        parts.append((value, tags))


def _inline_segments(text: str, *, streaming: bool = False,
                     inherited: tuple[str, ...] = ()) -> list[tuple[str, tuple[str, ...]]]:
    parts: list[tuple[str, tuple[str, ...]]] = []
    cursor = 0

    while cursor < len(text):
        if "md_code" not in inherited:
            link = re.search(r"(!?)\[([^\]]+)\]\(([^)]+)\)", text[cursor:])
            if link:
                opening_index = None
                for index in range(cursor, len(text)):
                    for marker, _tags in _INLINE_MARKERS:
                        if text.startswith(marker, index) and _is_opening(
                            text, index, marker, allow_empty=streaming,
                        ):
                            opening_index = index
                            break
                    if opening_index is not None:
                        break
                link_index = cursor + link.start()
                if opening_index is None or link_index <= opening_index:
                    _append(parts, text[cursor:link_index], inherited)
                    label, url = link.group(2), link.group(3)
                    visible = f"{label} [imagem: {url}]" if link.group(1) else f"{label} <{url}>"
                    _append(parts, visible, inherited + ("md_link",))
                    cursor = cursor + link.end()
                    continue

        opening = None
        for index in range(cursor, len(text)):
            for marker, tags in _INLINE_MARKERS:
                if text.startswith(marker, index) and _is_opening(text, index, marker, allow_empty=streaming):
                    opening = (index, marker, tags)
                    break
            if opening:
                break

        if opening is None:
            _append(parts, text[cursor:], inherited)
            break

        index, marker, tags = opening
        _append(parts, text[cursor:index], inherited)

        closing = -1
        search_from = index + len(marker)
        while True:
            candidate = text.find(marker, search_from)
            if candidate < 0:
                break
            if _is_closing(text, candidate, marker):
                closing = candidate
                break
            search_from = candidate + len(marker)

        combined = inherited + tags
        if closing >= 0:
            inner = text[index + len(marker):closing]
            for value, inner_tags in _inline_segments(inner, streaming=streaming, inherited=combined):
                _append(parts, value, inner_tags)
            cursor = closing + len(marker)
        elif streaming:
            inner = text[index + len(marker):]
            for value, inner_tags in _inline_segments(inner, streaming=True, inherited=combined):
                _append(parts, value, inner_tags)
            break
        else:
            _append(parts, marker, inherited)
            cursor = index + len(marker)

    return parts



def _table_cells(line: str) -> list[str]:
    value = line.strip()
    if value.startswith("|"):
        value = value[1:]
    if value.endswith("|"):
        value = value[:-1]
    return [cell.strip() for cell in value.split("|")]


def _is_table_delimiter(line: str) -> bool:
    cells = _table_cells(line)
    return bool(cells) and all(
        re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) is not None
        for cell in cells
    )


def _render_table(rows: list[list[str]], width: int) -> list[tuple[str, tuple[str, ...]]]:
    if not rows:
        return []
    columns = max(len(row) for row in rows)
    rows = [row + [""] * (columns - len(row)) for row in rows]
    available = max(columns * 3, width - (3 * columns + 1))
    widths = [max(3, min(40, max(len(row[col]) for row in rows))) for col in range(columns)]
    while sum(widths) > available:
        candidates = [i for i, size in enumerate(widths) if size > 3]
        if not candidates:
            break
        widest = max(candidates, key=lambda i: widths[i])
        widths[widest] -= 1

    output: list[tuple[str, tuple[str, ...]]] = []

    def emit(row: list[str], heading: bool = False) -> None:
        wrapped = [
            textwrap.wrap(cell, width=widths[i], break_long_words=True, break_on_hyphens=False)
            or [""]
            for i, cell in enumerate(row)
        ]
        for line_no in range(max(map(len, wrapped))):
            cells = [
                (wrapped[i][line_no] if line_no < len(wrapped[i]) else "").ljust(widths[i])
                for i in range(columns)
            ]
            _append(output, "│ " + " │ ".join(cells) + " │",
                    ("md_heading",) if heading else ())
            _append(output, "\n", ())

    emit(rows[0], heading=True)
    _append(output, "├" + "┼".join("─" * (size + 2) for size in widths) + "┤", ("md_rule",))
    _append(output, "\n", ())
    for row in rows[1:]:
        emit(row)
    return output


def markdown_segments(text: str, *, streaming: bool = False, width: int = 100) -> list[tuple[str, tuple[str, ...]]]:
    """Return visible Markdown chunks with tags for the terminal renderer."""
    result: list[tuple[str, tuple[str, ...]]] = []
    in_code_block = False

    raw_lines = text.splitlines(keepends=True)
    line_index = 0
    while line_index < len(raw_lines):
        raw_line = raw_lines[line_index]
        has_newline = raw_line.endswith("\n")
        line = raw_line[:-1] if has_newline else raw_line
        if line.endswith("\r"):
            line = line[:-1]

        if (
            not in_code_block
            and "|" in line
            and line_index + 1 < len(raw_lines)
            and "|" in raw_lines[line_index + 1]
            and _is_table_delimiter(raw_lines[line_index + 1].rstrip("\r\n"))
        ):
            header_cells = _table_cells(line)
            delimiter_cells = _table_cells(raw_lines[line_index + 1])
            if len(header_cells) == len(delimiter_cells):
                table_rows = [header_cells]
                line_index += 2
                while line_index < len(raw_lines):
                    candidate = raw_lines[line_index].rstrip("\r\n")
                    if "|" not in candidate or candidate.lstrip().startswith(chr(96) * 3):
                        break
                    table_rows.append(_table_cells(candidate))
                    line_index += 1
                for value, tags in _render_table(table_rows, max(12, width)):
                    _append(result, value, tags)
                continue

        if re.match(r"^\s{0,3}" + chr(96) * 3, line):
            in_code_block = not in_code_block
            line_index += 1
            continue

        if in_code_block:
            _append(result, line, ("md_code",))
            if has_newline:
                _append(result, "\n", ("md_code",))
            line_index += 1
            continue

        block_tags: tuple[str, ...] = ()
        content = line

        heading = re.match(r"^\s{0,3}(#{1,6})\s+(.*)$", content)
        quote = re.match(r"^\s{0,3}>\s?(.*)$", content)
        bullet = re.match(r"^(\s*)([-+*])\s+(.*)$", content)
        numbered = re.match(r"^(\s*)(\d+[.)])\s+(.*)$", content)

        if re.match(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$", content):
            _append(result, "────────", ("md_rule",))
            if has_newline:
                _append(result, "\n", ())
            line_index += 1
            continue
        if heading:
            content = heading.group(2)
            block_tags = ("md_heading",)
        elif quote:
            content = quote.group(1)
            block_tags = ("md_quote",)
        elif bullet:
            content = bullet.group(3)
            _append(result, bullet.group(1) + "• ", ("md_list",))
            block_tags = ("md_list",)
        elif numbered:
            content = numbered.group(3)
            _append(result, numbered.group(1) + numbered.group(2) + " ", ("md_list",))

        for value, inline_tags in _inline_segments(content, streaming=streaming):
            _append(result, value, block_tags + inline_tags)
        if has_newline:
            _append(result, "\n", block_tags)
        line_index += 1

    return result


def speech_text(markdown: str) -> str:
    """Convert common Markdown to plain Portuguese text for speech synthesis."""
    text = markdown.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    tick = chr(96)
    text = text.replace(tick * 3, "")
    text = re.sub(tick + r"([^" + tick + r"]+)" + tick, r"\1", text)
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s{0,3}>\s?", "", text)
    text = re.sub(r"(?m)^(\s*)(?:[-+*]|\d+[.)])\s+", r"\1", text)
    text = text.replace("*", "").replace("~~", "")
    text = re.sub(r"(?<!\w)_{1,3}|_{1,3}(?!\w)", "", text)
    text = re.sub(r"(?m)^\s*[-_|]{3,}\s*$", "", text)
    text = text.replace("|", ", ")
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"(?<=[.!?])\n+", " ", text)
    text = re.sub(r"(?<![.!?])\n+", ". ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()
