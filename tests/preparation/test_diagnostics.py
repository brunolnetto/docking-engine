import pytest

from moldock.preparation._diagnostics import (
    NO_DIAGNOSTICS,
    subprocess_diagnostics,
)


def test_both_streams_are_reported_with_stderr_first():
    rendered = subprocess_diagnostics("the remedy", "a warning")

    assert rendered == "stderr: a warning\nstdout: the remedy"


def test_stdout_survives_when_stderr_holds_only_warnings():
    """The real PoseBusters failure mode: cause on stdout, warnings on stderr."""
    rendered = subprocess_diagnostics(
        "2. (to skip the residues) Use --delete_residues to ignore them.",
        "RuntimeWarning: Trying to resolve unknown residues...",
    )

    assert "--delete_residues" in rendered


@pytest.mark.parametrize(
    ("stdout", "stderr", "expected"),
    [
        ("only stdout", "", "stdout: only stdout"),
        ("", "only stderr", "stderr: only stderr"),
        (None, "only stderr", "stderr: only stderr"),
        ("only stdout", None, "stdout: only stdout"),
    ],
)
def test_a_single_populated_stream_is_reported_alone(stdout, stderr, expected):
    assert subprocess_diagnostics(stdout, stderr) == expected


@pytest.mark.parametrize(
    ("stdout", "stderr"),
    [("", ""), (None, None), ("   ", "\n\t "), (None, "  ")],
)
def test_blank_streams_fall_back_to_a_placeholder(stdout, stderr):
    assert subprocess_diagnostics(stdout, stderr) == NO_DIAGNOSTICS


def test_surrounding_whitespace_is_stripped_from_each_stream():
    assert subprocess_diagnostics("  out\n", "\n err  ") == "stderr: err\nstdout: out"
