"""Running model-generated code.

On Cloud Run (deployed with `--sandbox-launcher`) a CLI is mounted at
`/usr/local/gcp/bin/sandbox`, and commands run inside a fast, isolated, **network-denied**
box. Two of its defaults shape everything else in this project:

* **The root filesystem is read-only.** Every invocation therefore passes `--write`. The
  model's natural pattern — heredoc a script into `/tmp`, then run it — fails on the
  redirect without it, and the failure looks like a broken tool rather than a missing flag.
* **All outbound traffic is blocked.** `pip install pandas` cannot work, and neither can
  calling the Sheets API from inside. That is the point of the sandbox, not a limitation
  to route around, so `--allow-egress` appears nowhere in this file. It does mean the
  system instruction has to tell the model to stay in the standard library and to carry
  its data in with the command.

**Off Cloud Run there is no sandbox at all.** The codelab falls back to running the
command directly on the host, which quietly turns "execute untrusted code safely" into
"execute untrusted code". Here that path is refused unless `COFFEE_ALLOW_LOCAL_EXEC=1`
says otherwise, so the unsafe mode has to be chosen rather than inherited.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

from .config import get_settings

logger = logging.getLogger(__name__)

#: Where Cloud Run mounts the sandbox CLI when the service is deployed with
#: `--sandbox-launcher`. Its absence is how we detect that we are not on Cloud Run.
SANDBOX_CLI = "/usr/local/gcp/bin/sandbox"


def sandbox_available() -> bool:
    """True when the Cloud Run sandbox CLI is present."""
    return Path(SANDBOX_CLI).exists()


def build_args(command: str) -> list[str]:
    """The argv for running `command` inside a sandbox.

    `--write` gives the sandbox a temporary overlay so scripts can be written to `/tmp`.
    No `--allow-egress`: the box stays network-denied.

    The command is passed as a single argv element and interpreted by `/bin/sh` inside
    the sandbox, so quotes, newlines and semicolons survive the trip intact instead of
    being re-split on the way in.
    """
    return [SANDBOX_CLI, "do", "--write", "--", "/bin/sh", "-c", command]


def local_exec_refusal() -> dict[str, Any] | None:
    """Return a refusal if host execution is not permitted, or None if it is."""
    if get_settings().allow_local_exec:
        return None
    return {
        "status": "sandbox_unavailable",
        "message": (
            "Nothing was run. The Cloud Run sandbox is not available here, and running "
            "model-generated commands directly on the host is disabled. Set "
            "COFFEE_ALLOW_LOCAL_EXEC=1 to allow it for local development, understanding "
            "that this executes arbitrary commands with your own privileges."
        ),
    }


def execute(command: str) -> dict[str, Any]:
    """Run a shell command, in the sandbox where one exists.

    Always returns a dict — never raises — because the caller is a tool and the reader is
    a model. `stderr` is returned verbatim on failure: a model that tried
    `pip install pandas` can only correct itself if it is told what actually went wrong.
    """
    settings = get_settings()

    if sandbox_available():
        args: Any = build_args(command)
        use_shell = False
        mode = "sandbox"
    else:
        refusal = local_exec_refusal()
        if refusal is not None:
            return {**refusal, "mode": "local", "stdout": "", "stderr": "", "exit_code": None}
        logger.warning(
            "COFFEE_ALLOW_LOCAL_EXEC is on: running an agent-supplied command directly "
            "on this host with no isolation."
        )
        # `shell=True` so the platform's own shell handles it; a developer machine is not
        # guaranteed to have /bin/sh.
        args = command
        use_shell = True
        mode = "local"

    try:
        completed = subprocess.run(
            args,
            shell=use_shell,
            capture_output=True,
            text=True,
            timeout=settings.sandbox_timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        return {
            "status": "timeout",
            "mode": mode,
            "stdout": "",
            "stderr": "",
            "exit_code": None,
            "message": (
                f"The command did not finish within {settings.sandbox_timeout_seconds}s "
                "and was stopped. Try a smaller step."
            ),
        }
    except OSError as exc:
        return {
            "status": "error",
            "mode": mode,
            "stdout": "",
            "stderr": str(exc),
            "exit_code": None,
            "message": "The command could not be started.",
        }

    return {
        "status": "ok" if completed.returncode == 0 else "error",
        "mode": mode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "exit_code": completed.returncode,
    }
