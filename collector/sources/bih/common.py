"""Helpers shared by the Bosnian public-sector sources."""

from __future__ import annotations

import io
import re
from datetime import date, datetime, timedelta

# "01.12.2026" or "1. 12. 2026."
_DATE = re.compile(r"\b(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})\b")


def parse_date(text: str | None) -> date | None:
    m = _DATE.search(text or "")
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def iso_day(value: date | None) -> str | None:
    return value.isoformat() if value else None


def iso_noon(value: date | None) -> str | None:
    """A posting date as a timestamp: noon in Sarajevo, so it lands on the right day."""
    if not value:
        return None
    return datetime(value.year, value.month, value.day, 12).isoformat() + "+01:00"


def add_days(value: date | None, days: int) -> date | None:
    return value + timedelta(days=days) if value else None


def pdf_text(data: bytes) -> str:
    """Plain text of a PDF notice. pypdf is imported here so other sources never load it."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# Towns that put a job outside Sarajevo when they appear in the institution or the title.
_OTHER_TOWNS = re.compile(
    r"\b(mostar|bihać|bihac|tuzl|zenic|travnik|jajc|brčk|brck|livn|goražd|gorazd|široki|"
    r"siroki|orašj|orasj|konjic|cazin|velik[ao]j? kladuš|sanski|bugojn|visok|kakanj|"
    r"gračanic|gracanic|lukavac|živinic|zivinic|srebrenik|banj[aoi] luk|bijeljin|trebinj|"
    r"doboj|prijedor|istočno sarajevo|istocno sarajevo)",
    re.IGNORECASE,
)
_SARAJEVO = re.compile(
    r"\bsarajev|\bilidž|\bilidz|\bhadžić|\bhadzic|\bvogošć|\bvogosc|"
    r"\bilijaš|\bilijas|\btrnov",
    re.IGNORECASE,
)
# "Mjesto rada: Sarajevo" in a notice
_WORKPLACE = re.compile(r"mjesto\s+rada\s*[:\-]?\s*([^\n,;.]{3,40})", re.IGNORECASE)


def in_sarajevo(where: str, text: str = "") -> bool | None:
    """Is the job in Sarajevo? Judged from the institution and title (`where`), then a
    "Mjesto rada" line in the notice. None when it can't tell: every notice prints the
    agency's own Sarajevo address, so a plain mention of Sarajevo in the text proves nothing.
    """
    if _OTHER_TOWNS.search(where):
        return False
    if _SARAJEVO.search(where):
        return True
    m = _WORKPLACE.search(text)
    if m:
        return bool(_SARAJEVO.search(m.group(1))) and not _OTHER_TOWNS.search(m.group(1))
    return None
