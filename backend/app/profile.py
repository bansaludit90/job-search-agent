"""Documents and the candidate profile: upload, text extraction, fact extraction,
confirmation and change history. Extracted facts always start unconfirmed."""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, crypto
from .config import settings
from .llm.base import LLMUnavailable, get_llm
from .models import Document, ProfileFact, ProfileFactHistory, utcnow


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
    if name.endswith(".docx"):
        import docx
        return "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    if name.endswith(".zip"):  # LinkedIn data export
        out = []
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                if Path(n).name in {"Profile.csv", "Positions.csv", "Education.csv", "Skills.csv",
                                    "Certifications.csv", "Languages.csv", "Projects.csv", "Honors.csv"}:
                    out.append(f"## {Path(n).name}\n" + z.read(n).decode("utf-8", "replace"))
        return "\n\n".join(out)
    return data.decode("utf-8", "replace")


def save_document(s: Session, kind: str, filename: str, data: bytes, label: str | None = None) -> Document:
    settings.ensure_dirs()
    sha = hashlib.sha256(data).hexdigest()
    prev = s.execute(select(Document).where(Document.kind == kind, Document.filename == filename)
                     .order_by(Document.version.desc())).scalars().first()
    version = (prev.version + 1) if prev else 1
    path = settings.docs_dir / f"{sha}.bin"
    path.write_bytes(crypto.encrypt_bytes(data))
    path.chmod(0o600)
    doc = Document(kind=kind, filename=filename, label=label, sha256=sha, version=version,
                   stored_path=str(path), text_content=extract_text(filename, data))
    s.add(doc); s.flush()
    audit.record(s, "user", "document.uploaded", "document", doc.id, {"kind": kind, "version": version})
    return doc


def read_document(doc: Document) -> bytes:
    return crypto.decrypt_bytes(Path(doc.stored_path).read_bytes())


FACT_SCHEMA = {
    "type": "object",
    "properties": {
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "value": {"type": "string"},
                    "excerpt": {"type": "string"},
                    "certain": {"type": "boolean"},
                },
                "required": ["key", "value", "excerpt", "certain"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["facts"],
    "additionalProperties": False,
}

FACT_SYSTEM = """Extract facts about the candidate from the document. Use only what the text states.
Never infer or embellish. Keys use dotted paths:
contact.name, contact.email, contact.phone, contact.city, contact.state, contact.linkedin_url,
education[i].school, education[i].degree, education[i].major, education[i].minor, education[i].gpa,
education[i].start, education[i].graduation (YYYY-MM or YYYY-MM-DD), education[i].honors,
work[i].employer, work[i].title, work[i].location, work[i].start, work[i].end, work[i].bullets (one per line),
leadership[i].organization, leadership[i].role, leadership[i].start, leadership[i].end, leadership[i].bullets,
skills.technical (comma list), skills.languages (comma list), certifications (comma list), awards (comma list).
'excerpt' is the verbatim text the fact came from. Set certain=false if the text is ambiguous."""


def extract_facts(s: Session, doc: Document) -> list[ProfileFact]:
    text = doc.text_content or ""
    if not text.strip():
        return []
    try:
        out = get_llm().json(FACT_SYSTEM, f"Document type: {doc.kind}\n\n{text[:40000]}", FACT_SCHEMA, max_tokens=12000)
    except LLMUnavailable:
        return []
    created = []
    norm = lambda x: re.sub(r"\s+", " ", x).lower().strip()
    for f in out.get("facts", []):
        key, value = f["key"].strip(), f["value"].strip()
        if not key or not value:
            continue
        excerpt = f.get("excerpt", "")
        grounded = bool(excerpt) and norm(excerpt)[:80] in norm(text)
        created.append(propose_fact(s, key, value, source="extraction", document_id=doc.id,
                                    excerpt=excerpt if grounded else None,
                                    uncertain=not (f.get("certain") and grounded)))
    audit.record(s, "agent", "profile.extracted", "document", doc.id, {"facts": len(created)})
    return created


def propose_fact(s: Session, key: str, value: str, source: str, document_id: str | None = None,
                 excerpt: str | None = None, uncertain: bool = True) -> ProfileFact:
    """Add a fact for review. If a different confirmed value exists, mark both conflicting."""
    existing = s.execute(select(ProfileFact).where(ProfileFact.key == key,
                                                   ProfileFact.status.in_(["confirmed", "needs_confirmation", "conflicting"]))).scalars().all()
    same = next((e for e in existing if e.value.strip().lower() == value.lower()), None)
    if same:
        return same
    status = "conflicting" if existing else "needs_confirmation"
    for e in existing:
        if e.status != "conflicting":
            _history(s, e, e.value, e.value, e.status, "conflicting", "agent", f"conflict with {source}")
            e.status = "conflicting"
    f = ProfileFact(key=key, value=value, status=status, source=source, source_document_id=document_id,
                    source_excerpt=excerpt)
    s.add(f); s.flush()
    _history(s, f, None, value, None, status, source, source)
    return f


def update_fact(s: Session, fact_id: str, value: str | None, status: str | None, actor: str = "user") -> ProfileFact:
    f = s.get(ProfileFact, fact_id)
    if not f:
        raise KeyError(fact_id)
    old_v, old_s = f.value, f.status
    if value is not None:
        f.value = value
    if status:
        f.status = status
        if status == "confirmed":
            f.confirmed_at = utcnow()
            # Confirming one value resolves the conflict: siblings become rejected.
            for o in s.execute(select(ProfileFact).where(ProfileFact.key == f.key, ProfileFact.id != f.id,
                                                         ProfileFact.status.in_(["confirmed", "conflicting", "needs_confirmation"]))).scalars():
                _history(s, o, o.value, o.value, o.status, "rejected", actor, "superseded")
                o.status = "rejected"
    _history(s, f, old_v, f.value, old_s, f.status, actor, "manual edit")
    audit.record(s, actor, "profile.fact_updated", "profile_fact", f.id, {"key": f.key, "status": f.status})
    return f


def _history(s, f, old_v, new_v, old_s, new_s, by, source):
    s.add(ProfileFactHistory(fact_id=f.id, key=f.key, old_value=old_v, new_value=new_v, old_status=old_s,
                             new_status=new_s, changed_by=by, source=source))
