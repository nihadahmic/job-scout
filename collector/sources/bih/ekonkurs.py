"""eKonkurs (ADS FBiH): civil-service competitions in the Federation of BiH, its cantons and
municipalities. Only the areas in config are searched: Kanton Sarajevo and the Federation.

Requests per run: one search POST per page (5 competitions a page) for each area, then for
each open competition its page (to find the notice PDF) and the PDF itself. The PDF is the
only place with the duties, requirements and documents, so screening needs it.

Closing date: the notice says "15 days from publication in the Official Gazette (Službene
novine FBiH)", which is not on the site. The deadline is estimated as the web posting date
plus 15 days and marked `deadline_estimated` in extra; an explicit date in the notice wins.
Internal competitions ("Interni") are open only to serving civil servants, so they are skipped.
"""

from __future__ import annotations

import html
import json
import re
from datetime import date
from typing import Any

from collector.http import Fetcher
from collector.models import Job, RawJob
from collector.sources.bih.common import (
    add_days,
    in_sarajevo,
    iso_day,
    iso_noon,
    parse_date,
    pdf_text,
)

SITE = "https://ekonkurs.adsfbih.gov.ba"
SEARCH = f"{SITE}/BS/Home/Search"
PAGE = 5  # the site returns five competitions per request
# The search form's area ids (kanton=...). 9 is Kanton Sarajevo, 13 the Federation itself.
AREAS = {9: "canton_sarajevo", 13: "federal"}
AREA_NAMES = {9: "Kanton Sarajevo", 13: "Federacija BiH"}
DEFAULT_DAYS_OPEN = 15

_CARD = re.compile(r'<div class="bg-white rounded-md shadow-sm[^"]*"')
_ID = re.compile(r'href="/BS/Home/Konkurs/(\d+)"')
_TITLE = re.compile(r'href="/BS/Home/Konkurs/\d+"[^>]*>([^<]+)</a>')
_INSTITUTION = re.compile(r'<div class="text-base text-slate-500 font-semibold[^"]*">([^<]+)</div>')
_POSTED = re.compile(r"Datum objave na web-u:\s*</span>\s*<span[^>]*>([^<]+)</span>")
_POSITION_NAME = re.compile(r'<span class="font-bold text-slate-900[^"]*">([^<]+)</span>')
_POSITION_ID = re.compile(r'data-action="position-status"[^>]*data-position-id="(\d+)"')
_TAGS = re.compile(
    r'<span class="inline-flex items-center px-3 py-1 rounded-md[^"]*">([^<]+)</span>'
)
_PDF = re.compile(r'<iframe[^>]+src="(/BS/Home/GetFajlKonkurs/\d+)"')
_FIRST_PDF = re.compile(r'href="(/BS/Home/GetFajlKonkurs/\d+)"')
_DEADLINE = re.compile(
    r"rok\s+za\s+pod(?:no)?šenje\s+prijav[a-z]*\b[^.]{0,80}?\b(?:je|do|zaključno\s+sa)\s+"
    r"(?:dana\s+)?(\d{1,2}\.\s?\d{1,2}\.\s?\d{4})",
    re.IGNORECASE,
)


def parse_date_iso(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def parse_search(page_html: str) -> list[dict[str, Any]]:
    """Competitions on one search page: id, institution, title, posting date, positions."""
    out = []
    starts = [m.start() for m in _CARD.finditer(page_html)] + [len(page_html)]
    for a, b in zip(starts, starts[1:], strict=False):
        card = page_html[a:b]
        m = _ID.search(card)
        if not m:
            continue
        names = [_clean(n) for n in _POSITION_NAME.findall(card)]
        ids = _POSITION_ID.findall(card)
        out.append(
            {
                "id": m.group(1),
                "tags": [_clean(t) for t in _TAGS.findall(card)],
                "institution": _clean((_INSTITUTION.search(card) or m).group(1)),
                "title": _clean((_TITLE.search(card) or m).group(1)),
                "posted": _clean(p.group(1)) if (p := _POSTED.search(card)) else "",
                "positions": list(zip(ids, names, strict=False))
                if ids
                else [("", n) for n in names],
            }
        )
    return out


class EKonkurs:
    name = "ekonkurs"
    skip_rules = True

    def __init__(self, client: Fetcher, config: dict[str, Any]) -> None:
        self.client = client
        self.areas = [int(a) for a in config.get("areas", list(AREAS))]
        self.max_pages = int(config.get("max_pages", 6))
        self.errors: list[str] = []
        self.today = parse_date_iso(config.get("_today")) or date.today()

    def fetch(self) -> list[RawJob]:
        competitions: dict[str, dict[str, Any]] = {}
        for area in self.areas:
            for page in range(self.max_pages):
                form = {"size": str(page * PAGE), "otvoren": "true", "kanton": str(area)}
                data = json.loads(self.client.post_text(SEARCH, data=form))
                found = parse_search(data.get("ModelString") or "")
                for comp in found:
                    comp["area"] = area
                    competitions.setdefault(comp["id"], comp)  # first area wins
                if not found or (page + 1) * PAGE >= int(data.get("ModelCount") or 0):
                    break

        raws: list[RawJob] = []
        for comp in competitions.values():
            if any(t.lower() == "interni" for t in comp["tags"]):
                continue
            try:
                comp["text"] = self._notice(comp["id"])
            except Exception as exc:  # the list entry is still worth showing
                comp["text"] = ""
                self.errors.append(f"notice {comp['id']}: {type(exc).__name__}")
            for pos_id, name in comp["positions"] or [("", comp["title"])]:
                source_id = f"{comp['id']}-{pos_id}" if pos_id else comp["id"]
                raws.append(RawJob(self.name, source_id, {"competition": comp, "position": name}))
        return raws

    def _notice(self, comp_id: str) -> str:
        page = self.client.get_text(f"{SITE}/BS/Home/Konkurs/{comp_id}")
        m = _PDF.search(page) or _FIRST_PDF.search(page)
        return pdf_text(self.client.get_bytes(SITE + m.group(1))) if m else ""

    def normalize(self, raw: RawJob) -> Job:
        comp, position = raw.payload["competition"], raw.payload["position"]
        text = comp.get("text") or ""
        posted = parse_date(comp.get("posted"))
        explicit = _DEADLINE.search(text)
        deadline = parse_date(explicit.group(1)) if explicit else None
        estimated = deadline is None and posted is not None
        if estimated:
            deadline = add_days(posted, DEFAULT_DAYS_OPEN)
            if deadline < self.today:
                # Still open, so the Official Gazette published it later than the web.
                deadline, estimated = None, False
        area = comp.get("area", 13)
        where = f"{comp['institution']} {position}"
        sarajevo = in_sarajevo(where, text)
        if sarajevo is None:
            sarajevo = area == 9  # Kanton Sarajevo bodies sit in Sarajevo
        url = f"{SITE}/BS/Home/Konkurs/{comp['id']}"
        header = f"{comp['title']}\n{comp['institution']} ({AREA_NAMES.get(area, '')})"
        return Job(
            source=self.name,
            source_id=raw.source_id,
            url=url,
            company=comp["institution"],
            title=position,
            location_text="Sarajevo, Bosnia and Herzegovina"
            if sarajevo
            else "Federation of Bosnia and Herzegovina",
            remote=False,
            posted_at=iso_noon(posted),
            description=f"{header}\n\n{text}" if text else header,
            salary_text=None,
            apply_url=url,
            extra={
                "notice": comp["title"],
                "portal": "eKonkurs (ADS FBiH)",
                "positions": len(comp.get("positions") or []),
                "deadline_estimated": estimated,
            },
            location_match="sarajevo" if sarajevo else "bih",
            sector=AREAS.get(area, "federal"),
            deadline=iso_day(deadline),
        )
