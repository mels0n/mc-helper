# 0009. Actions return at once and the page polls for the result

- Status: accepted. Supersedes the waiting part of [ADR-0003](0003-file-based-control-channel.md) and [ADR-0007](0007-queued-actions-and-unresponsive-server.md).
- Date: 2026-11-27

## Context
ADR-0003 had the request that carried a button press wait up to 30 seconds for the supervisor's answer. The page froze for that long, the browser looked stuck, and the longest allowed wait had to stay below the reverse proxy's read timeout.

## Decision
- `POST /actions/<action>` validates and writes the request, then redirects at once to `/?r=<id>`. It never waits for the supervisor.
- While no result exists for that id, the home page shows a pending banner with an animated spinner, "Working on it...", and the text that the request is lined up and will happen when the server picks it up, so the button should not be pressed again.
- A small script polls `GET /actions/result/<id>` once a second for about a minute. The endpoint needs the login, accepts only a canonical UUID, is never cached, and answers `{"state": "pending" | "done" | "failed", "message": ...}`. When the answer arrives, the banner changes and the page reloads once so the lists and the status are fresh. After a minute the script stops and the banner says "Still waiting".
- Without the script the banner still shows, with a "Check again" link.
- While a request is pending, every action button is rendered disabled by the server, so it holds without the script. The script keeps them disabled until the result arrives, and gives them back if it stops polling. The button that was pressed is also disabled while the browser moves on. This is what stops a second press from queuing a second copy.
- The settings for the wait length and poll interval are removed. The environment variables are simply ignored, so an existing deployment that still sets them keeps booting.
- Error responses to a request that accepts JSON (`Accept: application/json` with a quality above zero) are JSON, mapped in the same single place as the page errors: `401 {"state": "login", ...}` when the session is gone, and `{"state": "error", ...}` with the usual status for a bad id or any other error. The script reloads the page on a 401, which lands on the login page.

## Alternatives rejected
- **Keep the blocking wait with a spinner.** The page would still hold a worker for up to 30 seconds per press and stay coupled to the proxy timeout.
- **Server-sent events or websockets.** A once-a-second poll for a minute is enough for one child pressing buttons, and needs no long-lived connection.

## Consequences
A press always returns at once, even when the server is slow or its status is delayed. The proxy timeout no longer constrains the app. A result that arrives after the page stopped polling shows up under "What happened lately" and on the next visit to the page with that id.
