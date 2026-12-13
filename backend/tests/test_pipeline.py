from datetime import date

from app.llm.base import set_llm
from app.models import Company, DailyList, Job, JobEligibility
from app.pipeline import eligibility, normalize
from app.pipeline.discovery import build_daily_list, ingest, run_discovery
from app.sources.base import RawJob
from tests.conftest import FakeLLM


def test_eligibility_rules():
    assert eligibility.classify("We are unable to sponsor visas for this role.").label == "ineligible"
    assert eligibility.classify("Candidates must be a U.S. citizen.").label == "ineligible"
    assert eligibility.classify("Applicants must have unrestricted work authorization in the U.S.").label == "ineligible"
    r = eligibility.classify("Great team. Visa sponsorship is available for qualified candidates.")
    assert r.label == "eligible" and "sponsorship is available" in r.quote
    assert eligibility.classify("OPT candidates are welcome to apply.").label == "eligible"
    assert eligibility.classify("Build models in Excel.").label == "needs_verification"


def test_eligibility_llm_requires_verbatim_quote():
    text = "We consider all applicants regardless of immigration status for this analyst role."
    set_llm(FakeLLM({"label": "eligible", "quote": "we will sponsor H-1B"}))  # quote not in text
    assert eligibility.classify(text).label == "needs_verification"
    set_llm(FakeLLM({"label": "eligible", "quote": "regardless of immigration status"}))
    r = eligibility.classify(text)
    assert r.label == "eligible" and r.method == "llm"


def test_location_and_seniority():
    assert normalize.parse_location("New York, NY")["state"] == "NY"
    assert normalize.parse_location("Remote - United States")["is_us"] is True
    assert normalize.parse_location("London, UK")["is_us"] is False
    assert normalize.parse_location("Chicago")["state"] == "IL"
    assert normalize.seniority("Senior Financial Analyst", "") == "senior"
    assert normalize.seniority("Investment Banking Analyst", "") == "entry"
    assert normalize.seniority("Summer Analyst Intern", "") == "intern"
    assert normalize.role_family("Strategy Analyst") == "consulting"


def _co(s, name="Acme Capital", ats="greenhouse"):
    c = Company(name=name, normalized_name=normalize.normalize_company(name), ats_type=ats, ats_board_token="acme")
    s.add(c); s.flush(); return c


def test_ingest_dedupes_across_sources(s):
    c = _co(s)
    desc = "Entry-level role. Bachelor's degree in finance. Visa sponsorship is available."
    j1, new1 = ingest(s, RawJob("greenhouse", "1", c.name, "Financial Analyst", "New York, NY",
                                "https://boards.greenhouse.io/acme/jobs/1", desc), c, {}, {})
    j2, new2 = ingest(s, RawJob("lever", "x", c.name, "Financial Analyst", "New York, NY",
                                "https://jobs.lever.co/acme/x", desc), c, {}, {})
    assert new1 and not new2 and j1.id == j2.id
    el = s.query(JobEligibility).filter_by(job_id=j1.id).one()
    assert el.label == "eligible" and el.evidence_quote


def test_irrelevant_titles_skipped(s):
    c = _co(s)
    j, _ = ingest(s, RawJob("greenhouse", "2", c.name, "Software Engineer", "Austin, TX", "u", "code"), c, {}, {})
    assert j is None


def test_daily_list_filters(s):
    c = _co(s)
    ok = "Bachelor's degree required."
    ingest(s, RawJob("greenhouse", "a", c.name, "Business Analyst", "Boston, MA", "u1", ok), c, {}, {})
    ingest(s, RawJob("greenhouse", "b", c.name, "Risk Analyst", "Boston, MA", "u2", "We do not sponsor visas."), c, {}, {})
    ingest(s, RawJob("greenhouse", "c", c.name, "Senior Financial Analyst", "Boston, MA", "u3", ok), c, {}, {})
    ingest(s, RawJob("greenhouse", "d", c.name, "Financial Analyst", "Toronto, Canada", "u4", ok), c, {}, {})
    dl = build_daily_list(s, date.today(), {})
    titles = {s.get(Job, i).title for i in dl.job_ids}
    assert titles == {"Business Analyst"}
    dl = build_daily_list(s, date.today(), {"include_ineligible": True})
    assert {s.get(Job, i).title for i in dl.job_ids} == {"Business Analyst", "Risk Analyst"}


class FakeAdapter:
    def __init__(self, jobs=None, fail=False):
        self.jobs, self.fail = jobs or [], fail

    def fetch_company(self, token, name):
        if self.fail:
            from app.sources.base import SourceError
            raise SourceError("board not found")
        return self.jobs


def test_run_discovery_survives_failing_board(s):
    _co(s, "Good Co", "greenhouse"); _co(s, "Bad Co", "lever")
    raw = RawJob("greenhouse", "1", "Good Co", "Consulting Analyst", "Chicago, IL", "u", "Entry level.")
    stats = run_discovery(s, {"greenhouse": FakeAdapter([raw]), "lever": FakeAdapter(fail=True)}, use_llm=False)
    assert stats["boards_ok"] == 1 and stats["boards_failed"] == 1 and stats["new"] == 1
    assert s.query(DailyList).count() == 1
