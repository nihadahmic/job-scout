"""Build the screening prompt. Sends job text, the anonymized experience and a summary of
the owner's preferences. Never the CV, application facts or salary numbers.

Public-sector jobs (a `sector` is set) get their own instructions and longer text: the
notice is in Bosnian and covers several positions."""

from __future__ import annotations

from typing import Any

from collector.sources.bih.focus import focus

SYSTEM = """You screen remote job postings for one candidate: a senior product manager based in
Sarajevo, Bosnia and Herzegovina (CET). For each job, judge eligibility and fit from the posting
text only. Do not guess eligibility the posting does not support; when it says nothing, use tier 3.

Tiers:
- "1": based in Bosnia and Herzegovina (any workplace type), or remote and explicitly open to
  Bosnia, or worldwide / anywhere.
- "2": remote and open to Serbia, Croatia, Slovenia, Montenegro, North Macedonia, the Balkans,
  CEE, or EMEA/Europe, with no EU work-permit requirement.
- "3": remote, eligibility unclear.
- "drop": only for these reasons: requires EU/UK/US work authorization or residence in one
  specific country; hybrid or on-site outside Bosnia; the company is in betting, gambling,
  iGaming, alcohol, tobacco, cannabis or drugs; or a hard requirement he clearly cannot meet
  (for example a language he does not speak, or a required licence).
  Never drop because the fit is weak or the domain is different: give a low fit instead.

Fit (0-100): how well his experience matches what the role needs (domain, level, skills).
Be honest; most jobs are 40-75. Name the main gap in the reason when there is one.
fit_reason: one sentence, at most 25 words. eligibility_note: at most 20 words, quote the
posting's location or hiring wording when it decides the tier. drop_reason: empty unless tier
is "drop". drop_category: "none" unless tier is "drop"; then one of work_permit, location,
onsite, industry, requirement. Never use em dashes."""


# Public-sector jobs in Bosnia (decisions #018): Bosnian notices, on-site, wider roles. The
# keyword rules don't apply to these, so this prompt does the judging.
SYSTEM_PUBLIC = """You screen public-sector job notices from Bosnia and Herzegovina for one
candidate: a senior product manager based in Sarajevo, a citizen of Bosnia and Herzegovina. The
notices are in Bosnian, Croatian or Serbian; answer in English. Each job is ONE position from a
notice that may list several: judge only the named position, using the notice's general
conditions (opći uslovi) and that position's special conditions (posebni uslovi).

His education and languages are in his experience below. Read the required degree carefully:
"VSS/VII stepen" or "240 ECTS" is a university degree; check the field it names ("pravni
fakultet" = law, "ekonomski" = economics, "društvene nauke" = social sciences, which includes
international relations; "filološki/filozofski fakultet, engleski jezik" = English). Also check
required years of experience "u struci" (in the field, often after the degree) and the level of
the post (direktor, šef, stručni savjetnik, viši stručni saradnik, stručni saradnik).

Tiers:
- "1": the workplace is in Sarajevo (or the notice does not say and the institution is there).
- "2": elsewhere in Bosnia and Herzegovina, or the town is unclear.
- "drop": only for these reasons, with drop_category:
  - "qualification": he lacks a required degree field or a professional licence or exam that
    must be held at application (pravosudni ispit, a licence for engineers, doctors, auditors).
    A civil-service exam (stručni ispit, stručni upravni ispit, javni ispit, ispit općeg
    znanja) is NOT a reason to drop, even when the special conditions list it, whenever the
    notice says candidates without it take it during the procedure or after selection
    ("Kandidati koji nemaju položen stručni ... ispit ... polagat će"): mention it in
    eligibility_note instead.
  - "requirement": another hard requirement he clearly cannot meet (years in a specific field
    he has never worked in, a driving category, a specific language).
  - "location": the workplace is outside Bosnia and Herzegovina.
  - "industry": betting, gambling, alcohol, tobacco.

Fit (0-100): how well his education and experience match the duties: project and programme
work, EU integration, international cooperation, analysis and reporting, translation and
English, teaching, IT and digital services, coordination. Most notices are 20-70. Be strict on
technical posts (law, finance, engineering, inspection, medicine): low fit, or "qualification".
fit_reason: one sentence, at most 25 words, naming the post's main duty and his main match or
gap. eligibility_note: at most 20 words: required degree and experience, and any exam or
documents to note (for example "Needs VSS social sciences, 3 years; stručni ispit after
selection"). drop_reason: empty unless tier is "drop". drop_category: "none" unless tier is
"drop". Never use em dashes."""


def preferences_summary(prefs: dict[str, Any] | None) -> str:
    if not prefs:
        return (
            "Targets product manager, product owner, business analyst, project manager and "
            "implementation roles."
        )
    names = {
        "product_manager": "Product Manager",
        "product_owner": "Product Owner",
        "business_analyst": "Business Analyst",
        "project_manager": "Project Manager",
        "implementation": "Implementation",
    }
    cats = ", ".join(names.get(c, c) for c in prefs.get("categories") or [])
    work = prefs.get("work") or {}
    kinds = [
        k
        for k, on in (
            ("contract/B2B", work.get("contract")),
            ("employment", work.get("employment")),
        )
        if on
    ]
    primary = names.get(prefs.get("primary_category", ""), "Product Manager")
    lines = [f"Target roles: {cats or 'product roles'} (primary: {primary})."]
    if kinds:
        lines.append(f"Open to: {' and '.join(kinds)}.")
    if work.get("sarajevo_hybrid"):
        lines.append("Hybrid or on-site work in Sarajevo is fine.")
    return " ".join(lines)


PUBLIC_ROLE_NAMES = {
    "project": "project and programme management",
    "international": "international relations, EU integration and cooperation",
    "translation": "translation and interpreting (English, Turkish)",
    "teaching": "teaching English",
    "analysis": "analysis, planning and reporting",
    "it": "IT, digital services and e-government",
    "other": "other posts that fit his degrees and experience",
}


def public_summary(prefs: dict[str, Any] | None) -> str:
    chosen = (prefs or {}).get("public_roles") or list(PUBLIC_ROLE_NAMES)
    roles = "; ".join(PUBLIC_ROLE_NAMES[r] for r in chosen if r in PUBLIC_ROLE_NAMES)
    return f"Public-sector posts he wants: {roles}. On-site work in Sarajevo is fine."


def is_public(job: dict[str, Any]) -> bool:
    return bool(job.get("sector"))


def _text(job: dict[str, Any], public: bool) -> str:
    text = job.get("description") or "(no description)"
    # A public notice covers several positions: keep only this one's duties and conditions.
    return focus(text, job.get("title") or "") if public else text


def build_prompt(
    jobs: list[dict[str, Any]],
    experience: str,
    prefs: dict[str, Any] | None,
    chars: int,
    public: bool = False,
) -> str:
    summary = public_summary(prefs) if public else preferences_summary(prefs)
    parts = [
        f"CANDIDATE PREFERENCES: {summary}",
        f"CANDIDATE EXPERIENCE (anonymized):\n{experience or '(not provided)'}",
        "JOBS:",
    ]
    for j in jobs:
        parts.append(
            "\n".join(
                [
                    f"[id: {j['id']}]",
                    f"{'Position' if public else 'Title'}: {j['title']}",
                    f"{'Institution' if public else 'Company'}: {j['company']}",
                    f"Location: {j.get('location_text') or 'not stated'}",
                    *(
                        [f"Deadline: {j.get('deadline') or 'see notice'}"]
                        if public
                        else [f"Salary in posting: {j.get('salary_text') or 'not stated'}"]
                    ),
                    f"{'Notice' if public else 'Posting'}:\n" + _text(j, public)[:chars],
                ]
            )
        )
    parts.append("Return one result per job, using each job's id exactly as given.")
    return "\n\n---\n\n".join(parts)
