#!/usr/bin/env python3
"""Check public text for objective hazards.

The checker reads one or more text files and flags three things: an em dash,
written either as the character itself or as an HTML entity form of it; a
comment written in HTML comment syntax; and a co-author trailer, meaning the
phrase that names a co-author followed by a colon, wherever it appears in a
line, including after a bullet, a quote marker, a note marker, an indent or
other text. The words of that phrase may be separated by whitespace, including
a non-breaking space, an ASCII hyphen, an underscore, a non-breaking hyphen, a
Unicode hyphen, an en dash or a middle dot. The phrase must then be followed by
a colon, written either in its ASCII form or as the fullwidth character, and
benign prose that does not end the phrase with a colon is clean. A word
character other than the underscore directly before the phrase keeps it inside a
longer word; an underscore or any other markup before it does not hide the
phrase.

A private name list can be supplied with ``--tokens PATH``: one name per line,
read as UTF-8 with an optional byte order mark, with blank lines and lines
starting with ``#`` skipped. A name therefore cannot start with ``#``, because
such a line is a comment. A file that supplies no name, whether it is empty, a
comment only or separators only, is a usage error rather than a silent empty
list. A name matches case-insensitively as whole words, with hyphens and
whitespace acting as word separators, and across lines that a reader sees as one
paragraph. A list marker starts a paragraph, and an indented or lazy line
continues that item until a block ends it. A heading or an indented code block at
the start of an item is a block of its own, so a line after it is a new
paragraph. Consecutive quote lines form one quote paragraph: the quote markers,
including spaced nested ones, are not part of the matched text, and a quoted
blank line, list item, heading, fence, table row or thematic break ends that
paragraph. A non-quote line also ends it. A blank line, a new list item including
a nested one, a quote line that does not continue a quote, a heading, a fence, a
table row, a thematic break or a setext underline ends a paragraph. A fence is up
to three spaces, then three or more backticks with no backtick in the info string
or three or more tildes; an inline backtick span is ordinary text. A thematic
break is three or more of one dash, star or underscore, spaces allowed between,
or a setext underline of equals signs. Tabs are expanded at four-column stops
only to read indentation and block markers, while the matched text stays as
written. A name therefore does not span two separate items or a block boundary.
The list is optional,
and the checker adds no vocabulary of its own: it ships objective checks only.
Whether a later change adds a name list or a word alternation is a review
property rather than something this file can prove, because a vocabulary can be
spelled in shapes that a source scan cannot enumerate. That limit is recorded
here, not enforced by the checker.

Text is scanned as written, apart from one leading byte order mark, which is
dropped before scanning so that it cannot join a heading to the line below. A
line ends only at a newline, so a form feed, a next-line control, a line
separator or any other character that a general line split would break on stays
inside its line: the reported line number is the line number of the file, and a
paragraph is not cut where the file has none. A URL, a code span and a fenced
code block are not treated differently from any other text, so a match inside
one is reported like any other match.

The exit status is 0 when every file is clean, 2 when any line is flagged,
printed as ``path:line: reason``, and 1 for a usage error. Every input problem,
including a missing, unreadable, directory or non-UTF-8 file, is reported on
standard error without a traceback.

The checker is advisory until a workflow invokes it.

Usage::

    python scripts/check_public_text.py BODY.md
    python scripts/check_public_text.py --tokens private-names.txt BODY.md
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

EM_DASH = "\u2014"

# The entity and numeric spellings of the em dash count as the character. A
# hexadecimal reference may use either case, and a reference may pad with
# leading zeroes.
EM_DASH_ENTITY = re.compile(r"(?i)&(?:mdash|#0*8212|#x0*2014);")

# An HTML comment, written as the opening marker anywhere in a line. The marker
# is assembled from its two halves so that this source stays clean when the
# checker is run over itself.
COMMENT_OPEN = "<!" + "--"

# A co-author trailer: the phrase naming a co-author, then a colon. Any list,
# quote or note marker before it is ordinary text, so the phrase itself is the
# whole rule. The left edge refuses any word character except the underscore,
# so an underscore or other markup before the phrase does not hide it while a
# phrase inside a longer word stays clean. The words of the phrase may be joined
# by whitespace, an ASCII hyphen, an underscore, a non-breaking hyphen, a
# Unicode hyphen, an en dash or a middle dot. ``\s`` already matches the
# non-breaking space, so it is not named a second time here. The colon may be
# written in its ASCII form or as the fullwidth character.
_SEPARATOR = r"[\s\-_\u2010\u2011\u2013\u00b7]+"
TRAILER = re.compile(
    r"(?i)(?<![^\W_])co" + _SEPARATOR + r"authored" + _SEPARATOR + r"by\s*[:\uff1a]"
)

# Whole words: neither neighbour is a letter, digit or underscore. A hyphen is
# a separator, so a hyphenated name is read as its words.
LEFT_EDGE = r"(?<!\w)"
RIGHT_EDGE = r"(?!\w)"

# A paragraph starts at one of the block markers below. A list marker starts a
# list item, and any indented or lazy line continues that item until a block
# marker, a blank line or the end of the text. A heading or an indented code
# block at the start of an item is a block of its own, so the line after it is a
# new paragraph. Consecutive quote lines form one quote paragraph and their
# markers, including spaced nested ones, are stripped before matching; inner
# blocks end that quote paragraph. Tabs are expanded at four-column stops only to
# read indentation and block markers, while the text that is matched stays as
# written. A heading, a fence, a table row, a thematic break and a setext
# underline each start a paragraph of their own.
_LIST_ITEM = re.compile(r"^(?P<indent>\s*)(?P<marker>[-*+]|\d+[.)])(?P<gap>\s+)")
_QUOTE = re.compile(r"^\s*>")
_QUOTE_PREFIX = re.compile(r"^(?:\s*>\s?)+")
_TABLE_ROW = re.compile(r"^\s*\|")
_HEADING = re.compile(r"^\s{0,3}#{1,6}(?:\s|$)")
# A real fence is up to three spaces, then three or more backticks with no
# backtick in the info string, or three or more tildes with anything after. A
# closing fence has only spaces after its marker, which both forms accept. A
# backtick run with another backtick later in the line is an inline span.
_FENCE = re.compile(r"^ {0,3}(?:`{3,}[^`]*|~{3,}.*)$")
# A thematic break is three or more of one character, spaces allowed between,
# or a setext underline of one or more equals signs.
_THEMATIC = re.compile(
    r"^ {0,3}(?:(?: *-){3,} *|(?: *\*){3,} *|(?: *_){3,} *|=+ *)$"
)


class UsageError(Exception):
    """A command-line or input problem, reported with exit status 1."""


class _Parser(argparse.ArgumentParser):
    """Map argparse's error exit status 2 to this checker's usage status 1."""

    def error(self, message: str) -> None:
        raise UsageError(message)


def _name_pattern(name: str) -> re.Pattern[str] | None:
    """Compile one name as whole words, any case, hyphens or gaps between."""
    parts = [
        re.escape(part) for part in re.split(r"[\s\-]+", name.strip()) if part
    ]
    if not parts:
        return None
    joined = r"[\s\-]+".join(parts)
    return re.compile(LEFT_EDGE + joined + RIGHT_EDGE, re.IGNORECASE)


def _lines(text: str) -> list[str]:
    """Split text into lines at a newline only.

    A general line split also breaks on a form feed, a next-line control, a line
    separator and other control characters, so one written line is read as
    several: a reported number would not match the file, and a paragraph would
    be cut where the file has none. Here a carriage return is normalised first
    and only a newline splits, so a line is a line for this checker.
    """
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _load_names(path: Path) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Read the private name list, one name per line, skipping blanks and notes.

    The file is read as UTF-8 with an optional byte order mark, so a mark
    cannot hide the first name. A list that names nothing is a usage error,
    because an operator who supplies a list expects it to guard something.
    """
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise UsageError(f"cannot read {path}: {exc}") from exc
    names = []
    for raw in _lines(text):
        name = raw.strip()
        if not name or name.startswith("#"):
            continue
        pattern = _name_pattern(name)
        if pattern is not None:
            names.append((name, pattern))
    if not names:
        raise UsageError(f"{path} names nothing, so the list would guard nothing")
    return tuple(names)


def _paragraphs(lines: list[str]) -> list[list[tuple[int, str]]]:
    """Group lines into paragraphs, keeping each line's number.

    A blank line ends a paragraph. A list marker starts a paragraph, and a lazy
    or indented line continues that item until a block marker ends it. A heading
    or an indented code block at the start of an item is a block of its own, so
    the line after it is a new paragraph. Consecutive quote lines form one quote
    paragraph whose inner blocks end it; their markers, including spaced nested
    ones, are stripped before matching. Tabs are expanded at four-column stops
    only to read indentation and block markers. A heading, fence, table row,
    thematic break or setext underline is a paragraph of its own, so a name never
    spans two separate items or a block boundary.
    """
    groups: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    kind: str | None = None
    in_quote = False

    def close() -> None:
        nonlocal current, kind
        if current:
            groups.append(current)
            current = []
        kind = None

    def add(number: int, text: str, content: str) -> None:
        """Add one line, choosing a block from its expanded content."""
        nonlocal current, kind
        if not content.strip():
            close()
            return
        item = _LIST_ITEM.match(content)
        if item is not None:
            close()
            heading = _HEADING.match(content[item.end() :])
            code_block = item.end() - (item.end("marker") + 1) >= 4
            if heading or code_block:
                groups.append([(number, text)])
            else:
                current = [(number, text)]
                kind = "list"
            return
        if _THEMATIC.match(content) or _FENCE.match(content):
            close()
            groups.append([(number, text)])
            return
        if _HEADING.match(content) or _TABLE_ROW.match(content):
            close()
            groups.append([(number, text)])
            return
        current.append((number, text))
        kind = "text"

    for number, line in enumerate(lines, 1):
        expanded = line.expandtabs(4)
        if _QUOTE.match(expanded):
            if not in_quote:
                close()
                in_quote = True
            add(
                number,
                _QUOTE_PREFIX.sub("", line, count=1),
                _QUOTE_PREFIX.sub("", expanded, count=1),
            )
            continue
        if in_quote:
            close()
            in_quote = False
        add(number, line, expanded)
    close()
    return groups


def _add(flagged: dict[int, list[str]], number: int, reason: str) -> None:
    """Record a reason once for a line."""
    reasons = flagged.setdefault(number, [])
    if reason not in reasons:
        reasons.append(reason)


def _name_findings(
    lines: list[str], names: tuple[tuple[str, re.Pattern[str]], ...]
) -> dict[int, list[str]]:
    """Match each name across every paragraph and name the starting line."""
    flagged: dict[int, list[str]] = {}
    for group in _paragraphs(lines):
        joined = " ".join(line for _, line in group)
        starts = []
        offset = 0
        for number, line in group:
            starts.append((offset, number))
            offset += len(line) + 1
        for name, pattern in names:
            for match in pattern.finditer(joined):
                number = starts[0][1]
                for start, candidate in starts:
                    if start <= match.start():
                        number = candidate
                _add(flagged, number, f"blocked name: {name}")
    return flagged


def _scan(
    text: str, names: tuple[tuple[str, re.Pattern[str]], ...]
) -> dict[int, list[str]]:
    """Return every flagged line with its reasons, in a stable order."""
    lines = _lines(text)
    flagged = _name_findings(lines, names)
    for number, line in enumerate(lines, 1):
        if EM_DASH in line or EM_DASH_ENTITY.search(line):
            _add(flagged, number, "em dash")
        if COMMENT_OPEN in line:
            _add(flagged, number, "HTML comment")
        if TRAILER.search(line):
            _add(flagged, number, "co-author trailer")
    return flagged


def _read(path: Path) -> str:
    """Read one text file, turning every read failure into a usage error.

    One leading byte order mark is dropped, so it cannot join the first line to
    the line below. Any other byte order mark stays where it is written.
    """
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise UsageError(f"cannot read {path}: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(
        description=(
            "Flag em dashes, HTML comments, co-author trailers and optional "
            "private names in text files."
        )
    )
    parser.add_argument(
        "--tokens",
        type=Path,
        metavar="PATH",
        help="optional private name list, one name per line",
    )
    parser.add_argument(
        "paths", nargs="+", type=Path, metavar="PATH", help="text file to check"
    )
    try:
        args = parser.parse_args(argv)
        names = _load_names(args.tokens) if args.tokens is not None else ()
        texts = [(path, _read(path)) for path in args.paths]
    except UsageError as exc:
        parser.print_usage(sys.stderr)
        print(f"{parser.prog}: error: {exc}", file=sys.stderr)
        return 1
    flagged = 0
    for path, text in texts:
        findings = _scan(text, names)
        for number in sorted(findings):
            print(f"{path}:{number}: {'; '.join(findings[number])}")
            flagged += 1
    return 2 if flagged else 0


if __name__ == "__main__":
    raise SystemExit(main())
