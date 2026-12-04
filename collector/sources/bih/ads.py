"""ADS BiH: vacancies in the institutions of Bosnia and Herzegovina (state level).

The site (www.ads.gov.ba) is an Angular app over a public JSON API. One POST lists open
vacancies with their full text and closing date; nothing else is fetched. Internal
vacancies ("Interni oglas") are open only to serving civil servants, so they are skipped.

One job per position: a vacancy notice lists its positions as "1/01 Stručni savjetnik ...".
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from collector.http import Fetcher
from collector.models import Job, RawJob
from collector.sources.bih.common import in_sarajevo
from collector.text import html_to_text

API = "https://api.ads.gov.ba/Api/Vacancies/GetList"
SITE = "https://www.ads.gov.ba"
PAGE_SIZE = 50
_POSITION = re.compile(r"^\s*(\d{1,2}/\d{1,3})\.?\s+(.+?)\s*$")
_INSTITUTION = re.compile(r"\s(?:u|pri)\s+([A-ZČĆŠĐŽ].+)$")


class AdsBih:
    name = "ads_bih"
    skip_rules = True

    def __init__(self, client: Fetcher, config: dict[str, Any]) -> None:
        self.client = client
        self.max_pages = int(config.get("max_pages", 4))
        self.today = config.get("_today") or date.today().isoformat()

    def fetch(self) -> list[RawJob]:
        raws: list[RawJob] = []
        for page in range(1, self.max_pages + 1):
            body = {
                "pageNumber": page,
                "pageSize": PAGE_SIZE,
                "searchByDeadlineFrom": f"{self.today}T00:00:00",
            }
            data = json.loads(self.client.post_text(API, json=body))
            records = data.get("records") or []
            for rec in records:
                if re.match(r"\s*interni\b", rec.get("name") or "", re.IGNORECASE):
                    continue
                raws.extend(_positions(rec))
            if page * PAGE_SIZE >= int(data.get("total") or 0) or not records:
                break
        return raws

    def normalize(self, raw: RawJob) -> Job:
        rec, position = raw.payload["vacancy"], raw.payload["position"]
        notice = re.sub(r"\s+", " ", rec.get("name") or "").strip()
        m = _INSTITUTION.search(notice)
        institution = m.group(1) if m else "Institucije Bosne i Hercegovine"
        text = html_to_text(rec.get("content"))
        sarajevo = in_sarajevo(f"{institution} {position}", text)
        url = f"{SITE}/vacancies/{rec['id']}/{rec.get('relativeUrl') or ''}".rstrip("/")
        return Job(
            source=self.name,
            source_id=raw.source_id,
            url=url,
            company=institution,
            title=position,
            location_text="Sarajevo, Bosnia and Herzegovina"
            if sarajevo
            else "Bosnia and Herzegovina (see notice for the town)",
            remote=False,
            posted_at=rec.get("visibleFrom"),
            description=f"{notice}\n\n{text}",
            salary_text=None,
            apply_url=url,
            extra={"notice": notice, "portal": "ADS BiH"},
            location_match="sarajevo" if sarajevo else "bih",
            sector="state",
            deadline=(rec.get("deadline") or "")[:10] or None,
        )


def _positions(rec: dict[str, Any]) -> list[RawJob]:
    found = []
    for line in html_to_text(rec.get("shortDescription")).splitlines():
        m = _POSITION.match(line)
        if m:
            found.append((m.group(1), m.group(2)))
    if not found:  # a notice for a single post, or a format we don't know: one job
        title = re.sub(r"\s+", " ", rec.get("name") or "").strip()
        found = [("", title)]
    return [
        RawJob(
            AdsBih.name,
            f"{rec['id']}-{code}" if code else str(rec["id"]),
            {"vacancy": rec, "position": name},
        )
        for code, name in found
    ]
