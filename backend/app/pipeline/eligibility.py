"""Work-authorization eligibility with quoted evidence.

Rules first. The LLM is consulted only when rules find nothing decisive, and its
answer must include a verbatim quote that actually appears in the text; otherwise
the label falls back to `needs_verification`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..llm.base import LLMUnavailable, get_llm

NEGATIVE = [
    r"(?:will not|won't|does not|do not|doesn't|don't|unable to|cannot|can't|not able to|no)\s+(?:offer\s+|provide\s+)?(?:visa\s+|immigration\s+|employment\s+)?sponsor(?:ship)?",
    r"sponsorship\s+(?:is\s+)?(?:not\s+(?:available|offered|provided)|unavailable)",
    r"without\s+(?:the\s+need\s+for\s+)?(?:current\s+or\s+future\s+)?(?:visa\s+|employer\s+)?sponsorship",
    r"(?:must|required to)\s+be\s+(?:a\s+)?(?:u\.?s\.?\s+citizen|united states citizen)",
    r"u\.?s\.?\s+citizenship\s+(?:is\s+)?required",
    r"(?:active|current|ability to obtain)\s+(?:a\s+)?(?:u\.?s\.?\s+)?(?:government\s+)?security\s+clearance",
    r"unrestricted\s+(?:u\.?s\.?\s+)?work\s+authori[sz]ation",
    r"(?:not|unable to)\s+(?:consider|accept)\s+(?:candidates|applicants)\s+(?:who\s+)?(?:on|with|holding)\s+(?:f-?1|opt|cpt|h-?1b)",
    r"(?:opt|cpt|stem opt)\s+(?:candidates\s+)?(?:are\s+)?not\s+eligible",
]
POSITIVE = [
    r"(?:will|can|may|able to|happy to|does|do)\s+(?:offer\s+|provide\s+)?(?:visa\s+|h-?1b\s+)?sponsor(?:ship)?",
    r"(?:visa|h-?1b|immigration)\s+sponsorship\s+(?:is\s+)?(?:available|offered|provided)",
    r"sponsorship\s+(?:is\s+)?available",
    r"(?:opt|cpt|stem opt|f-?1)\s+(?:candidates|students|applicants)?\s*(?:are\s+)?(?:welcome|eligible|encouraged|considered)",
    r"(?:open to|welcome|accept)\s+(?:international\s+(?:students|candidates)|candidates requiring sponsorship)",
]
_NEG = [re.compile(p, re.I) for p in NEGATIVE]
_POS = [re.compile(p, re.I) for p in POSITIVE]


@dataclass
class Eligibility:
    label: str  # eligible|ineligible|needs_verification
    quote: str | None
    method: str


def _sentence_around(text: str, start: int, end: int) -> str:
    s = max(text.rfind(".", 0, start), text.rfind("\n", 0, start)) + 1
    e_candidates = [i for i in (text.find(".", end), text.find("\n", end)) if i != -1]
    e = min(e_candidates) + 1 if e_candidates else len(text)
    return re.sub(r"\s+", " ", text[s:e]).strip()[:400]


def classify_rules(text: str) -> Eligibility | None:
    for rx in _NEG:
        m = rx.search(text)
        if m:
            # Guard: "will not sponsor ... except" or "may sponsor" nearby is rare; keep negative.
            return Eligibility("ineligible", _sentence_around(text, m.start(), m.end()), "rule")
    for rx in _POS:
        m = rx.search(text)
        if m:
            q = _sentence_around(text, m.start(), m.end())
            if re.search(r"\bnot\b|\bno\b", q, re.I) and re.search(r"sponsor", q, re.I):
                continue
            return Eligibility("eligible", q, "rule")
    return None


SCHEMA = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "enum": ["eligible", "ineligible", "needs_verification"]},
        "quote": {"type": "string"},
    },
    "required": ["label", "quote"],
    "additionalProperties": False,
}

SYSTEM = (
    "You read U.S. job postings and decide whether a candidate on F-1 STEM OPT who will need "
    "H-1B sponsorship later can be hired. Answer 'eligible' only if the text explicitly says the "
    "employer sponsors visas or accepts OPT/STEM OPT/international candidates. Answer 'ineligible' "
    "only if it explicitly refuses sponsorship, requires citizenship or clearance, or requires "
    "unrestricted authorization. Otherwise answer 'needs_verification'. 'quote' must be copied "
    "verbatim from the posting (empty string for needs_verification)."
)


def classify(text: str, use_llm: bool = True) -> Eligibility:
    text = text or ""
    r = classify_rules(text)
    if r:
        return r
    # Only spend LLM calls when the posting mentions authorization at all.
    if use_llm and re.search(r"sponsor|visa|authori[sz]|citizen|opt\b|cpt\b|h-?1b|clearance|immigration", text, re.I):
        try:
            out = get_llm().json(SYSTEM, f"Job posting:\n\n{text[:12000]}", SCHEMA, max_tokens=1500)
            q = (out.get("quote") or "").strip()
            norm = lambda s: re.sub(r"\s+", " ", s).lower()
            if out["label"] != "needs_verification" and q and norm(q) in norm(text):
                return Eligibility(out["label"], q[:400], "llm")
        except (LLMUnavailable, KeyError, ValueError):
            pass
    return Eligibility("needs_verification", None, "rule")
