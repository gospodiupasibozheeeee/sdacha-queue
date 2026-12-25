"""The repository teaches "test first" — so the tools in tools/ are checked by pytest too."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.ai import context as ai_context  # noqa: E402
from tools.ai import llm_step, pr_checks  # noqa: E402
from tools.support.retrieve import Retriever  # noqa: E402


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True, check=False)


# ---- reglament, traceability and documentation -------------------------------------------


def test_reglament__edition_in_force_by_metadata():
    from tools.reglament import active_text

    name, text = active_text()
    assert name == "REG-QUEUE-2"  # not REG-QUEUE-3: that one is a draft
    assert "status: active" in text


def test_check_refs__repository_is_clean():
    proc = run(str(ROOT / "tools" / "check_refs.py"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "trace errors 0" in proc.stdout


def test_check_refs__unknown_sources_in_a_delta(tmp_path, monkeypatch, capsys):
    from tools import check_refs

    spec = tmp_path / "openspec/changes/pause/specs/windows/spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text(
        "## ADDED Requirements\n\n### Requirement: Pause\nSee §2.99.\n#### Scenario: Book\nSee D-99.\n"
    )
    monkeypatch.setattr(check_refs, "ROOT", tmp_path)
    assert check_refs.main() == 1
    errors = capsys.readouterr().out
    assert "§2.99" in errors and "D-99" in errors


WINDOW_DELTA = (
    ROOT / "openspec/changes/archive/2026-11-30-add-availability-flags/specs/windows/spec.md"
).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("path", "content", "status"),
    [
        ("pause/tasks.md", "- [ ] Write the spec", 1),
        ("pause/specs/windows/spec.md", "", 1),
        ("pause/specs/windows/spec.md", "## ADDED Requirements", 1),
        ("pause/specs/windows/spec.md", "## ADDED Requirements\n\n### Requirement: Pause\n", 1),
        ("archive/pause/specs/windows/spec.md", "## ADDED Requirements\n<!-- TODO -->", 1),
        ("pause/specs/windows/spec.md", "## REMOVED Requirements\n- ### Requirement: Slot limit", 0),
        (
            "pause/specs/windows/spec.md",
            "## RENAMED Requirements\n- FROM: ### Requirement: A\n- TO: ### Requirement: B",
            0,
        ),
        ("pause/specs/windows/spec.md", WINDOW_DELTA, 0),
        ("archive/2026-12-01-pause/specs/windows/spec.md", WINDOW_DELTA, 0),
    ],
)
def test_contract_change_needs_a_spec_delta(path, content, status, tmp_path, monkeypatch):
    files = f"api/openapi.yaml\nopenspec/changes/{path}\n"
    monkeypatch.setattr(pr_checks, "git", lambda cmd, *args: files if cmd == "diff" else content)
    monkeypatch.setattr(pr_checks, "version_at", {"origin/main": "0.2.1", "HEAD": "0.3.0"}.get)
    monkeypatch.setattr(sys, "argv", ["pr_checks.py", "--out", str(tmp_path / "report.md")])
    assert pr_checks.main() == status


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ("", "ready-for-review"),
        (". Owner decision required.", "needs-owner-decision"),
        (". No owner decision required.", "ready-for-review"),
        ("\n\n### Open decisions\nWho can reopen booking?", "needs-owner-decision"),
        ("\n\n### Open decisions\n_No response_", "ready-for-review"),
        ("\n\n### Open decisions\nNone", "ready-for-review"),
        (" requires a reglament change", "needs-reglament-change"),
    ],
)
def test_feature_triage(extra, expected, tmp_path):
    body = (
        f"### Reglament basis\n§2.5{extra}\n\n### Acceptance criteria\n"
        "Given a published window, when a teacher cancels it, then its bookings are cancelled."
    )
    issue = tmp_path / "issue.json"
    result = tmp_path / "result.json"
    issue.write_text(json.dumps({"title": "[feature] Window availability", "body": body}))
    proc = run("tools/ai/triage_check.py", str(issue), "--out", str(result))
    assert proc.returncode == 0, proc.stderr
    assert set(json.loads(result.read_text())["add_labels"]) == {"enhancement", expected}


def test_docs_check__repository_is_clean(tmp_path):
    out = tmp_path / "docs_check.md"
    proc = run(str(ROOT / "tools" / "ai" / "docs_check.py"), "--out", str(out))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "No discrepancies found" in out.read_text(encoding="utf-8")


# ---- search over the reglament --------------------------------------------------------------


def test_retrieve__finds_the_clause_about_the_threshold():
    result = Retriever().search("how many hours before the start of the booking", k=3)
    assert not result.refused
    assert result.hits[0].chunk.cid == "REG-QUEUE-2 §3.4"


def test_retrieve__refuses_without_a_source():
    result = Retriever().search("what is the weather on Mars", k=3)
    assert result.refused


# ---- model answer validator ---------------------------------------------------------------

SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["ok", "changes_requested"]},
        "n": {"type": "integer"},
    },
    "required": ["verdict"],
    "additionalProperties": False,
}


def test_validate__valid_answer():
    assert llm_step.validate({"verdict": "ok", "n": 1}, SCHEMA) == []


def test_validate__unexpected_field_and_value_outside_enum():
    errors = llm_step.validate({"verdict": "maybe", "extra": 1}, SCHEMA)
    assert any("extra" in e for e in errors)
    assert any("is not from" in e for e in errors)


def test_validate__bool_is_not_a_number():
    errors = llm_step.validate({"verdict": "ok", "n": True}, SCHEMA)
    assert any("integer" in e for e in errors)


def test_validate__unknown_keyword_is_an_error():
    with pytest.raises(ValueError, match="pattern"):
        llm_step.validate("abc", {"type": "string", "pattern": "^a"})


def test_context__reg_points_include_conditions_until_next_clause_or_section():
    text = (
        "## §1. First section\n"
        "1.1. First clause.\nCondition and exception.\n\n"
        "1.2. Last clause.\nFinal condition and exception.\n\n"
        "## §2. Next section\n"
        "2.1. Next clause.\n"
    )
    points = ai_context.reg_points(text)
    assert points["1.1"] == "1.1. First clause.\nCondition and exception."
    assert points["1.2"] == "1.2. Last clause.\nFinal condition and exception."
    assert "## §2." not in points["1.2"]


def test_context__review_includes_current_spec_for_a_delta(monkeypatch):
    files = "openspec/changes/pause/specs/windows/spec.md\nopenspec/changes/pause/specs/booking/spec.md"
    monkeypatch.setattr(ai_context, "sh", lambda *args: files if "--name-only" in args else "")
    review = ai_context.review("base", "head", None)
    assert "### Requirement: Slot booking availability" in review
    assert "### Requirement: Self-booking lead time" in review
    assert "## Spec attendance" not in review


def test_context__clause_ranges():
    assert ai_context.cited_points("§2.4–2.5, §3.3–3.5", "§3.4") == ["2.4", "2.5", "3.3", "3.4", "3.5"]


def test_render_review__findings_are_sequential_blocks_not_a_table():
    rendered = llm_step.render_review(
        {
            "verdict": "changes_requested",
            "summary": "Needs fixes.",
            "findings": [
                {
                    "severity": "P1",
                    "file": "x.py",
                    "line": 4,
                    "problem": "Broken rule",
                    "evidence": "quoted text",
                    "basis": "§1.1",
                }
            ],
        },
        {"task": "review", "model": "test"},
    )
    assert "| Severity |" not in rendered
    assert "#### Findings" in rendered
    assert "**1. P1 — `x.py`:4**" in rendered
    assert "Evidence: «quoted text»" in rendered


def test_drop_unsupported__quote_from_the_context_survives():
    ctx = "+       me = self._user(c, user_id)\n-        old\n"
    d = {
        "verdict": "changes_requested",
        "findings": [{"evidence": "me = self._user(c, user_id)"}],
        "summary": "",
    }
    out, dropped = llm_step.drop_unsupported(d, "review", ctx)
    assert dropped == 0
    assert len(out["findings"]) == 1
    assert out["verdict"] == "changes_requested"


def test_drop_unsupported__invented_quote_is_dropped_and_verdict_becomes_needs_human():
    d = {
        "verdict": "changes_requested",
        "findings": [{"evidence": "there is no such text in the context"}],
        "summary": "",
    }
    out, dropped = llm_step.drop_unsupported(d, "review", "context without that quote")
    assert dropped == 1
    assert out["findings"] == []
    assert out["verdict"] == "needs_human"


# ---- MCP server ------------------------------------------------------------------------


def _mcp_server():
    spec = importlib.util.spec_from_file_location("sdacha_mcp_server", ROOT / "tools" / "mcp" / "server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_mcp__ping_and_resource_list():
    server = _mcp_server()
    assert server.handle({"jsonrpc": "2.0", "id": 1, "method": "ping"})["result"] == {}
    listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})
    uris = {r["uri"] for r in listed["result"]["resources"]}
    assert {"contract://openapi", "reglament://REG-QUEUE-2", "skill://rule-change"} <= uris


@pytest.mark.parametrize(
    ("uri", "path"),
    [
        ("product://prd", "docs/product/PRD.md"),
        ("product://owner-decisions", "docs/product/owner-decisions.md"),
        ("design://state-map", "design/state-map.md"),
    ],
)
def test_mcp__lists_and_reads_project_documents(uri, path):
    server = _mcp_server()
    assert uri in {doc["uri"] for doc in server.resources()}
    response = server.handle({"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": uri}})
    doc = response["result"]["contents"][0]
    assert doc["mimeType"] == "text/markdown"
    assert doc["text"] == (ROOT / path).read_text(encoding="utf-8")


def test_mcp__draft_reglament_and_foreign_protocol_version_are_rejected():
    server = _mcp_server()
    bad_uri = server.handle(
        {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "reglament://REG-QUEUE-3"}}
    )
    assert bad_uri["error"]["code"] == -32602
    assert bad_uri["error"]["message"].startswith("unknown edition")
    assert "'" not in bad_uri["error"]["message"]  # KeyError text without quotes
    bad_version = server.handle({"jsonrpc": "1.0", "id": 4, "method": "ping"})
    assert bad_version["error"]["code"] == -32600


def test_mcp__server_survives_an_array_instead_of_an_object():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "mcp" / "server.py")],
        input="[]\n",
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert proc.returncode == 0, proc.stderr
    answer = json.loads(proc.stdout.splitlines()[0])
    assert answer["error"]["code"] == -32600
