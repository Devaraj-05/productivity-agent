"""How model-generated code actually gets run.

Two properties matter more than anything else in this file:

* the sandbox is invoked with `--write` and without `--allow-egress`, and
* on a machine with no sandbox, nothing runs unless a human opted in by name.
"""

from __future__ import annotations

import sys

import pytest

from coffee_mgr import sandbox

ANALYSIS = "cat > /tmp/a.py <<'EOF'\nimport csv\nprint('ok')\nEOF\npython3 /tmp/a.py"


# --- how the sandbox is invoked ---------------------------------------------------


def test_the_sandbox_binary_is_the_documented_path():
    assert sandbox.SANDBOX_CLI == "/usr/local/gcp/bin/sandbox"


def test_the_write_overlay_is_always_requested():
    """The sandbox root is read-only. Without --write the model's natural pattern --
    heredoc a script into /tmp, then run it -- fails on the redirect."""
    assert "--write" in sandbox.build_args("echo hi")


def test_network_egress_is_never_requested():
    """A network-denied box is the point of the exercise. Nothing in this project has a
    reason to open it, so the flag must not appear even by accident."""
    assert "--allow-egress" not in sandbox.build_args("echo hi")


def test_the_command_runs_through_a_shell():
    args = sandbox.build_args("echo hi")

    assert args[0] == sandbox.SANDBOX_CLI
    assert args[1] == "do"
    assert args[-3:] == ["/bin/sh", "-c", "echo hi"]


def test_the_command_stays_a_single_argument():
    """Passed as one argv element, a command with quotes, newlines and semicolons
    reaches the shell intact instead of being re-split on the way in."""
    args = sandbox.build_args(ANALYSIS)

    assert args[-1] == ANALYSIS
    assert args.count(ANALYSIS) == 1


# --- the local-execution guard ----------------------------------------------------


def test_local_execution_is_refused_by_default(monkeypatch):
    monkeypatch.delenv("COFFEE_ALLOW_LOCAL_EXEC", raising=False)
    sandbox.get_settings.cache_clear()

    refusal = sandbox.local_exec_refusal()

    assert refusal is not None
    assert refusal["status"] == "sandbox_unavailable"


def test_the_refusal_names_the_opt_in(monkeypatch):
    monkeypatch.delenv("COFFEE_ALLOW_LOCAL_EXEC", raising=False)
    sandbox.get_settings.cache_clear()

    assert "COFFEE_ALLOW_LOCAL_EXEC" in sandbox.local_exec_refusal()["message"]


def test_opting_in_lifts_the_refusal(monkeypatch):
    monkeypatch.setenv("COFFEE_ALLOW_LOCAL_EXEC", "1")
    sandbox.get_settings.cache_clear()

    assert sandbox.local_exec_refusal() is None


def test_nothing_runs_on_the_host_without_the_opt_in(monkeypatch, tmp_path):
    """The assertion that matters: not merely that a refusal is returned, but that the
    command genuinely did not execute."""
    monkeypatch.delenv("COFFEE_ALLOW_LOCAL_EXEC", raising=False)
    monkeypatch.setattr(sandbox, "sandbox_available", lambda: False)
    sandbox.get_settings.cache_clear()

    marker = tmp_path / "should-not-exist.txt"
    result = sandbox.execute(f"echo pwned > {marker}")

    assert result["status"] == "sandbox_unavailable"
    assert not marker.exists()


def _script(tmp_path, body: str) -> str:
    """A runnable command for whichever shell the host actually has.

    The local path shells out through the platform shell, so `python3` and `/bin/sh` are
    not safe to assume on a developer machine. Running the interpreter that is executing
    the tests, against a file, sidesteps both the name and the nested-quoting problem.
    """
    script = tmp_path / "probe.py"
    script.write_text(body, encoding="utf-8")
    return f'"{sys.executable}" "{script}"'


def test_a_failing_command_returns_stderr_so_the_model_can_retry(monkeypatch, tmp_path):
    """`pip install pandas` will fail in a network-denied sandbox. The model can only
    recover if it is told why, so stderr has to come back rather than a generic error."""
    monkeypatch.setenv("COFFEE_ALLOW_LOCAL_EXEC", "1")
    monkeypatch.setattr(sandbox, "sandbox_available", lambda: False)
    sandbox.get_settings.cache_clear()

    command = _script(tmp_path, "import sys\nsys.stderr.write('boom')\nsys.exit(3)\n")
    result = sandbox.execute(command)

    assert result["exit_code"] == 3
    assert "boom" in result["stderr"]
    assert result["status"] == "error"


def test_a_successful_command_returns_its_stdout(monkeypatch, tmp_path):
    monkeypatch.setenv("COFFEE_ALLOW_LOCAL_EXEC", "1")
    monkeypatch.setattr(sandbox, "sandbox_available", lambda: False)
    sandbox.get_settings.cache_clear()

    result = sandbox.execute(_script(tmp_path, "print(6 * 7)\n"))

    assert result["status"] == "ok"
    assert "42" in result["stdout"]


def test_the_result_says_which_mode_ran_it(monkeypatch, tmp_path):
    """The README claims the deployed service uses the real sandbox. This is how you
    check that from the logs rather than assuming it."""
    monkeypatch.setenv("COFFEE_ALLOW_LOCAL_EXEC", "1")
    monkeypatch.setattr(sandbox, "sandbox_available", lambda: False)
    sandbox.get_settings.cache_clear()

    assert sandbox.execute(_script(tmp_path, "pass\n"))["mode"] == "local"


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    sandbox.get_settings.cache_clear()
    yield
    sandbox.get_settings.cache_clear()
