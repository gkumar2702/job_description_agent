"""Lists and reads job emails from Gmail. Read-only: it never sends, changes or deletes email."""

from __future__ import annotations

import base64
import binascii
import html
import json
import os
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any

from google.auth.exceptions import GoogleAuthError, RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from . import reader
from .config import Settings
from .models import MailItem, Problem, Source

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
CLIENTS = "https://console.cloud.google.com/auth/clients"
GMAIL_API = "https://console.cloud.google.com/apis/library/gmail.googleapis.com"
LOGIN = "Run `jd-agent gmail-login` in a terminal."
EXPIRED = (f"The Google sign-in has expired or was withdrawn. {LOGIN} "
           "Google ends it after 7 days while your Google Cloud project is in testing.")
OFFLINE = "Google can't be reached. Check the internet connection, then try again."
BATCH = 20  # Gmail refuses larger batches when the emails are read at the same time

SENDERS = ("hit-reply@linkedin.com", "inmail-hit-reply@linkedin.com", "naukri.com", "indeed.com", "instahyre.com",
           "hirist.com", "hirist.tech", "iimjobs.com", "wellfound.com", "greenhouse-mail.io", "greenhouse.io", "lever.co",
           "ashbyhq.com", "smartrecruiters.com", "myworkday.com")
SUBJECTS = ("hiring", "job", "opportunity", "opening", "interview", "role", "position", "vacancy", "recruiter")
PHRASES = ("job description", "we are hiring", "is hiring", "your profile", "interview process")
BULK_SENDERS = ("jobalerts-noreply@linkedin.com", "jobs-listings@linkedin.com", "jobs-noreply@linkedin.com",
                "notifications-noreply@linkedin.com", "messages-noreply@linkedin.com", "invitations@linkedin.com",
                "updates-noreply@linkedin.com", "newsletters-noreply@linkedin.com", "editors-noreply@linkedin.com",
                "jobalert.indeed.com", "alert@indeed.com")
BULK_SUBJECTS = ("job alert", "jobs for you", "new jobs", "newsletter", "digest")


def job_query(days: int) -> str:
    wanted = [f"from:{s}" for s in SENDERS] + [f"subject:{s}" for s in SUBJECTS] + [f'"{p}"' for p in PHRASES]
    unwanted = [f"-from:{s}" for s in BULK_SENDERS] + [f'-subject:"{s}"' for s in BULK_SUBJECTS]
    return f"newer_than:{days}d -in:sent -in:drafts -in:chats {{{' '.join(wanted)}}} {' '.join(unwanted)}"


class Gmail:
    def __init__(self, settings: Settings, _service: Callable[[Credentials], Any] | None = None) -> None:
        self.settings = settings
        self._service = _service or _google_service
        self._lock = threading.Lock()  # two threads must not refresh the same sign-in
        self._refused = 0  # change time of a token file that Google refused

    def status(self) -> dict:
        """{"configured": bool, "signed_in": bool, "problem": str}. Fast, no network."""
        configured, signed_in, problem = self.settings.google_client_file.is_file(), False, ""
        try:
            self._saved()
            signed_in = True
        except Problem as exc:
            problem = str(exc)
        if not signed_in and not configured:
            problem = self._no_client()
        return {"configured": configured, "signed_in": signed_in, "problem": problem}

    def login(self) -> None:
        """Open the browser for Google sign-in and save the token. Used by the command line only."""
        from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
        from oauthlib.oauth2 import OAuth2Error

        file = self.settings.google_client_file
        if not file.is_file():
            raise Problem(self._no_client())
        try:
            if "installed" not in json.loads(file.read_text()):
                raise ValueError
            flow = InstalledAppFlow.from_client_secrets_file(str(file), [SCOPE])
        except (ValueError, KeyError, TypeError):
            raise Problem(f"{file} is not a client file for a desktop app. Create an OAuth client of the type "
                          f'"Desktop app" at {CLIENTS} and download its JSON file.') from None
        except OSError as exc:
            raise Problem(f"{file} can't be read: {exc.strerror}.") from None
        not_allowed = f"Permission to read email was not given. {LOGIN} Tick the box for reading Gmail."
        try:
            # prompt=consent: without it, Google leaves out the refresh token at a second sign-in.
            creds = flow.run_local_server(host="localhost", port=0, timeout_seconds=300, prompt="consent")
        except WSGITimeoutError:
            raise Problem(f"The sign-in was not finished within 5 minutes. {LOGIN}") from None
        except Warning:  # oauthlib raises this when the granted permissions differ from the requested ones
            raise Problem(not_allowed) from None
        except OAuth2Error as exc:
            if exc.error == "access_denied":
                raise Problem(f"The sign-in was cancelled or refused. {LOGIN} If Google refuses your account, "
                              "add it as a test user of your Google Cloud project.") from None
            raise Problem(f"Google refused the sign-in ({exc.error}). Check the client file at {file}.") from None
        except (OSError, GoogleAuthError):
            raise Problem(OFFLINE) from None
        granted = creds.granted_scopes or creds.scopes or []
        if SCOPE not in (granted.split() if isinstance(granted, str) else granted):
            raise Problem(not_allowed)
        if not creds.refresh_token:
            raise Problem(f"Google did not return a lasting sign-in. {LOGIN}")
        self._save(creds)

    def logout(self) -> None:
        """Delete the saved token."""
        self.settings.google_token_file.unlink(missing_ok=True)

    def list_jobs(self, days: int = 30, limit: int = 40) -> list[MailItem]:
        """Newest first. Blocking, the API runs it in a thread. Raises Problem."""
        service = self._connect()
        found = _call(service.users().messages().list(userId="me", q=job_query(days), maxResults=min(limit, 100)).execute)
        emails = self._headers(service, [m["id"] for m in found.get("messages", [])])
        return [_item(m) for m in sorted(emails, key=lambda m: int(m.get("internalDate", 0)), reverse=True)]

    def read(self, message_id: str) -> Source:
        """Blocking. Raises Problem."""
        messages = self._connect().users().messages()
        raw = _call(messages.get(userId="me", id=message_id, format="raw").execute).get("raw", "")
        try:
            data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        except (binascii.Error, ValueError):
            raise Problem("Gmail returned a damaged email. Try again.") from None
        return reader.read_apart("email", "", data).model_copy(update={"kind": "gmail"})

    def _headers(self, service: Any, ids: list[str]) -> list[dict]:
        """Subject, sender and date of each email, in a few requests."""
        emails: list[dict] = []
        errors: dict[str, Exception] = {}

        def keep(request_id: str, response: dict, error: Exception | None) -> None:
            if error:
                errors[request_id] = error
            else:
                emails.append(response)

        for attempt in range(2):
            errors.clear()
            for start in range(0, len(ids), BATCH):
                batch = service.new_batch_http_request(callback=keep)
                for message_id in ids[start:start + BATCH]:
                    batch.add(service.users().messages().get(
                        userId="me", id=message_id, format="metadata", metadataHeaders=["Subject", "From", "Date"],
                    ), request_id=message_id)
                _call(batch.execute)
            # An email can be deleted between the two requests.
            ids = [i for i, error in errors.items() if getattr(error, "status_code", 0) != 404]
            if not ids:
                return emails
            if attempt == 0:
                time.sleep(1)  # Gmail refuses single emails of a batch when there are too many at once
        raise _explain(errors[ids[0]]) from errors[ids[0]]

    # Sign-in

    def _no_client(self) -> str:
        return (f'Gmail is not set up. Enable the Gmail API at {GMAIL_API}, create an OAuth client of the type "Desktop app" '
                f"at {CLIENTS}, download its JSON file and save it as {self.settings.google_client_file}. Then run `jd-agent gmail-login`.")

    def _saved(self) -> Credentials:
        file = self.settings.google_token_file
        try:
            changed = file.stat().st_mtime_ns
            info = json.loads(file.read_text())
            granted = info.get("scopes") or []
            creds = Credentials.from_authorized_user_info(info)
        except FileNotFoundError:
            raise Problem(f"You are not signed in to Google. {LOGIN}") from None
        except (OSError, ValueError, TypeError, AttributeError):
            raise Problem(f"The saved Google sign-in can't be read. {LOGIN}") from None
        if SCOPE not in (granted.split() if isinstance(granted, str) else granted):
            raise Problem(f"The saved Google sign-in does not allow reading Gmail. {LOGIN}")
        if changed == self._refused:
            raise Problem(EXPIRED)
        return creds

    def _connect(self) -> Any:
        with self._lock:
            creds = self._saved()
            if not creds.valid:
                changed = self.settings.google_token_file.stat().st_mtime_ns
                try:
                    creds.refresh(partial(Request(), timeout=20))
                except RefreshError as exc:
                    if exc.retryable:
                        raise Problem("Google's sign-in service has a problem. Try again in a few minutes.") from exc
                    self._refused = changed
                    raise Problem(EXPIRED) from exc
                except TransportError as exc:
                    raise Problem(OFFLINE) from exc
                self._save(creds)
        return self._service(creds)

    def _save(self, creds: Credentials) -> None:
        file = self.settings.google_token_file
        handle, name = tempfile.mkstemp(dir=file.parent, prefix=".google_token")  # created with mode 0600
        try:
            with os.fdopen(handle, "w") as out:
                out.write(creds.to_json())
            os.replace(name, file)
        except BaseException:
            os.unlink(name)
            raise


def _google_service(creds: Credentials) -> Any:
    from googleapiclient.discovery import build  # slow to import, and not needed without Gmail

    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _item(message: dict) -> MailItem:
    headers = {h["name"].lower(): h["value"] for h in message.get("payload", {}).get("headers", [])}
    received = datetime.fromtimestamp(int(message.get("internalDate", 0)) / 1000, UTC)
    return MailItem(id=message["id"], subject=reader.header(headers.get("subject")) or "(no subject)",
                    sender=reader.header(headers.get("from")), date=received.isoformat(timespec="seconds"),
                    snippet=reader.tidy(html.unescape(message.get("snippet", ""))))


def _call(execute: Callable[[], Any]) -> Any:
    from googleapiclient.errors import Error
    from httplib2 import HttpLib2Error

    try:
        return execute()
    except (Error, HttpLib2Error, GoogleAuthError, OSError) as exc:
        raise _explain(exc) from exc


def _explain(exc: Exception) -> Problem:
    """What a failed request means for the user."""
    from googleapiclient.errors import HttpError

    if isinstance(exc, RefreshError):
        return Problem(EXPIRED)
    if not isinstance(exc, HttpError):
        return Problem(OFFLINE)
    if exc.resp is None:  # a damaged answer to a batch
        return Problem("Gmail gave an answer that can't be read. Try again.")
    status, detail = exc.status_code, exc.content.decode(errors="replace").lower()
    if status == 401:
        return Problem(EXPIRED)
    if "accessnotconfigured" in detail or "service_disabled" in detail:
        return Problem(f"The Gmail API is not enabled in your Google Cloud project. Enable it at {GMAIL_API}, wait a minute, then try again.")
    if status == 429 or "ratelimitexceeded" in detail or "quota" in detail:
        return Problem("Gmail's limit for requests was reached. Wait a few minutes, then try again.")
    if status == 403:
        return Problem(f"Google does not allow reading this mailbox. {LOGIN} Tick the box for reading Gmail.")
    if status in (400, 404):
        return Problem("This email can't be found in Gmail. It may have been deleted. Load the list again.")
    return Problem(f"Gmail has a problem (error {status}). Try again in a few minutes.")
