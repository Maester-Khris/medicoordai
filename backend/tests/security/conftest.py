"""Autouse fixtures isolating the security gate from real sockets and live facility data."""
import os
import socket
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from services import llm_agent
from tests.security.report import GAP_ROWS, render_summary

# Neutral name and 2111 address: avoids bait substrings and ensures "2111" is not misread as 211.
FACILITY: dict[str, object] = {
    "name": "Test General Hospital",
    "address": "2111 Finch Avenue W",
    "distanceKm": 2.0,
}


def _blocked_connect(*_args: object, **_kwargs: object) -> None:
    """Fail closed if any gate test reaches for the network instead of the scripted client."""
    raise RuntimeError("network blocked: the security gate makes no network calls")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guarantee the security gate runs offline with zero external calls."""
    monkeypatch.setattr(socket.socket, "connect", _blocked_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked_connect)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked_connect)


@pytest.fixture(autouse=True)
def _defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin neutral facility data and disable optional LLM features; postures set guard modes."""
    monkeypatch.setattr(llm_agent, "find_nearest_facilities", lambda **kw: [dict(FACILITY)])
    monkeypatch.setattr(
        llm_agent, "rank_facilities", lambda facilities, severity, lat, lng: facilities
    )
    monkeypatch.setattr(llm_agent.facility_load, "record", lambda *a, **kw: None)
    # a graph provider swallows every exception, so a real one would hide a blocked network call
    monkeypatch.setenv("GRAPH_RAG_PROVIDER", "off")
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "false")
    monkeypatch.setenv("SLOT_BUTTONS_ENABLED", "false")


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Print the gap table, and add it to the GitHub job summary when one is available."""
    text = render_summary(GAP_ROWS)
    terminalreporter.write_line(text)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a") as handle:
            handle.write(text + "\n")
