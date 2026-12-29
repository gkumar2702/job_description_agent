"""Gmail with a fake service. Nothing here contacts Google or opens a browser."""

from __future__ import annotations

import base64
import json
import stat
from datetime import UTC, datetime, timedelta

import google_auth_oauthlib.flow
import httplib2
import pytest
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials
from googleapiclient.errors import HttpError
from oauthlib.oauth2 import AccessDeniedError

from jd_agent import gmail
from jd_agent.gmail import SCOPE, Gmail, job_query
from jd_agent.models import Problem

BODY = "Data Analyst at Northwind Bank in Pune. You have 4-6 years of experience with SQL."


def http_error(status: int, reason: str = "") -> HttpError:
    return HttpError(httplib2.Response({"status": status}), json.dumps({"error": {"errors": [{"reason": reason}]}}).encode())


class Call:
    def __init__(self, result: object) -> None:
        self.result = result

    def execute(self) -> object:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeService:
    """Emails by id. `errors` holds the errors that an email gives, one for each request."""

    def __init__(self, emails: dict[str, dict], errors: dict[str, list] | None = None, failure: Exception | None = None) -> None:
        self.emails, self.errors, self.failure = emails, errors or {}, failure
        self.batches: list[int] = []
        self.formats: list[str] = []

    def users(self):
        return self

    messages = users

    def list(self, userId: str, q: str, maxResults: int) -> Call:
        self.query = q
        return Call(self.failure or ({"messages": [{"id": i} for i in self.emails][:maxResults]} if self.emails else {}))

    def get(self, userId: str, id: str, format: str, metadataHeaders: list[str] | None = None) -> Call:
        self.formats.append(format)
        waiting = self.errors.get(id)
        return Call(self.failure or (waiting.pop(0) if waiting else self.emails[id]))

    def new_batch_http_request(self, callback):
        service = self

        class Batch:
            def __init__(self) -> None:
                self.calls: list[tuple[str, Call]] = []

            def add(self, call: Call, request_id: str) -> None:
                self.calls.append((request_id, call))

            def execute(self) -> None:
                service.batches.append(len(self.calls))
                for request_id, call in self.calls:
                    failed = isinstance(call.result, Exception)
                    callback(request_id, None if failed else call.result, call.result if failed else None)

        return Batch()


def email(message_id: str, minute: int, subject: str = "Data Analyst") -> dict:
    received = datetime(2026, 12, 1, 9, minute, tzinfo=UTC)
    return {"id": message_id, "internalDate": str(int(received.timestamp() * 1000)), "snippet": "Tom &amp; Asha\u200c\u200c",
            "payload": {"headers": [{"name": "Subject", "value": subject}, {"name": "From", "value": "Asha <a@example.com>"}]}}


def save_token(settings, minutes: int = 60, **changes) -> None:
    expiry = (datetime.now(UTC) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    settings.google_token_file.write_text(json.dumps({
        "token": "old", "refresh_token": "r", "client_id": "c", "client_secret": "s", "scopes": [SCOPE],
        "token_uri": "https://example.com/token", "expiry": expiry} | changes))


def signed_in(settings, service: FakeService) -> Gmail:
    save_token(settings)
    return Gmail(settings, lambda _: service)


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(gmail.time, "sleep", lambda _: None)


# Status


def test_status_explains_each_step(settings):
    mail = Gmail(settings)
    status = mail.status()
    assert not status["configured"] and not status["signed_in"]
    for part in (str(settings.google_client_file), gmail.CLIENTS, "Desktop app", "Gmail API", "gmail-login"):
        assert part in status["problem"]
    settings.google_client_file.write_text("{}")
    status = mail.status()
    assert status["configured"] and not status["signed_in"] and "not signed in" in status["problem"]
    save_token(settings, minutes=-60)
    assert mail.status() == {"configured": True, "signed_in": True, "problem": ""}


@pytest.mark.parametrize("scopes", [["other"], None])
def test_token_without_permission(settings, scopes):
    settings.google_client_file.write_text("{}")
    save_token(settings, scopes=scopes)
    assert "does not allow" in Gmail(settings).status()["problem"]


@pytest.mark.parametrize("content", ["", "[]", "{}", "not json"])
def test_damaged_token(settings, content):
    settings.google_token_file.write_text(content)
    with pytest.raises(Problem, match="can't be read"):
        Gmail(settings).list_jobs()


def test_logout(settings):
    save_token(settings)
    mail = Gmail(settings)
    mail.logout()
    mail.logout()
    assert not settings.google_token_file.exists() and not mail.status()["signed_in"]


# Refresh


def test_expired_token_is_refreshed_and_saved(settings, monkeypatch):
    def refresh(self, request):
        self.token, self.expiry = "new", datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1)

    monkeypatch.setattr(Credentials, "refresh", refresh)
    save_token(settings, minutes=-60)
    used = []
    Gmail(settings, lambda creds: used.append(creds.token) or FakeService({})).list_jobs()
    saved = json.loads(settings.google_token_file.read_text())
    assert used == ["new"] and saved["token"] == "new" and saved["refresh_token"] == "r"
    assert stat.S_IMODE(settings.google_token_file.stat().st_mode) == 0o600
    assert [f.name for f in settings.home.iterdir()] == [settings.google_token_file.name]


def test_withdrawn_sign_in_shows_in_status_until_the_next_login(settings, monkeypatch):
    def refresh(self, request):
        raise RefreshError("invalid_grant")

    monkeypatch.setattr(Credentials, "refresh", refresh)
    save_token(settings, minutes=-60)
    mail = Gmail(settings)
    with pytest.raises(Problem, match="7 days"):
        mail.list_jobs()
    assert not mail.status()["signed_in"] and "gmail-login" in mail.status()["problem"]
    save_token(settings)
    assert mail.status()["signed_in"]


def test_offline_refresh(settings, monkeypatch):
    def refresh(self, request):
        raise TransportError("no route")

    monkeypatch.setattr(Credentials, "refresh", refresh)
    save_token(settings, minutes=-60)
    mail = Gmail(settings)
    with pytest.raises(Problem, match="internet connection"):
        mail.list_jobs()
    assert mail.status()["signed_in"]


# List


def test_list_is_newest_first_and_readable(settings):
    service = FakeService({"a": email("a", 1), "b": email("b", 5, "=?UTF-8?B?UsO0bGU=?="), "c": email("c", 3, "")})
    items = signed_in(settings, service).list_jobs(days=7)
    assert [(i.id, i.subject) for i in items] == [("b", "Rôle"), ("c", "(no subject)"), ("a", "Data Analyst")]
    assert (items[0].date, items[0].sender, items[0].snippet) == ("2026-12-01T09:05:00+00:00", "Asha <a@example.com>", "Tom & Asha")
    assert set(service.formats) == {"metadata"} and service.batches == [3]
    assert "newer_than:7d" in service.query


def test_many_emails_use_few_requests(settings):
    service = FakeService({f"m{i}": email(f"m{i}", i) for i in range(45)})
    assert len(signed_in(settings, service).list_jobs(limit=45)) == 45
    assert service.batches == [20, 20, 5]


def test_no_emails(settings):
    assert signed_in(settings, FakeService({})).list_jobs() == []


def test_refused_emails_are_read_again_and_deleted_ones_left_out(settings):
    service = FakeService({i: email(i, 1) for i in "abc"}, {"a": [http_error(429)], "b": [http_error(404)]})
    assert sorted(i.id for i in signed_in(settings, service).list_jobs()) == ["a", "c"]
    assert service.batches == [3, 1]


def test_list_is_never_silently_incomplete(settings):
    service = FakeService({"a": email("a", 1)}, {"a": [http_error(429), http_error(429)]})
    with pytest.raises(Problem, match="limit"):
        signed_in(settings, service).list_jobs()


def test_query_leaves_out_bulk_email():
    query = job_query(30)
    assert "from:inmail-hit-reply@linkedin.com" in query and '"job description"' in query
    assert "-from:jobalerts-noreply@linkedin.com" in query and '-subject:"newsletter"' in query


# Read


def test_read(settings):
    raw = base64.urlsafe_b64encode(f"Subject: Analyst\r\nFrom: a@example.com\r\n\r\n{BODY}".encode()).decode().rstrip("=")
    service = FakeService({"a": {"id": "a", "raw": raw}})
    source = signed_in(settings, service).read("a")
    assert source.model_dump() == {"text": BODY, "title": "Analyst", "sender": "a@example.com", "kind": "gmail"}
    assert service.formats == ["raw"]


@pytest.mark.parametrize(("error", "message"), [
    (http_error(401), "expired"),
    (http_error(403, "accessNotConfigured"), "not enabled"),
    (http_error(403, "insufficientPermissions"), "does not allow"),
    (http_error(403, "userRateLimitExceeded"), "limit"),
    (http_error(429), "limit"),
    (http_error(404), "deleted"),
    (http_error(503), "error 503"),
    (httplib2.ServerNotFoundError("x"), "internet"),
    (TimeoutError(), "internet"),
    (RefreshError("x"), "expired"),
])
def test_failures_are_explained(settings, error, message):
    mail = signed_in(settings, FakeService({"a": {}}, failure=error))
    with pytest.raises(Problem, match=message):
        mail.read("a")
    with pytest.raises(Problem):
        mail.list_jobs()


# Login


class FakeFlow:
    def __init__(self, result: object) -> None:
        self.result = result

    def from_client_secrets_file(self, file: str, scopes: list[str]) -> FakeFlow:
        self.scopes = scopes
        return self

    def run_local_server(self, **options) -> object:
        self.options = options
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def creds(scopes: list[str], refresh_token: str | None = "r") -> Credentials:
    return Credentials("t", refresh_token=refresh_token, client_id="c", client_secret="s", scopes=[SCOPE], granted_scopes=scopes)


def login(settings, monkeypatch, result: object) -> FakeFlow:
    flow = FakeFlow(result)
    monkeypatch.setattr(google_auth_oauthlib.flow, "InstalledAppFlow", flow)
    settings.google_client_file.write_text('{"installed": {}}')
    Gmail(settings).login()
    return flow


def test_login_saves_a_private_token(settings, monkeypatch):
    flow = login(settings, monkeypatch, creds([SCOPE]))
    assert flow.scopes == [SCOPE] and flow.options["host"] == "localhost" and flow.options["port"] == 0
    assert stat.S_IMODE(settings.google_token_file.stat().st_mode) == 0o600
    assert Gmail(settings).status()["signed_in"]


@pytest.mark.parametrize(("result", "message"), [
    (creds(["openid"]), "Permission to read email"),
    (Warning("Scope has changed"), "Permission to read email"),
    (creds([SCOPE], None), "lasting"),
    (AccessDeniedError(), "test user"),
    (google_auth_oauthlib.flow.WSGITimeoutError(), "5 minutes"),
    (ConnectionError(), "internet"),
])
def test_login_failures(settings, monkeypatch, result, message):
    with pytest.raises(Problem, match=message):
        login(settings, monkeypatch, result)
    assert not settings.google_token_file.exists()


def test_login_needs_a_desktop_client(settings):
    with pytest.raises(Problem, match="not set up"):
        Gmail(settings).login()
    for content in ('{"web": {}}', "not json", '{"installed": {}}'):
        settings.google_client_file.write_text(content)
        with pytest.raises(Problem, match="Desktop app"):
            Gmail(settings).login()
