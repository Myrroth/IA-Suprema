from __future__ import annotations

import re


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


def markdown_segments(text: str, *, streaming: bool = False) -> list[tuple[str, tuple[str, ...]]]:
    """Return visible text chunks paired with Tk Text style tags."""
    result: list[tuple[str, tuple[str, ...]]] = []
    in_code_block = False

    for raw_line in text.splitlines(keepends=True):
        has_newline = raw_line.endswith("\n")
        line = raw_line[:-1] if has_newline else raw_line
        if line.endswith("\r"):
            line = line[:-1]

        if re.match(r"^\s{0,3}" + chr(96) * 3, line):
            in_code_block = not in_code_block
            continue

        if in_code_block:
            _append(result, line, ("md_code",))
            if has_newline:
                _append(result, "\n", ("md_code",))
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
