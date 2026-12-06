"""Cut a public-sector notice down to one position, for screening (decisions #018).

A notice lists several positions, each with its own duties and special conditions, and the
general conditions, selection process and documents shared by all. Sent whole, the model
sometimes judged one position by another's requirements. `focus` keeps the shared parts and
the named position's blocks, and removes the other positions' blocks. The stored job keeps
the full notice; this only shapes what screening reads.

Two layouts:
- eKonkurs (FBiH): a list "01. <title>", then blocks "Radno mjesto 01." (duties) and
  "Radno mjesto 01:" (special conditions), each section closed by a Roman-numeral heading.
- ADS BiH: a list "1/01 <title>", then one block per position headed by the same line, with
  duties and special conditions inside, until the next heading or "Napomene za kandidate".

When the position can't be found, the notice comes back unchanged.
"""

from __future__ import annotations

import re

NOTE = "(Only this position's sections are shown; the other positions in the notice are left out.)"

_EK_LIST = r"(?m)^\s*(\d{{1,2}})\.\s*{title}"
_EK_BLOCK = re.compile(r"(?m)^\s*Radno mjesto (\d{1,2})\s*[.:]")
_SECTION = re.compile(r"(?m)^\s*(?:[IVX]{1,4}\.\s+[A-ZČĆŠĐŽ]|Posebni uslovi|Opći uslovi)")

_ADS_HEADING = re.compile(r"(?m)^\s*(\d{1,2}/\d{2})\s+\S")
_ADS_END = re.compile(r"(?m)^\s*(?:Napomen[ae]|Opći uslovi|Opšti uslovi|Opci uslovi|- )")


def _title_pattern(title: str) -> str:
    """The first words of a title, tolerant of line breaks and spacing in the PDF text."""
    words = re.findall(r"\w+", title)[:6]
    return r"\W+".join(re.escape(w) for w in words)


def focus(text: str, title: str) -> str:
    if not text or not title:
        return text
    pattern = _title_pattern(title)
    if not pattern:
        return text
    m = re.search(_EK_LIST.format(title=pattern), text, re.IGNORECASE)
    if m and _EK_BLOCK.search(text):
        return _cut(text, _ek_blocks(text), int(m.group(1)))
    m = re.search(r"(?m)^\s*(\d{1,2}/\d{2})\s+" + pattern, text, re.IGNORECASE)
    if m:
        return _cut(text, _ads_blocks(text), m.group(1))
    return text


def _ek_blocks(text: str) -> list[tuple[int, int, int]]:
    """(start, end, number) for each "Radno mjesto NN" block."""
    marks = list(_EK_BLOCK.finditer(text))
    blocks = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        section = _SECTION.search(text, m.end(), end)
        blocks.append((m.start(), section.start() if section else end, int(m.group(1))))
    return blocks


def _ads_blocks(text: str) -> list[tuple[int, int, str]]:
    """(start, end, code) for each position's block: the last heading line for each code
    (earlier ones are the list at the top)."""
    heads: dict[str, re.Match] = {}
    for m in _ADS_HEADING.finditer(text):
        heads[m.group(1)] = m
    order = sorted(heads.values(), key=lambda m: m.start())
    blocks = []
    for i, m in enumerate(order):
        end = order[i + 1].start() if i + 1 < len(order) else len(text)
        stop = _ADS_END.search(text, m.end(), end)
        blocks.append((m.start(), stop.start() if stop else end, m.group(1)))
    return blocks


def _cut(text: str, blocks: list, keep) -> str:
    if not any(key == keep for _, _, key in blocks):
        return text
    drop = [(a, b) for a, b, key in blocks if key != keep]
    if not drop:
        return text
    out, last = [], 0
    for a, b in sorted(drop):
        out.append(text[last:a])
        last = b
    out.append(text[last:])
    return NOTE + "\n\n" + re.sub(r"\n{3,}", "\n\n", "".join(out))
