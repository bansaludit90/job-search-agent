"""Gmail adapter, read-only (gmail.readonly).

Setup (one time): create a Google Cloud OAuth client of type "Desktop app", download
its JSON, and choose it on the Connections screen. The token is stored in the
macOS Keychain, never on disk. While the Google app is in Testing mode, Google
expires the sign-in 7 days after consent; the Connections screen shows when.
"""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr, parsedate_to_datetime

from .. import crypto
from ..pipeline.normalize import normalize_company  # noqa: F401
from ..sources.base import html_to_text
from .base import MailItem

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
TOKEN_KEY = "gmail-token"
CLIENT_KEY = "gmail-client-config"

# Only look at mail that could be about jobs; skips personal mail entirely.
QUERY = ("(application OR applying OR applied OR interview OR assessment OR candidate OR offer OR "
         "recruit OR recruiting OR talent OR position OR role OR \"thank you for your interest\" OR "
         "hirevue OR codesignal OR hackerrank OR greenhouse OR lever OR workday OR ashby OR icims OR "
         "smartrecruiters OR handshake OR linkedin OR indeed) -category:promotions -category:social")


class GmailProvider:
    name = "gmail"

    def __init__(self):
        self._service = None

    # ----- connection -----
    def store_client_config(self, client_json: str) -> None:
        data = json.loads(client_json)
        if "installed" not in data:
            raise ValueError("Use an OAuth client of type 'Desktop app'")
        crypto.set_secret(CLIENT_KEY, client_json)

    def connect_interactive(self) -> dict:
        """Opens the Google consent page in the default browser (local loopback flow)."""
        from google_auth_oauthlib.flow import InstalledAppFlow
        cfg = crypto.get_secret(CLIENT_KEY)
        if not cfg:
            raise RuntimeError("Upload your Google OAuth client file first")
        flow = InstalledAppFlow.from_client_config(json.loads(cfg), SCOPES)
        creds = flow.run_local_server(port=0, open_browser=True, prompt="consent",
                                      authorization_prompt_message="", success_message=
                                      "Gmail connected. You can close this tab and return to the dashboard.")
        crypto.set_secret(TOKEN_KEY, creds.to_json())
        self._service = None
        profile = self.service().users().getProfile(userId="me").execute()
        return {"account": profile.get("emailAddress"), "scopes": list(creds.scopes or SCOPES),
                "expires_hint": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()}

    def _creds(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        raw = crypto.get_secret(TOKEN_KEY)
        if not raw:
            return None
        creds = Credentials.from_authorized_user_info(json.loads(raw), SCOPES)
        if not creds.valid and creds.refresh_token:
            try:
                creds.refresh(Request())
                crypto.set_secret(TOKEN_KEY, creds.to_json())
            except Exception as e:  # expired or revoked: user must reconnect
                raise ReconnectNeeded("Gmail sign-in expired; reconnect on the Connections screen") from e
        return creds

    def is_connected(self) -> bool:
        return crypto.get_secret(TOKEN_KEY) is not None

    def service(self):
        if self._service is None:
            from googleapiclient.discovery import build
            creds = self._creds()
            if creds is None:
                raise ReconnectNeeded("Gmail is not connected")
            self._service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return self._service

    def disconnect(self) -> None:
        raw = crypto.get_secret(TOKEN_KEY)
        if raw:
            try:
                import httpx
                tok = json.loads(raw).get("refresh_token") or json.loads(raw).get("token")
                httpx.post("https://oauth2.googleapis.com/revoke", params={"token": tok}, timeout=10)
            except Exception:
                pass
        crypto.delete_secret(TOKEN_KEY)
        self._service = None

    # ----- reading -----
    def list_since(self, since: datetime):
        svc = self.service()
        q = f"{QUERY} after:{int(since.timestamp())}"
        page = None
        while True:
            resp = svc.users().messages().list(userId="me", q=q, pageToken=page, maxResults=100).execute()
            for m in resp.get("messages", []):
                full = svc.users().messages().get(userId="me", id=m["id"], format="full").execute()
                yield self._to_item(full)
            page = resp.get("nextPageToken")
            if not page:
                break

    def _to_item(self, msg: dict) -> MailItem:
        headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
        name, addr = parseaddr(headers.get("from", ""))
        try:
            received = parsedate_to_datetime(headers.get("date"))
        except Exception:
            received = datetime.fromtimestamp(int(msg.get("internalDate", 0)) / 1000, tz=timezone.utc)
        return MailItem(provider=self.name, message_id=msg["id"], thread_id=msg.get("threadId"),
                        sender_name=name, sender_email=addr.lower(), subject=headers.get("subject", ""),
                        received_at=received, body_text=_body(msg.get("payload", {}))[:20000],
                        web_link=f"https://mail.google.com/mail/u/0/#all/{msg['id']}")


class ReconnectNeeded(Exception):
    pass


def _body(payload: dict) -> str:
    texts, htmls = [], []

    def walk(p):
        mt = p.get("mimeType", "")
        data = (p.get("body") or {}).get("data")
        if data:
            raw = base64.urlsafe_b64decode(data + "===").decode("utf-8", "replace")
            (texts if mt == "text/plain" else htmls if mt == "text/html" else texts).append(raw)
        for c in p.get("parts") or []:
            walk(c)

    walk(payload)
    return "\n".join(texts) if texts else html_to_text("\n".join(htmls))
