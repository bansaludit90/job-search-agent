"""Turn raw listings into comparable fields: US location, remote mode, seniority, role family."""
from __future__ import annotations

import re

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts",
    "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
    "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "PR": "Puerto Rico",
}
NAME_TO_CODE = {v.lower(): k for k, v in US_STATES.items()}
CITY_STATE = {
    "new york": "NY", "nyc": "NY", "manhattan": "NY", "brooklyn": "NY", "san francisco": "CA", "los angeles": "CA",
    "chicago": "IL", "boston": "MA", "washington": "DC", "seattle": "WA", "austin": "TX", "dallas": "TX",
    "houston": "TX", "atlanta": "GA", "charlotte": "NC", "denver": "CO", "miami": "FL", "philadelphia": "PA",
    "indianapolis": "IN", "minneapolis": "MN", "detroit": "MI", "phoenix": "AZ", "salt lake city": "UT",
    "jersey city": "NJ", "stamford": "CT", "greenwich": "CT", "san jose": "CA", "palo alto": "CA",
    "menlo park": "CA", "pittsburgh": "PA", "st. louis": "MO", "nashville": "TN", "columbus": "OH",
    "cleveland": "OH", "cincinnati": "OH", "richmond": "VA", "arlington": "VA", "mclean": "VA",
}
NON_US = re.compile(r"\b(canada|toronto|vancouver|montreal|london|uk|united kingdom|ireland|dublin|india|bangalore|bengaluru|mumbai|hyderabad|singapore|hong kong|germany|berlin|frankfurt|paris|france|amsterdam|netherlands|mexico|brazil|sao paulo|australia|sydney|japan|tokyo|china|shanghai|poland|warsaw|spain|madrid|israel|tel aviv|philippines|manila|dubai|uae|switzerland|zurich|emea|apac|latam)\b", re.I)
US_WORDS = re.compile(r"\b(united states|usa|u\.s\.a?\.?|us)\b", re.I)


def parse_location(raw: str, remote_hint: str | None = None) -> dict:
    """Return {city, state, is_us, remote_mode} for the first US location found."""
    raw = raw or ""
    low = raw.lower()
    remote = remote_hint or ("remote" if "remote" in low else "hybrid" if "hybrid" in low else None)
    for part in re.split(r"[;|/]| or ", raw):
        p = part.strip()
        m = re.search(r"([A-Za-z .'-]+),\s*([A-Z]{2})\b", p)
        if m and m.group(2) in US_STATES:
            return {"city": m.group(1).strip(), "state": m.group(2), "is_us": True, "remote_mode": remote or "onsite"}
        for name, code in NAME_TO_CODE.items():
            if re.search(rf"\b{re.escape(name)}\b", p.lower()):
                city = p.split(",")[0].strip()
                return {"city": None if city.lower() == name else city, "state": code, "is_us": True,
                        "remote_mode": remote or "onsite"}
        for city, code in CITY_STATE.items():
            if re.search(rf"\b{re.escape(city)}\b", p.lower()):
                return {"city": city.title() if city != "nyc" else "New York", "state": code, "is_us": True,
                        "remote_mode": remote or "onsite"}
    if US_WORDS.search(raw) and not NON_US.search(raw):
        return {"city": None, "state": None, "is_us": True, "remote_mode": remote or "unknown"}
    if NON_US.search(raw):
        return {"city": None, "state": None, "is_us": False, "remote_mode": remote or "unknown"}
    # Bare "Remote" with no country: unknown country, not assumed US.
    return {"city": None, "state": None, "is_us": False, "remote_mode": remote or "unknown"}


ROLE_FAMILIES = [
    ("investment_banking", r"investment bank|\bib analyst|m&a|mergers|capital markets|leveraged finance|restructuring"),
    ("valuation", r"valuation|fairness opinion|transaction advisory"),
    ("consulting", r"consult|strategy analyst|strategy associate|management analyst|advisory analyst|business analyst"),
    ("corporate_finance", r"financial analyst|fp&a|corporate finance|finance analyst|treasury|planning analyst"),
    ("risk", r"\brisk\b|credit analyst|compliance analyst|model validation"),
    ("audit", r"\baudit\b|assurance"),
    ("tax", r"\btax\b"),
    ("asset_management", r"investment analyst|research analyst|equity research|portfolio|asset management|wealth"),
    ("operations", r"operations analyst|business operations|strategy & operations|bizops|revenue operations"),
    ("data_analytics", r"data analyst|business intelligence|analytics analyst|quantitative analyst"),
]
TARGET_TITLE = re.compile(r"\b(analyst|associate|consultant|advisor|specialist)\b", re.I)


def role_family(title: str, desc: str = "") -> str | None:
    t = title.lower()
    for fam, pat in ROLE_FAMILIES:
        if re.search(pat, t):
            return fam
    return None


SENIOR = re.compile(r"\b(senior|sr\.?|lead|principal|manager|director|vp|vice president|head of|staff|executive|partner|managing)\b", re.I)
JUNIOR = re.compile(r"\b(analyst i\b|analyst 1\b|entry[- ]level|new grad|graduate|campus|early career|junior|jr\.?|associate i\b|class of 20\d\d|full[- ]time analyst|analyst program|rotational)\b", re.I)
INTERN = re.compile(r"\b(intern|internship|co-?op|summer analyst|summer associate)\b", re.I)
YEARS = re.compile(r"(\d{1,2})\s*\+?\s*(?:-|to)?\s*\d{0,2}\s*\+?\s*years", re.I)


def seniority(title: str, desc: str) -> str:
    if INTERN.search(title):
        return "intern"
    if SENIOR.search(title) and not JUNIOR.search(title):
        return "senior"
    if JUNIOR.search(title) or JUNIOR.search(desc[:3000]):
        return "entry"
    yrs = [int(m.group(1)) for m in YEARS.finditer(desc[:6000])]
    if yrs and min(yrs) >= 3:
        return "mid"
    if re.search(r"\banalyst\b", title, re.I) and not re.search(r"\b(ii|iii|2|3)\b", title, re.I):
        return "entry"
    return "unknown"


def normalize_title(t: str) -> str:
    t = t.lower()
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", t)
    t = re.sub(r"[^a-z0-9& ]", " ", t)
    t = re.sub(r"\b(20\d\d|full time|fulltime|us|usa)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def normalize_company(name: str) -> str:
    n = name.lower()
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    n = re.sub(r"\b(inc|llc|ltd|co|corp|corporation|company|group|holdings|lp|llp|plc|the)\b", " ", n)
    return re.sub(r"\s+", " ", n).strip()
