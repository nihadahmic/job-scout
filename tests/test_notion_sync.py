"""Notion sync against fake Notion and Supabase APIs (no network)."""

import json
from urllib.parse import parse_qs

import httpx
import pytest

from collector.enrich import Enricher
from collector.supabase_store import SupabaseStore
from notion_sync.notion import Notion
from notion_sync.parse import linkedin_job_id, split_role
from notion_sync.stages import final_status, is_saved, steps
from notion_sync.sync import NotionSync, company_core

RULES = {"categories": {}, "salary": {}}


# --- stages and parsing -------------------------------------------------------------------
def test_stages():
    assert is_saved([]) and is_saved(["Ready to Apply"]) and not is_saved(["Applied 🙂"])
    assert final_status(["Ready to Apply"]) == "new"
    assert final_status(["Applied 🙂"]) == "applied"
    assert final_status(["Applied 🙂", "Interview"]) == "interviewing"
    assert final_status(["Applied 🙂", "Won't be moving forward"]) == "not_moving_forward"
    assert final_status(["Referred  😇"]) == "applied"  # double space in your option name


def test_steps_only_go_forward():
    assert steps("new", "applied", ["Applied 🙂"]) == ["applied"]
    assert steps("shortlisted", "interviewing", ["Interview"]) == ["applied", "interviewing"]
    assert steps("new", "not_moving_forward", ["Interview", "Won't be moving forward"]) == [
        "applied",
        "interviewing",
        "not_moving_forward",
    ]
    assert steps("interviewing", "applied", ["Applied 🙂"]) == []  # never backwards
    assert steps("withdrawn", "interviewing", ["Interview"]) == []  # closed in the app stays
    assert steps("applied", "not_moving_forward", ["Won't be moving forward"]) == [
        "not_moving_forward"
    ]


@pytest.mark.parametrize(
    ("raw", "positions", "expected"),
    [
        ("Paddle (Product Marketing Manager)", [], ("Product Marketing Manager", "Paddle")),
        (
            "Project Manager - Software Development (Fintech) at Zact Inc.",
            [],
            ("Project Manager - Software Development (Fintech)", "Zact Inc."),
        ),
        ("Senior Product Manager | Acme | LinkedIn", [], ("Senior Product Manager", "Acme")),
        (
            "(2) Acme hiring Product Lead in Berlin, Germany | LinkedIn",
            [],
            ("Product Lead", "Acme"),
        ),
        ("Wolt", ["Product Lead"], ("Product Lead", "Wolt")),
        (
            "Product Manager, Transformation @ Trax",
            ["Product Manager"],
            ("Product Manager, Transformation", "Trax"),
        ),
        (
            "ThriveCart - Product Manager (ThriveStudio)",
            [],
            ("Product Manager (ThriveStudio)", "ThriveCart"),
        ),
        (
            "Veeva Systems - Product Expert - Vault Safety",
            [],
            ("Product Expert - Vault Safety", "Veeva Systems"),
        ),
        (
            "Product Owner (Link Key Accounts) - Careers at Veeva",
            [],
            ("Product Owner (Link Key Accounts)", "Veeva"),
        ),
        ("Nucs AI (Senior PM)", [], ("Senior PM", "Nucs AI")),
        (
            "Antavo (Loyalty Consultant (Business Consultant))",
            ["Business Consultant"],
            ("Loyalty Consultant (Business Consultant)", "Antavo"),
        ),
        ("Just a title", [], ("Just a title", None)),
    ],
)
def test_split_role(raw, positions, expected):
    assert split_role(raw, positions) == expected


def test_linkedin_ids():
    assert linkedin_job_id("https://www.linkedin.com/jobs/view/4012345678/?trk=x") == "4012345678"
    assert linkedin_job_id("https://www.linkedin.com/jobs/view/senior-pm-at-acme-4012345678") == (
        "4012345678"
    )
    assert linkedin_job_id("https://www.linkedin.com/jobs/search/?currentJobId=4012345678") == (
        "4012345678"
    )
    assert linkedin_job_id("https://jobs.ashbyhq.com/acme/123") is None


# --- fakes --------------------------------------------------------------------------------
def page(pid, role, stages=(), created="2026-11-20T10:00:00.000Z", edited=None, **props):
    p = {
        "Role": {"type": "title", "title": [{"plain_text": role}]},
        "Stage": {"type": "multi_select", "multi_select": [{"name": s} for s in stages]},
        "Position": {"type": "multi_select", "multi_select": []},
        "Posting URL": {"type": "url", "url": props.get("url")},
        "Linkedin Job Post": {"type": "url", "url": props.get("linkedin")},
        "Salary Range": {"type": "rich_text", "rich_text": []},
        "Notes (Reason, etc.)": {
            "type": "rich_text",
            "rich_text": [{"plain_text": props["notes"]}] if props.get("notes") else [],
        },
    }
    return {
        "id": pid,
        "created_time": created,
        "last_edited_time": edited or created,
        "properties": p,
    }


class Fake:
    """Notion and PostgREST in one transport."""

    def __init__(self, jobs=(), pages=(), body="We build things for teams."):
        self.jobs = {j["id"]: {"description": "", "apply_url": None, **j} for j in jobs}
        self.pages = list(pages)
        self.body = body
        self.notion_pages, self.history, self.notes = {}, [], []
        self.trashed: set[str] = set()  # page ids Notion reports as in the trash
        self.lookups: list[str] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        q = {k: v[0] for k, v in parse_qs(req.url.query.decode()).items()}
        body = json.loads(req.content) if req.content else None
        if path.startswith("/v1/data_sources/"):
            return httpx.Response(200, json={"results": self.pages, "has_more": False})
        if path.startswith("/v1/pages/"):
            pid = path.rsplit("/", 1)[-1]
            self.lookups.append(pid)
            if pid in self.trashed:
                return httpx.Response(200, json={"id": pid, "in_trash": True})
            if any(p["id"].replace("-", "") == pid for p in self.pages):
                return httpx.Response(200, json={"id": pid, "in_trash": False})
            return httpx.Response(404, json={"code": "object_not_found"})
        if path.startswith("/v1/blocks/"):
            block = {"type": "paragraph", "paragraph": {"rich_text": [{"plain_text": self.body}]}}
            return httpx.Response(200, json={"results": [block], "has_more": False})
        table = path.rsplit("/", 1)[-1]
        if table == "jobs" and req.method == "GET":
            cols = q["select"].split(",")
            rows = [{c: j.get(c) for c in cols} for j in self.jobs.values()]
            return httpx.Response(200, json=rows[int(q.get("offset", 0)) :])
        if table == "notion_pages" and req.method == "GET":
            return httpx.Response(200, json=list(self.notion_pages.values()))
        if table == "notion_pages" and req.method == "DELETE":
            self.notion_pages.pop(q["page_id"][3:], None)
            return httpx.Response(204)
        if table == "notion_pages":
            self.notion_pages.setdefault(body["page_id"], {}).update(body)
            return httpx.Response(201)
        if table == "jobs" and req.method == "POST":
            self.jobs[body["id"]] = dict(body)
            return httpx.Response(201)
        if table == "jobs" and req.method == "PATCH":
            job = self.jobs.get(q["id"][3:])
            if not job or ("status" in q and job["status"] != q["status"][3:]):
                return httpx.Response(200, json=[])
            job.update(body)
            return httpx.Response(200, json=[job])
        if table == "status_history":
            self.history += body if isinstance(body, list) else [body]
            return httpx.Response(201)
        if table == "job_notes":
            self.notes.append(body)
            return httpx.Response(201)
        return httpx.Response(404)


def run(fake):
    t = httpx.MockTransport(fake)
    store = SupabaseStore("https://p.supabase.co", "sb_secret_x", transport=t)
    notion = Notion("secret_x", transport=t)
    return NotionSync(store, notion, Enricher(RULES)).run("ds", since=None)


def existing(jid, status="new", **kw):
    return {
        "id": jid,
        "source": "ashby",
        "status": status,
        "url": "https://jobs.ashbyhq.com/acme/1",
        "dedupe_key": "acme|senior product manager",
        "title": "Senior Product Manager",
        "company": "Acme",
        **kw,
    }


# --- sync ---------------------------------------------------------------------------------
def test_saved_page_becomes_a_backlog_job_with_its_description():
    fake = Fake(
        pages=[
            page(
                "aaaa-1",
                "Senior PM | Lumen | LinkedIn",
                ["Ready to Apply"],
                linkedin="https://www.linkedin.com/jobs/view/4011111111/",
            )
        ]
    )
    stats = run(fake)
    job = fake.jobs["notion:aaaa1"]
    assert job["status"] == "new" and job["source"] == "notion"  # screening shortlists it
    assert job["company"] == "Lumen" and job["description"] == "We build things for teams."
    assert job["url"] == "https://www.linkedin.com/jobs/view/4011111111/"
    assert stats.counts["new_saved"] == 1 and fake.history == []


def test_applied_page_is_tracked_from_its_creation_date():
    fake = Fake(pages=[page("b1", "Wolt (Product Lead)", ["Applied 🙂"], notes="Easy Apply")])
    run(fake)
    job = fake.jobs["notion:b1"]
    assert job["status"] == "applied" and job["applied_at"] == "2026-11-20T10:00:00.000Z"
    assert [h["to_status"] for h in fake.history] == ["applied"]
    assert fake.notes[0]["body"] == "Easy Apply"
    assert job["description"] == ""  # no need to fetch the body for applied jobs


def test_saved_page_matching_a_board_job_shortlists_it_instead_of_copying():
    fake = Fake(
        jobs=[existing("ashby:acme/1", dropped_reason="title:seniority")],
        pages=[page("c1", "Acme (Senior Product Manager)", ["Ready to Apply"])],
    )
    stats = run(fake)
    assert "notion:c1" not in fake.jobs and stats.counts["matched"] == 1
    j = fake.jobs["ashby:acme/1"]
    assert j["status"] == "shortlisted" and j["dropped_reason"] is None
    assert fake.notion_pages["c1"]["job_id"] == "ashby:acme/1"


def test_stage_change_moves_forward_and_closes_with_reason():
    fake = Fake(pages=[page("d1", "Acme (Senior Product Manager)", ["Ready to Apply"])])
    run(fake)
    fake.pages = [
        page(
            "d1",
            "Acme (Senior Product Manager)",
            ["Applied 🙂", "Interview"],
            edited="2026-11-25T09:00:00.000Z",
        )
    ]
    run(fake)
    assert fake.jobs["notion:d1"]["status"] == "interviewing"
    fake.pages = [
        page(
            "d1",
            "Acme (Senior Product Manager)",
            ["Applied 🙂", "Interview", "Won't be moving forward"],
            edited="2026-11-27T09:00:00.000Z",
        )
    ]
    run(fake)
    j = fake.jobs["notion:d1"]
    assert j["status"] == "not_moving_forward" and j["close_reason"] == "Rejected after interview"
    assert [h["to_status"] for h in fake.history] == [
        "applied",
        "interviewing",
        "not_moving_forward",
    ]


def test_already_imported_pages_are_left_alone_and_app_closures_win():
    fake = Fake(
        jobs=[
            {**existing("notion:e1", "not_moving_forward"), "source": "notion"},
            {**existing("notion:e2", "withdrawn"), "source": "notion", "dedupe_key": "x|y"},
        ],
        pages=[
            page("e1", "Acme (Senior Product Manager)", ["Applied 🙂", "Won't be moving forward"]),
            page("e2", "Beta (Product Lead)", ["Applied 🙂", "Interview"]),
        ],
    )
    stats = run(fake)
    assert fake.history == [] and stats.counts == {}
    assert len(fake.jobs) == 2


def test_unchanged_pages_are_skipped_on_the_next_run():
    fake = Fake(pages=[page("f1", "Wolt (Product Lead)", ["Applied 🙂"])])
    run(fake)
    stats = run(fake)
    assert stats.pages == 1 and stats.counts == {} and len(fake.history) == 1


def test_a_failing_page_is_retried_and_does_not_stop_the_rest():
    fake = Fake(
        pages=[
            page("g1", "Wolt (Product Lead)", ["Applied 🙂"]),
            page("g2", "Beta (Product Lead)", ["Applied 🙂"]),
        ]
    )
    real = fake.__call__

    def flaky(req):
        if req.method == "POST" and req.url.path.endswith("/jobs") and b"notion:g1" in req.content:
            return httpx.Response(500)
        return real(req)

    t = httpx.MockTransport(flaky)
    store = SupabaseStore("https://p.supabase.co", "sb_secret_x", transport=t)
    stats = NotionSync(store, Notion("s", transport=t), Enricher(RULES)).run("ds", since=None)
    assert stats.errors == 1 and "notion:g2" in fake.jobs
    assert fake.notion_pages["g1"]["last_error"].startswith("HTTPStatusError")
    run(fake)
    assert fake.jobs["notion:g1"]["status"] == "applied"


def test_dry_run_writes_nothing():
    fake = Fake(pages=[page("h1", "Wolt (Product Lead)", ["Applied 🙂"])])
    t = httpx.MockTransport(fake)
    store = SupabaseStore("https://p.supabase.co", "sb_secret_x", transport=t)
    sync = NotionSync(store, Notion("s", transport=t), Enricher(RULES), dry_run=True)
    stats = sync.run("ds", since=None)
    assert stats.counts["new_tracked"] == 1 and stats.counts["to_applied"] == 1
    assert fake.jobs == {} and fake.history == [] and fake.notion_pages == {}


def test_matched_board_job_is_applied_on_the_page_creation_date():
    fake = Fake(
        jobs=[existing("ashby:acme/1")],
        pages=[
            page(
                "i1",
                "Acme (Senior Product Manager)",
                ["Applied 🙂"],
                edited="2026-11-28T09:00:00.000Z",
            )
        ],
    )
    run(fake)
    j = fake.jobs["ashby:acme/1"]
    assert j["status"] == "applied" and j["applied_at"] == "2026-11-20T10:00:00.000Z"
    assert fake.history[0]["changed_at"] == "2026-11-20T10:00:00.000Z"


def test_same_company_applied_the_same_day_is_the_same_application():
    fake = Fake(
        jobs=[
            existing(
                "himalayas:nucs/spm",
                "applied",
                company="Nucs AI",
                title="Senior Product Manager",
                dedupe_key="nucs ai|senior product manager",
                applied_at="2026-11-20T10:00:34+00:00",
            )
        ],
        pages=[page("j1", "Nucs AI (Senior PM)", ["Applied 🙂"])],
    )
    stats = run(fake)
    assert "notion:j1" not in fake.jobs and stats.counts["matched"] == 1
    assert fake.notion_pages["j1"]["job_id"] == "himalayas:nucs/spm"


def test_shorter_company_name_applied_the_same_day_matches():
    fake = Fake(
        jobs=[
            existing(
                "himalayas:trax/pm",
                "applied",
                company="Trax Technologies",
                title="Product Manager, Transformation",
                dedupe_key="trax technologies|product manager transformation",
                applied_at="2026-11-20T10:00:08+00:00",
            )
        ],
        pages=[page("k1", "Product Manager, Transformation @ Trax", ["Applied 🙂"])],
    )
    run(fake)
    assert "notion:k1" not in fake.jobs
    assert fake.notion_pages["k1"]["job_id"] == "himalayas:trax/pm"


def test_other_company_same_day_is_not_matched():
    fake = Fake(
        jobs=[existing("ashby:acme/1", "applied", applied_at="2026-11-20T09:00:00+00:00")],
        pages=[page("l1", "Wolt (Product Lead)", ["Applied 🙂"])],
    )
    run(fake)
    assert "notion:l1" in fake.jobs


def test_same_title_at_another_company_the_same_day_is_not_matched():
    fake = Fake(
        jobs=[
            existing(
                "ashby:acme/1",
                "applied",
                title="Product Lead",
                dedupe_key="acme|product lead",
                applied_at="2026-11-20T09:00:00+00:00",
            )
        ],
        pages=[page("m1", "Wolt (Product Lead)", ["Applied 🙂"])],
    )
    run(fake)
    assert "notion:m1" in fake.jobs


def test_company_prefix_must_be_a_whole_word():
    fake = Fake(
        jobs=[
            existing(
                "ashby:traxion/1",
                "applied",
                company="Traxion",
                dedupe_key="traxion|pm",
                applied_at="2026-11-20T09:00:00+00:00",
            )
        ],
        pages=[page("n1", "Trax (Product Manager)", ["Applied 🙂"])],
    )
    run(fake)
    assert "notion:n1" in fake.jobs


def test_two_roles_at_one_company_on_one_day_stay_two_jobs():
    fake = Fake(
        jobs=[
            existing(
                "himalayas:wt/pm",
                "applied",
                company="WhiteTech",
                title="Product Manager",
                dedupe_key="whitetech|product manager",
                applied_at="2026-11-20T10:00:05+00:00",
            )
        ],
        pages=[
            page("o1", "WhiteTech (Product Manager)", ["Applied 🙂"]),
            page("o2", "WhiteTech (Business Analyst)", ["Applied 🙂"]),
        ],
    )
    run(fake)
    assert fake.notion_pages["o1"]["job_id"] == "himalayas:wt/pm"
    assert fake.notion_pages["o2"]["job_id"] == "notion:o2"


# --- pages deleted in Notion --------------------------------------------------------------
def test_deleted_saved_page_closes_its_job_as_skipped():
    fake = Fake(pages=[page("k1", "Wolt (Product Lead)", ["Ready to Apply"])])
    run(fake)
    fake.jobs["notion:k1"]["status"] = "shortlisted"  # screening shortlisted it
    fake.trashed.add("k1")
    fake.pages = []
    stats = run(fake)
    j = fake.jobs["notion:k1"]
    assert j["status"] == "skipped" and j["close_reason"] == "Deleted in Notion"
    assert fake.history[-1]["from_status"] == "shortlisted"
    assert fake.history[-1]["reason"] == "Deleted in Notion"
    assert "k1" not in fake.notion_pages
    assert stats.counts["closed_deleted"] == 1 and stats.counts["deleted_pages"] == 1
    fake.lookups.clear()
    assert run(fake).counts == {} and fake.lookups == []  # forgotten: not checked again


def test_deleted_page_never_closes_an_application():
    fake = Fake(pages=[page("k2", "Wolt (Product Lead)", ["Applied 🙂"])])
    run(fake)
    fake.pages = []  # permanently deleted: Notion answers 404
    stats = run(fake)
    assert fake.jobs["notion:k2"]["status"] == "applied"
    assert "k2" not in fake.notion_pages and stats.counts == {"deleted_pages": 1}


def test_deleted_page_closes_a_matched_board_job_it_shortlisted():
    fake = Fake(
        jobs=[existing("ashby:acme/1")],
        pages=[page("k3", "Acme (Senior Product Manager)", ["Ready to Apply"])],
    )
    run(fake)
    fake.trashed.add("k3")
    fake.pages = []
    run(fake)
    assert fake.jobs["ashby:acme/1"]["status"] == "skipped"


def test_page_missing_from_the_query_but_alive_in_notion_is_kept():
    fake = Fake(pages=[page("k4", "Wolt (Product Lead)", ["Ready to Apply"])])
    run(fake)
    live = fake.pages
    real = fake.__call__

    def short_read(req):  # the query misses it (outside `since`, say); the page is fine
        if req.url.path.startswith("/v1/data_sources/"):
            return httpx.Response(200, json={"results": [], "has_more": False})
        return real(req)

    t = httpx.MockTransport(short_read)
    store = SupabaseStore("https://p.supabase.co", "sb_secret_x", transport=t)
    stats = NotionSync(store, Notion("s", transport=t), Enricher(RULES)).run("ds", since=None)
    assert fake.pages == live and stats.counts == {}
    assert fake.jobs["notion:k4"]["status"] == "new" and "k4" in fake.notion_pages


def test_restored_page_is_linked_again_but_stays_closed():
    fake = Fake(pages=[page("k5", "Wolt (Product Lead)", ["Ready to Apply"])])
    run(fake)
    saved = fake.pages
    fake.trashed.add("k5")
    fake.pages = []
    run(fake)
    fake.trashed.clear()
    fake.pages = saved
    run(fake)
    assert fake.notion_pages["k5"]["job_id"] == "notion:k5"
    assert fake.jobs["notion:k5"]["status"] == "skipped"  # a closed job is never reopened


# --- company names written differently ----------------------------------------------------
@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("Health Hue Digital", "HealthHue", True),
        ("Veeva Systems", "Veeva", True),
        ("Trax Technologies", "Trax", True),
        ("The Lumen Group", "Lumen", True),
        ("Acme", "Acmetrix", False),
        ("Digital", "Tech", False),  # generic words alone are kept whole
    ],
)
def test_company_core(a, b, same):
    assert (company_core(a) == company_core(b)) is same


def test_saved_page_matches_a_board_job_under_another_company_spelling():
    board = existing(
        "himalayas:healthhue/pm",
        "in_progress",
        source="himalayas",
        url="https://himalayas.app/companies/healthhue/jobs/product-manager",
        dedupe_key="healthhue|product manager",
        title="Product Manager",
        company="HealthHue",
    )
    fake = Fake(
        jobs=[board],
        pages=[
            page(
                "m1",
                "Health Hue Digital (Product Manager)",
                ["Applied 🙂"],
                url="https://healthhuedigital.com/careers/product-manager/",
            )
        ],
    )
    stats = run(fake)
    assert "notion:m1" not in fake.jobs and stats.counts["matched"] == 1
    assert fake.jobs["himalayas:healthhue/pm"]["status"] == "applied"


def test_another_title_at_the_same_company_is_not_matched():
    board = existing(
        "himalayas:healthhue/pm",
        source="himalayas",
        dedupe_key="healthhue|product manager",
        title="Product Manager",
        company="HealthHue",
    )
    fake = Fake(jobs=[board], pages=[page("m2", "Health Hue Digital (Product Designer)")])
    run(fake)
    assert "notion:m2" in fake.jobs and fake.jobs["himalayas:healthhue/pm"]["status"] == "new"
