import json
import os
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mc_helper.shared.config import Settings
from tests.conftest import iso, new_id

JSON = {"Accept": "application/json"}
EM_DASH = chr(0x2014)
API = Path(__file__).resolve().parents[1] / "src" / "mc_helper" / "api"


def _write_result(control_dir: Path, rid: str, ok: bool, message: str) -> None:
    doc = {"id": rid, "ok": ok, "message": message, "ts": iso(datetime.now(UTC))}
    (control_dir / "results" / f"{rid}.json").write_text(json.dumps(doc))


def _press(client: TestClient, csrf: str, action: str = "backup_now", **data: str) -> str:
    """Press a button and return the request id from the redirect."""
    response = client.post(
        f"/actions/{action}", data={"csrf": csrf, **data}, follow_redirects=False
    )
    assert response.status_code == 303
    match = re.fullmatch(r"/\?r=([0-9a-f-]{36})", response.headers["location"])
    assert match
    return match.group(1)


def test_post_returns_at_once_without_a_result(
    logged_in: tuple[TestClient, str], control_dir: Path
) -> None:
    client, csrf = logged_in
    started = time.monotonic()
    request_id = _press(client, csrf)
    assert time.monotonic() - started < 1.0
    assert (control_dir / "requests" / f"{request_id}.json").exists()
    assert list((control_dir / "results").iterdir()) == []


def test_pending_banner_has_a_spinner_and_a_fallback_link(
    logged_in: tuple[TestClient, str],
) -> None:
    client, csrf = logged_in
    request_id = _press(client, csrf, "restart")
    html = client.get(f"/?r={request_id}").text
    assert 'class="spinner"' in html
    assert f'data-result-url="/actions/result/{request_id}"' in html
    assert "Working on it..." in html
    assert "do not press the button again" in html
    assert f'href="/?r={request_id}">Check again' in html
    assert EM_DASH not in html


def test_the_page_after_a_result_is_in_shows_it_without_a_spinner(
    logged_in: tuple[TestClient, str], control_dir: Path
) -> None:
    client, csrf = logged_in
    request_id = _press(client, csrf)
    _write_result(control_dir, request_id, True, "Backup saved.")
    html = client.get(f"/?r={request_id}").text
    assert "Done!" in html
    assert "Backup saved." in html
    assert 'class="spinner"' not in html
    assert "data-result-url" not in html


def test_the_failure_result_is_shown(logged_in: tuple[TestClient, str], control_dir: Path) -> None:
    client, csrf = logged_in
    request_id = _press(client, csrf)
    _write_result(control_dir, request_id, False, "Server said no.")
    html = client.get(f"/?r={request_id}").text
    assert "That did not work" in html
    assert "Server said no." in html


def test_result_endpoint_requires_login(client: TestClient) -> None:
    rid = new_id()
    page = client.get(f"/actions/result/{rid}", follow_redirects=False)
    assert page.status_code == 303
    assert page.headers["location"] == "/login"
    api = client.get(f"/actions/result/{rid}", headers=JSON)
    assert api.status_code == 401
    assert api.json()["state"] == "login"


@pytest.mark.parametrize("bad", ["not-a-uuid", "7d0bb8c6", "%2e%2e", "x" * 36, "0" * 36])
def test_result_endpoint_rejects_bad_ids(logged_in: tuple[TestClient, str], bad: str) -> None:
    client, _ = logged_in
    response = client.get(f"/actions/result/{bad}", headers=JSON)
    assert response.status_code in (400, 404)
    assert response.json()["state"] == "error"


def test_result_endpoint_reports_pending_done_and_failed(
    logged_in: tuple[TestClient, str], control_dir: Path
) -> None:
    client, _ = logged_in
    pending_id, done_id, failed_id = new_id(), new_id(), new_id()
    _write_result(control_dir, done_id, True, "All good.")
    _write_result(control_dir, failed_id, False, "Nope.")
    for rid, state, message in [
        (done_id, "done", "All good."),
        (failed_id, "failed", "Nope."),
    ]:
        response = client.get(f"/actions/result/{rid}", headers=JSON)
        assert response.status_code == 200
        assert response.json() == {"state": state, "message": message}
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["content-type"].startswith("application/json")
    pending = client.get(f"/actions/result/{pending_id}", headers=JSON)
    assert pending.json()["state"] == "pending"
    assert "do not press the button again" in pending.json()["message"]
    assert pending.headers["cache-control"] == "no-store"
    assert "frame-ancestors" in pending.headers["content-security-policy"]


def test_a_hostile_result_message_is_data_not_markup(
    logged_in: tuple[TestClient, str], control_dir: Path
) -> None:
    client, _ = logged_in
    rid = new_id()
    _write_result(control_dir, rid, True, "<img src=x onerror=alert(1)>")
    response = client.get(f"/actions/result/{rid}", headers=JSON)
    assert response.json()["message"] == "<img src=x onerror=alert(1)>"
    assert response.headers["content-type"].startswith("application/json")
    page = client.get(f"/?r={rid}").text
    assert "<img src=x" not in page
    assert "&lt;img src=x onerror=alert(1)&gt;" in page
    script = (API / "static" / "app.js").read_text(encoding="utf-8")
    assert "innerHTML" not in script
    assert "textContent" in script


def test_pages_and_scripts_respect_the_content_security_policy() -> None:
    for path in (API / "templates").glob("*.html"):
        html = path.read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\ssrc=)", html), path
        assert not re.search(r"\sstyle=", html), path
        assert not re.search(r"\son[a-z]+=", html), path
    script = (API / "static" / "app.js").read_text(encoding="utf-8")
    assert "eval(" not in script
    assert "https://" not in script


def test_only_the_pressed_button_is_disabled_by_the_script() -> None:
    script = (API / "static" / "app.js").read_text(encoding="utf-8")
    assert 'form.querySelectorAll("button")' in script
    assert 'getElementById("working")' not in script


def test_the_blocking_wait_settings_are_gone(make_settings: Callable[..., Settings]) -> None:
    # Unknown names (a leftover environment variable, say) are ignored when settings load, so
    # an existing deployment that still sets them keeps booting; they are just not fields.
    settings = make_settings(result_timeout_seconds=5)
    assert not hasattr(settings, "result_timeout_seconds")
    assert not hasattr(settings, "result_poll_seconds")


def test_an_action_refused_while_not_answering_still_redirects_nowhere(
    logged_in: tuple[TestClient, str], write_status: Callable[..., None], control_dir: Path
) -> None:
    client, csrf = logged_in
    write_status(updated="2020-01-01T00:00:00Z")
    response = client.post("/actions/backup_now", data={"csrf": csrf}, follow_redirects=False)
    assert response.status_code == 503
    assert list((control_dir / "requests").iterdir()) == []


def test_the_policy_lets_the_page_poll_its_own_origin_only(client: TestClient) -> None:
    policy = client.get("/login").headers["content-security-policy"]
    assert "connect-src 'self'" in policy
    assert "default-src 'none'" in policy
    assert "unsafe-inline" not in policy


@pytest.fixture
def io_events(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record `scandir:<folder>` and `open:<file>` calls, in order, as the app makes them."""
    events: list[str] = []
    real_scandir = os.scandir
    real_open = os.open

    def scandir(path: str | os.PathLike[str]) -> object:
        events.append(f"scandir:{Path(path).name}")
        return real_scandir(path)

    def opening(path: str | os.PathLike[str], flags: int, *args: int) -> int:
        events.append(f"open:{Path(path).name}")
        return real_open(path, flags, *args)

    monkeypatch.setattr(os, "scandir", scandir)
    monkeypatch.setattr(os, "open", opening)
    return events


def test_the_poll_path_lists_the_results_folder_before_opening_the_file(
    logged_in: tuple[TestClient, str], control_dir: Path, io_events: list[str]
) -> None:
    client, _ = logged_in
    rid = new_id()
    _write_result(control_dir, rid, True, "Done.")
    io_events.clear()
    assert client.get(f"/actions/result/{rid}", headers=JSON).json()["state"] == "done"
    assert io_events.index("scandir:results") < io_events.index(f"open:{rid}.json")


def _action_buttons(html: str) -> list[str]:
    found = re.findall(r'<form method="post" action="/actions/[a-z_]+".*?<button[^>]*>', html, re.S)
    assert found
    return found


def test_every_action_button_is_disabled_while_a_request_is_pending(
    logged_in: tuple[TestClient, str],
) -> None:
    client, csrf = logged_in
    request_id = _press(client, csrf)
    html = client.get(f"/?r={request_id}").text
    buttons = _action_buttons(html)
    assert len(buttons) >= 10
    assert all(" disabled" in button.rsplit("<button", 1)[1] for button in buttons)
    assert 'action="/logout"' in html
    logout = re.search(r'action="/logout".*?<button[^>]*>', html, re.S)
    assert logout
    assert " disabled" not in logout.group(0).rsplit("<button", 1)[1]


def test_action_buttons_are_enabled_once_the_result_is_in_and_on_a_plain_visit(
    logged_in: tuple[TestClient, str], control_dir: Path
) -> None:
    client, csrf = logged_in
    request_id = _press(client, csrf)
    _write_result(control_dir, request_id, True, "Backup saved.")
    for url in (f"/?r={request_id}", "/"):
        buttons = _action_buttons(client.get(url).text)
        assert buttons
        assert all(" disabled" not in button.rsplit("<button", 1)[1] for button in buttons)


def test_the_activity_list_shows_the_result_after_it_is_written(
    logged_in: tuple[TestClient, str], control_dir: Path
) -> None:
    client, csrf = logged_in
    request_id = _press(client, csrf)
    _write_result(control_dir, request_id, True, "Backup saved, all fine.")
    html = client.get("/").text
    assert "What happened lately" in html
    assert "Backup saved, all fine." in html


@pytest.mark.parametrize(
    ("accept", "json_expected"),
    [
        ("application/json", True),
        ("APPLICATION/JSON", True),
        ("text/html, application/json;q=0.5", True),
        ("application/json; q=1.0", True),
        ("application/json;q=0", False),
        ("application/json;q=0, text/html", False),
        ("text/html", False),
        ("application/jsonx", False),
        ("*/*", False),
    ],
)
def test_json_errors_follow_the_accept_header(
    logged_in: tuple[TestClient, str], accept: str, json_expected: bool
) -> None:
    client, _ = logged_in
    response = client.get("/actions/result/not-a-uuid", headers={"Accept": accept})
    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/json") is json_expected


def _pageshow_block() -> tuple[str, str]:
    """The whole script and the pageshow handler inside it."""
    script = (API / "static" / "app.js").read_text(encoding="utf-8")
    start = script.index('window.addEventListener("pageshow"')
    end = script.index(chr(10) + "});", start)
    return script, script[start:end]


def test_a_restored_page_only_gets_back_buttons_the_script_disabled() -> None:
    script, block = _pageshow_block()
    assert 'setAttribute("data-js-disabled", "1")' in script
    assert 'querySelectorAll("button[data-js-disabled]")' in block
    # Never a blanket re-enable: server-rendered disabled buttons belong to a pending request.
    assert 'querySelectorAll("button")' not in block
    assert "button.disabled = false" in block


def test_a_restored_pending_page_is_reloaded_so_the_server_stays_in_charge() -> None:
    _, block = _pageshow_block()
    assert block.index("[data-result-url]") < block.index("window.location.reload()")
    assert block.index("window.location.reload()") < block.index("data-js-disabled")
