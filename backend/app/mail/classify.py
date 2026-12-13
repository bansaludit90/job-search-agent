"""Classify job-related email and match it to an application."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..llm.base import LLMUnavailable, get_llm
from ..pipeline.normalize import normalize_company, normalize_title
from ..redact import redact

ATS_DOMAINS = ("greenhouse.io", "greenhouse-mail.io", "lever.co", "hire.lever.co", "ashbyhq.com", "myworkday.com",
               "workday.com", "icims.com", "smartrecruiters.com", "taleo.net", "successfactors.com",
               "jobvite.com", "bamboohr.com", "workable.com", "hirevue.com", "codesignal.com",
               "hackerrank.com", "joinhandshake.com", "oraclecloud.com", "avature.net", "eightfold.ai")
ALERT_SENDERS = ("linkedin.com", "indeed.com", "joinhandshake.com", "glassdoor.com", "ziprecruiter.com")

RULES = [
    ("offer", 0.9, r"\b(?:pleased|delighted|happy) to (?:extend|offer)|offer letter|formal offer|we(?:'d| would) like to offer you"),
    ("rejection", 0.9, r"(?:decided|chosen) (?:not )?to (?:move|proceed) forward with other|not (?:be )?(?:moving|proceeding) forward|will not be moving forward|unfortunately,? (?:we|after careful)|position has been filled|not selected|pursue other candidates"),
    ("assessment", 0.85, r"(?:online|coding|technical|digital) assessment|hirevue|codesignal|hackerrank|pymetrics|complete (?:the|an|your) (?:assessment|test|challenge)|video interview (?:invitation|link)"),
    ("interview", 0.85, r"(?:invite|invitation) (?:you )?to (?:an? )?(?:interview|superday|phone screen)|schedule (?:an? |your )?(?:interview|call|time to speak)|(?:first|second|final)[- ]round|superday|would like to (?:speak|chat|set up a call)"),
    ("confirmation", 0.9, r"(?:thank you|thanks) for (?:your )?(?:application|applying)|we(?:'ve| have) received your application|application (?:has been )?(?:received|submitted)|successfully (?:submitted|applied)"),
]
STATUS_FOR = {"offer": "offer", "rejection": "rejected", "assessment": "assessment_requested",
              "interview": "interviewing", "confirmation": "submitted"}

SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": ["offer", "rejection", "assessment", "interview", "confirmation",
                                                 "job_alert", "recruiter_outreach", "other_job_related", "not_job_related"]},
        "confidence": {"type": "number"},
        "evidence_sentence": {"type": "string"},
        "company": {"type": "string"},
        "role_title": {"type": "string"},
        "summary": {"type": "string"},
    },
    "required": ["category", "confidence", "evidence_sentence", "company", "role_title", "summary"],
    "additionalProperties": False,
}
SYSTEM = ("Classify one email received by a job seeker. Use only the email's text. 'evidence_sentence' must be "
          "copied verbatim from the email. 'summary' is at most two short sentences with no personal data. "
          "confidence is 0-1; use below 0.7 whenever the outcome is not stated plainly.")


@dataclass
class Classification:
    category: str
    confidence: float
    evidence: str
    company: str
    role_title: str
    summary: str
    method: str


def _sentence(text: str, m) -> str:
    s = max(text.rfind(".", 0, m.start()), text.rfind("\n", 0, m.start())) + 1
    e = text.find(".", m.end())
    return re.sub(r"\s+", " ", text[s:(e + 1 if e != -1 else len(text))]).strip()[:300]


def classify(subject: str, body: str, sender_email: str, use_llm: bool = True) -> Classification:
    dom = sender_email.split("@")[-1]
    if any(dom.endswith(d) for d in ALERT_SENDERS) and re.search(r"job alert|jobs? (?:for you|you may be interested|recommended)|new jobs?", subject + body[:500], re.I):
        return Classification("job_alert", 0.9, "", "", "", "Job alert email", "rule")
    text = f"{subject}\n{body}"
    hits = []
    for cat, conf, pat in RULES:
        m = re.search(pat, text, re.I)
        if m:
            hits.append((cat, conf, _sentence(text, m)))
    # Rejections often also thank you for applying: rejection wins over confirmation.
    if hits:
        cats = {h[0] for h in hits}
        if "rejection" in cats:
            hits = [h for h in hits if h[0] == "rejection"]
        elif "offer" in cats:
            hits = [h for h in hits if h[0] == "offer"]
        if len({h[0] for h in hits}) == 1:
            cat, conf, ev = hits[0]
            return Classification(cat, conf, ev, "", "", f"{cat.capitalize()} email.", "rule")
    if use_llm:
        try:
            out = get_llm().json(SYSTEM, f"From domain: {dom}\nSubject: {redact(subject)}\n\n{redact(body)[:8000]}",
                                 SCHEMA, max_tokens=1200)
            ev = out["evidence_sentence"].strip()
            conf = float(out["confidence"])
            if ev and re.sub(r"\s+", " ", ev).lower()[:60] not in re.sub(r"\s+", " ", redact(text)).lower():
                conf = min(conf, 0.5)  # evidence not found verbatim: never auto-apply
            return Classification(out["category"], conf, ev, out["company"], out["role_title"],
                                  redact(out["summary"])[:300], "llm")
        except (LLMUnavailable, KeyError, ValueError):
            pass
    if hits:  # conflicting rule hits and no LLM: review
        return Classification(hits[0][0], 0.5, hits[0][2], "", "", "Ambiguous job email.", "rule")
    looks_job = any(dom.endswith(d) for d in ATS_DOMAINS) or re.search(r"recruit|talent|application|candidate", text[:2000], re.I)
    return Classification("other_job_related" if looks_job else "not_job_related", 0.4, "", "", "", "", "rule")


def match_application(item_subject: str, body: str, sender_email: str, sender_name: str, apps: list,
                      hinted_company: str = "", hinted_title: str = "") -> tuple[object | None, str]:
    """Return (application, reason). Requires exactly one candidate."""
    dom = sender_email.split("@")[-1].lower()
    text = f"{item_subject}\n{sender_name}\n{body[:5000]}".lower()
    scored = []
    for a in apps:
        c = a.job.company
        cname = normalize_company(c.name)
        pts, why = 0, []
        if c.domain and dom.endswith(c.domain.lower()):
            pts += 3; why.append("sender domain")
        if cname and re.search(rf"\b{re.escape(cname)}\b", normalize_company(text)):
            pts += 2; why.append("company name")
        if hinted_company and normalize_company(hinted_company) == cname:
            pts += 2; why.append("company named in email")
        if a.ats_reference and a.ats_reference.lower() in text:
            pts += 4; why.append("ATS reference")
        if c.ats_board_token and c.ats_board_token.lower() in text:
            pts += 1; why.append("ATS board")
        t = normalize_title(a.job.title)
        if t and t in normalize_title(text):
            pts += 2; why.append("role title")
        elif hinted_title and normalize_title(hinted_title) == t:
            pts += 2; why.append("role title")
        if pts >= 2:
            scored.append((pts, a, why))
    if not scored:
        return None, "no matching application"
    scored.sort(key=lambda x: -x[0])
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None, "matches more than one application"
    if scored[0][0] < 3:
        return None, "weak match"
    return scored[0][1], ", ".join(scored[0][2])
