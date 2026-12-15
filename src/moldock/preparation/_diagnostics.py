"""Subprocess diagnostics shared by the Meeko CLI adapters.

Meeko routinely writes ``RuntimeWarning``s to stderr while printing the
actionable failure cause to stdout. Preferring one stream over the other
therefore discards the root cause: a receptor whose unknown residues cannot be
templated exits non-zero with only warnings on stderr, and the remedy
("use --delete_residues to ignore them") on stdout.

Both streams are reported, labelled, so a recorded preparation failure always
carries whichever stream holds the cause.
"""

from __future__ import annotations


NO_DIAGNOSTICS = "no diagnostics"


def subprocess_diagnostics(stdout: str | None, stderr: str | None) -> str:
    """Render both captured streams into one labelled diagnostics string.

    Streams that are empty or whitespace-only are omitted. stderr is reported
    first because it usually carries the traceback. When neither stream holds
    anything, ``NO_DIAGNOSTICS`` is returned so the caller still produces a
    message rather than a bare exit code.
    """

    sections = [
        f"{label}: {text.strip()}"
        for label, stream in (("stderr", stderr), ("stdout", stdout))
        if (text := stream or "").strip()
    ]
    return "\n".join(sections) or NO_DIAGNOSTICS
