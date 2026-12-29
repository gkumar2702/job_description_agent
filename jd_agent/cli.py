"""Commands for the terminal. Run `jd-agent --help`."""

from __future__ import annotations

import logging
import socket
import threading
import time
import webbrowser

import click
import httpx
from pydantic import ValidationError

from . import __version__
from .config import Settings
from .models import Problem


def _settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        wrong = "; ".join(f"JD_AGENT_{str(e['loc'][0]).upper()}: {e['msg']}" for e in exc.errors())
        raise click.ClickException(f"A setting is not valid. {wrong}") from None


@click.group()
@click.version_option(__version__)
def cli() -> None:
    """Interview preparation from a job description."""


@cli.command()
@click.option("--port", type=int, help="Port to listen on.  [default: 8020]")
@click.option("--open/--no-open", "open_page", default=True, help="Open the page in the browser.")
def start(port: int | None, open_page: bool) -> None:
    """Run the app and open its page. Stop it with Ctrl+C."""
    import uvicorn

    from .api import create_app

    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = _settings()
    port = port or settings.port
    url = f"http://localhost:{port}"
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            try:
                running = httpx.get(f"{url}/healthz", trust_env=False, timeout=3).json().get("app") == "jd-agent"
            except (httpx.HTTPError, ValueError, AttributeError):
                running = False
            if not running:
                raise click.ClickException(f"Port {port} is used by another program. Try --port {port + 1}.")
            click.echo(f"JD Agent is already running at {url}")
            if open_page:
                webbrowser.open(url)
            return

    def open_when_ready() -> None:
        for _ in range(60):
            try:
                if httpx.get(f"{url}/healthz", trust_env=False).is_success:
                    webbrowser.open(url)
                    return
            except httpx.HTTPError:
                time.sleep(0.25)

    if open_page:
        threading.Thread(target=open_when_ready, daemon=True).start()
    click.echo(f"JD Agent is running at {url}. Press Ctrl+C to stop.")
    uvicorn.run(create_app(settings), host="127.0.0.1", port=port, access_log=False, timeout_graceful_shutdown=5)


def _gmail():
    from .gmail import Gmail

    settings = _settings()
    settings.make_home()
    return Gmail(settings)


@cli.command("gmail-login")
def gmail_login() -> None:
    """Sign in to Google, so that the app can read job emails."""
    try:
        _gmail().login()
    except Problem as exc:
        raise click.ClickException(str(exc)) from None
    click.echo("Signed in. The page can now list job emails.")


@cli.command("gmail-logout")
def gmail_logout() -> None:
    """Delete the saved Google sign-in from this computer."""
    _gmail().logout()
    click.echo("Signed out.")
