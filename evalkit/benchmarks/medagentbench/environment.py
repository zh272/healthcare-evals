"""FHIR environment for MedAgentBench.

**Important protocol note (verified against the upstream repo, 2026-08-09).**
MedAgentBench's official harness does *not* execute POST requests against the FHIR
server. Looking at `src/server/tasks/medagentbench/__init__.py`, a POST from the agent is
answered with the canned string "POST request accepted and executed successfully" and the
payload is never sent. Only GETs hit the server.

Consequences, which differ from what the implementation plan assumed:

  * The server is **read-only** during a rollout, so there is no per-task reset, no
    database snapshot/restore, and no state diff to compute. `reset()` is a no-op and
    `get_state()` returns the recorded POST payloads instead of server state.
  * Write tasks are graded from the **POST payloads in the transcript**, not from
    resulting server state. That is what the official grader inspects.

`execute_posts=True` is available for experiments, but it diverges from the official
protocol and mutates the server (which then needs a container restart between runs).
"""

from __future__ import annotations

import json

from ...core.environment import Environment
from ...core.types import Example

DEFAULT_API_BASE = "http://localhost:8080/fhir/"


class FhirEnvironment(Environment):
    def __init__(
        self,
        api_base: str = DEFAULT_API_BASE,
        timeout: float = 30.0,
        execute_posts: bool = False,
        verify_on_start: bool = True,
    ):
        self.api_base = api_base if api_base.endswith("/") else api_base + "/"
        self.timeout = timeout
        self.execute_posts = execute_posts
        self.posts: list[dict] = []
        self.gets: list[dict] = []
        if verify_on_start and not self.verify():
            raise RuntimeError(
                f"FHIR server not reachable at {self.api_base}. Start it with:\n"
                "  docker pull jyxsu6/medagentbench:latest\n"
                "  docker tag jyxsu6/medagentbench:latest medagentbench\n"
                "  docker run -p 8080:8080 medagentbench\n"
                "then check http://localhost:8080/ in a browser."
            )

    # -- lifecycle --------------------------------------------------------

    def verify(self) -> bool:
        try:
            import requests

            r = requests.get(f"{self.api_base}metadata", timeout=self.timeout)
            return r.status_code == 200
        except Exception:
            return False

    def reset(self, example: Example) -> None:
        """No server state to restore (see module docstring); just clear the recorders."""
        self.posts = []
        self.gets = []

    def get_state(self) -> dict:
        return {"posts": list(self.posts), "gets": list(self.gets)}

    # -- actions ----------------------------------------------------------

    def get(self, url: str) -> dict:
        """Mirrors upstream `send_get_request`, including the `_format=json` suffix."""
        import requests

        full = url if "_format=json" in url else (url + ("&" if "?" in url else "?") + "_format=json")
        try:
            r = requests.get(full, timeout=self.timeout)
            r.raise_for_status()
            data = r.json() if "json" in (r.headers.get("Content-Type") or "") else r.text
            out = {"status_code": r.status_code, "data": data}
        except Exception as e:  # upstream returns {"error": ...} rather than raising
            out = {"error": str(e)}
        self.gets.append({"url": full, "ok": "error" not in out})
        return out

    def post(self, url: str, payload: dict) -> dict:
        """Record the payload. Only actually sends it when `execute_posts` is on."""
        record = {"url": url, "payload": payload}
        if not self.execute_posts:
            self.posts.append(record)
            return {"accepted": True, "executed": False}

        import requests

        try:
            r = requests.post(
                url, json=payload, headers={"Content-Type": "application/fhir+json"}, timeout=self.timeout
            )
            r.raise_for_status()
            record["response_status"] = r.status_code
            self.posts.append(record)
            return {"accepted": True, "executed": True, "status_code": r.status_code}
        except Exception as e:
            record["error"] = str(e)
            self.posts.append(record)
            return {"error": str(e)}

    def step(self, tool_name: str, tool_input: dict) -> dict:
        """Tool-use mode entry point (see tools.py). Text mode calls get()/post() directly."""
        from .tools import build_request

        method, url, payload = build_request(self.api_base, tool_name, tool_input)
        if method == "GET":
            return self.get(url)
        return self.post(url, payload or {})

    def close(self) -> None:
        return None


class OfflineFhirEnvironment(FhirEnvironment):
    """Replays canned GET responses instead of calling a server. Used by the tests and by
    `--dry-run`, so the whole agent loop can be exercised without Docker."""

    def __init__(self, responses: dict[str, dict] | None = None, api_base: str = DEFAULT_API_BASE):
        super().__init__(api_base=api_base, verify_on_start=False)
        self.responses = responses or {}

    def verify(self) -> bool:
        return True

    def get(self, url: str) -> dict:
        self.gets.append({"url": url, "ok": True})
        for key, resp in self.responses.items():
            if key in url:
                return {"status_code": 200, "data": resp}
        return {"status_code": 200, "data": {"resourceType": "Bundle", "total": 0, "entry": []}}

    def post(self, url: str, payload: dict) -> dict:
        self.posts.append({"url": url, "payload": payload})
        return {"accepted": True, "executed": False}


def load_offline_responses(path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)
