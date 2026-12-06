"""Bosnian public-sector sources: ADS BiH (state) and eKonkurs (Federation, Kanton Sarajevo)."""

import json
from datetime import date
from pathlib import Path

import pytest

from collector.models import Job
from collector.prefilter import Verdict
from collector.refilter import refilter
from collector.run import prefilter_check
from collector.sources import RULE_FREE
from collector.sources.bih import ekonkurs
from collector.sources.bih.ads import AdsBih
from collector.sources.bih.common import in_sarajevo, parse_date
from collector.sources.bih.ekonkurs import EKonkurs, parse_search
from collector.sources.bih.focus import NOTE, focus

FIXTURES = Path(__file__).parent / "fixtures"

NOTICE = """JAVNI KONKURS za popunu radnih mjesta državnih službenika u Općini Stari Grad Sarajevo
I. RADNA MJESTA
01. Stručni savjetnik za lokalni i integrisani razvoj - 1 (jedan) izvršilac;
IX. ROK ZA PODNOŠENJE PRIJAVE
Rok za podošenje prijave je 15 (petnaest) dana od dana objave javnog konkursa u
"Službenim novinama Federacije BiH"."""


class PortalClient:
    """Stands in for HttpClient on the two portals; records every request."""

    def __init__(self):
        self.calls = []

    def post_text(self, url, data=None, json=None):
        self.calls.append(("POST", url, data or json))
        if "ads.gov.ba" in url:
            return (FIXTURES / "ads_bih_list.json").read_text()
        return (FIXTURES / "ekonkurs_search.json").read_text()

    def get_text(self, url, params=None):
        self.calls.append(("GET", url, None))
        return (FIXTURES / "ekonkurs_konkurs.html").read_text()

    def get_bytes(self, url):
        self.calls.append(("GET", url, None))
        return b"%PDF"


@pytest.fixture
def no_pdf(monkeypatch):
    monkeypatch.setattr(ekonkurs, "pdf_text", lambda data: NOTICE)


def test_ads_lists_open_vacancies_one_job_per_position():
    client = PortalClient()
    source = AdsBih(client, {"_today": "2026-12-04"})
    jobs = [source.normalize(r) for r in source.fetch()]

    method, _, body = client.calls[0]
    assert method == "POST" and body["searchByDeadlineFrom"] == "2026-12-04T00:00:00"
    assert len(client.calls) == 1  # everything comes in the list: no page per vacancy
    first = jobs[0]
    assert first.title.startswith("Stručni savjetnik za biološka")
    assert first.company.startswith("Agenciji za forenzička")
    assert first.sector == "state" and first.deadline == "2026-12-11"
    assert first.remote is False and first.url.startswith("https://www.ads.gov.ba/vacancies/")
    assert len({j.id for j in jobs}) == len(jobs)  # positions of one notice get their own ids


def test_ads_skips_internal_vacancies():
    rec = json.loads((FIXTURES / "ads_bih_list.json").read_text())["records"][0]
    internal = {**rec, "name": "Interni oglas za popunjavanje radnih mjesta"}

    class OneInternal(PortalClient):
        def post_text(self, url, data=None, json=None):
            import json as j

            return j.dumps({"total": 1, "records": [internal]})

    assert AdsBih(OneInternal(), {}).fetch() == []


def test_ekonkurs_parses_competitions_and_positions():
    page = json.loads((FIXTURES / "ekonkurs_search.json").read_text())["ModelString"]
    comps = parse_search(page)
    assert [c["id"] for c in comps] == ["8149", "8108"]
    first = comps[0]
    assert first["institution"] == "Općina Stari Grad Sarajevo"
    assert first["posted"] == "01.12.2026" and "Javni" in first["tags"]
    assert first["positions"][0] == ("8046", "Stručni savjetnik za lokalni i integrisani razvoj")
    assert len(first["positions"]) == 3


def test_ekonkurs_fetches_notice_pdf_and_estimates_deadline(no_pdf):
    client = PortalClient()
    source = EKonkurs(client, {"areas": [9], "_today": "2026-12-04"})
    jobs = [source.normalize(r) for r in source.fetch()]

    assert client.calls[0][2] == {"size": "0", "otvoren": "true", "kanton": "9"}
    assert ("GET", "https://ekonkurs.adsfbih.gov.ba/BS/Home/GetFajlKonkurs/18161", None) in (
        client.calls
    )
    job = next(j for j in jobs if j.source_id == "8149-8046")
    assert job.sector == "canton_sarajevo" and job.location_match == "sarajevo"
    assert job.deadline == "2026-12-16" and job.extra["deadline_estimated"] is True
    assert "ROK ZA PODNOŠENJE" in job.description


def test_ekonkurs_drops_an_estimate_already_past(no_pdf):
    source = EKonkurs(PortalClient(), {"areas": [9], "_today": "2026-12-20"})
    job = source.normalize(source.fetch()[0])
    assert job.deadline is None and job.extra["deadline_estimated"] is False


def test_ekonkurs_prefers_an_explicit_deadline(monkeypatch):
    monkeypatch.setattr(
        ekonkurs, "pdf_text", lambda d: "Rok za podnošenje prijava je do 22.12.2026. godine."
    )
    source = EKonkurs(PortalClient(), {"areas": [9], "_today": "2026-12-04"})
    job = source.normalize(source.fetch()[0])
    assert job.deadline == "2026-12-22" and job.extra["deadline_estimated"] is False


def test_ekonkurs_skips_internal_competitions(monkeypatch, no_pdf):
    real = parse_search

    def internal(page):
        comps = real(page)
        for c in comps:
            c["tags"] = ["Interni", "Otvoren"]
        return comps

    monkeypatch.setattr(ekonkurs, "parse_search", internal)
    assert EKonkurs(PortalClient(), {"areas": [9]}).fetch() == []


@pytest.mark.parametrize(
    ("where", "text", "expected"),
    [
        ("Općina Stari Grad Sarajevo Stručni savjetnik", "", True),
        ("Federalni agromediteranski zavod Mostar Viši stručni suradnik", "Sarajevo", False),
        ("Porezna uprava FBiH Šef ispostave – Kantonalni porezni ured Bihać", "", False),
        ("Federalno ministarstvo pravde Stručni suradnik", "Mjesto rada: Sarajevo", True),
        # every notice prints the agency's Sarajevo address: that alone proves nothing
        ("Federalni hidrometeorološki zavod Sekretar", "Kolodvorska 6, 71000 Sarajevo", None),
    ],
)
def test_in_sarajevo(where, text, expected):
    assert in_sarajevo(where, text) is expected


def test_parse_date():
    assert parse_date("Datum objave: 01.12.2026") == date(2026, 12, 1)
    assert parse_date("1. 12. 2026.") == date(2026, 12, 1)
    assert parse_date("31.02.2026") is None


def _public_job(title="Stručni savjetnik za informisanje"):
    return Job(
        "ekonkurs",
        "1-2",
        "https://x",
        "Općina Ilidža",
        title,
        "Sarajevo",
        False,
        None,
        "",
        None,
        None,
    )


def test_public_sources_skip_the_keyword_rules(prefilter):
    job = _public_job()
    assert not prefilter.check(job).keep  # a Bosnian title fails the keyword rules...
    assert prefilter_check(prefilter, job, skip_rules=True) == Verdict(True)  # ...not here


def test_skipped_company_still_applies_to_public_sources(prefilter):
    prefilter.skip_companies.add("opcina ilidza")
    try:
        verdict = prefilter_check(prefilter, _public_job(), skip_rules=True)
    finally:
        prefilter.skip_companies.discard("opcina ilidza")
    assert verdict.reason == "company:skipped"


def test_backlog_recheck_leaves_public_jobs_alone(prefilter):
    class Store:
        dropped = None

        def unscreened(self, include_dropped=False):
            return [
                {"id": f"{s}:1", "source": s, "source_id": "1", "title": "Stručni saradnik"}
                for s in sorted(RULE_FREE)
            ]

        def mark_dropped_many(self, reasons):
            Store.dropped = reasons

        def commit(self):
            pass

    counts, restored = refilter(Store(), prefilter)
    assert sum(counts.values()) == 0 and Store.dropped is None


EK_NOTICE = """JAVNI KONKURS
I. RADNA MJESTA
01. Kantonalni šumarsko-lovni inspektor- 1 (jedan) izvršilac;
02. Stručni savjetnik za informisanje- 1 (jedan) izvršilac.
II. OPIS POSLOVA
Radno mjesto 01.
Opis poslova: inspekcijski nadzor nad šumama.
Mjesto rada: Sarajevo
Radno mjesto 02.
Opis poslova: saopštenja za javnost i medije.
Mjesto rada: Sarajevo
III. USLOVI ZA PRIJAVU
Opći uslovi
1. da je državljanin Bosne i Hercegovine;
Posebni uslovi:
Radno mjesto 01:
- završen šumarski fakultet.
Radno mjesto 02:
- fakultet političkih nauka, smjer žurnalistika.
IV. IZBORNI PROCES
Ispit općeg znanja."""

ADS_NOTICE = """JAVNI OGLAS
1/01 Stručni savjetnik za biološka vještačenja i analizu DNK
1/02 Stručni saradnik za personalne poslove/ljudske resurse
SEKTOR ZA VJEŠTAČENJA
1/01 Stručni savjetnik za biološka vještačenja i analizu DNK
Opis poslova: analizira DNK.
Posebni uslovi: prirodno-matematički fakultet.
1/02 Stručni saradnik za personalne poslove/ljudske resurse
Opis poslova: vodi personalne dosjee.
Posebni uslovi: fakultet društvenog smjera; položen stručni upravni ispit.
Napomene za kandidate:
- Kandidati koji nemaju položen stručni (upravni) ispit polagat će ga."""


def test_focus_keeps_one_ekonkurs_position_and_the_shared_parts():
    text = focus(EK_NOTICE, "Stručni savjetnik za informisanje")
    assert text.startswith(NOTE)
    assert "šum" not in text.split("I. RADNA MJESTA")[1].split("02.")[1]  # no forestry block
    assert "šumarski fakultet" not in text and "inspekcijski nadzor" not in text
    assert "saopštenja za javnost" in text and "žurnalistika" in text
    assert "Opći uslovi" in text and "IV. IZBORNI PROCES" in text


def test_focus_keeps_one_ads_position_and_the_notes():
    text = focus(ADS_NOTICE, "Stručni saradnik za personalne poslove/ljudske resurse")
    assert "analizira DNK" not in text and "prirodno-matematički" not in text
    assert "vodi personalne dosjee" in text and "polagat će ga" in text


def test_focus_leaves_unknown_or_single_position_notices_alone():
    assert focus(EK_NOTICE, "Sekretar Zavoda") == EK_NOTICE
    single = "I. RADNA MJESTA\n01. Sekretar Zavoda\nII. OPIS POSLOVA\nRadno mjesto 01.\nOpis."
    assert focus(single, "Sekretar Zavoda") == single
