from __future__ import annotations

from importlib.metadata import PackageNotFoundError
import json
from pathlib import Path
import platform

import pytest

from benchmarks.chemistry_stack import (
    required_stack,
    resolved_stack,
    stack_mismatches,
)


MANIFEST = Path("benchmarks/posebusters/manifest.json")


def _manifest(**overrides):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest["protocol"].update(overrides)
    return manifest


def test_resolved_stack_reports_every_version_the_protocol_depends_on():
    stack = resolved_stack()

    assert set(stack) == {
        "rdkit_version",
        "meeko_version",
        "posebusters_version",
        "python_version",
    }
    assert stack["python_version"].count(".") == 2


def test_resolved_stack_reads_distribution_metadata(monkeypatch):
    """Distribution metadata, not module attributes.

    RDKit reports ``2026.09.3`` as ``rdkit.__version__`` but ``2026.9.3`` as a
    distribution, and only the latter can be compared against a pin.
    """
    monkeypatch.setattr(
        "benchmarks.chemistry_stack.version",
        lambda name: {"rdkit": "2026.9.3"}.get(name, "1.0"),
    )

    assert resolved_stack()["rdkit_version"] == "2026.9.3"


def test_an_absent_distribution_is_reported_rather_than_raising(monkeypatch):
    """The suite runs under .[dev], which installs none of the chemistry stack."""
    def missing(name):
        raise PackageNotFoundError(name)

    monkeypatch.setattr("benchmarks.chemistry_stack.version", missing)

    assert resolved_stack() == {
        "rdkit_version": "unknown",
        "meeko_version": "unknown",
        "posebusters_version": "unknown",
        "python_version": platform.python_version(),
    }


def test_required_stack_reads_the_repository_manifest():
    required = required_stack(_manifest())

    assert required == {
        "rdkit_version": "2026.9.3",
        "meeko_version": "0.8.0",
        "posebusters_version": "0.6.5",
        "python_minor": "3.11",
    }


def test_required_stack_does_not_duplicate_meeko_and_posebusters():
    """Those two are read from where the manifest already declares them."""
    stack = _manifest()["protocol"]["chemistry_stack"]

    assert "meeko_version" not in stack
    assert "posebusters_version" not in stack


@pytest.mark.parametrize(
    "overrides",
    [
        {"chemistry_stack": {}},
        {"chemistry_stack": {"rdkit_version": "2026.9.3"}},
        {"chemistry_stack": {"python_minor": "3.11"}},
    ],
)
def test_required_stack_rejects_an_incomplete_declaration(overrides):
    with pytest.raises(ValueError, match="does not declare required versions"):
        required_stack(_manifest(**overrides))


def test_required_stack_rejects_a_missing_chemistry_stack():
    manifest = _manifest()
    del manifest["protocol"]["chemistry_stack"]

    with pytest.raises(ValueError, match="chemistry_stack is missing"):
        required_stack(manifest)


def test_required_stack_rejects_a_missing_protocol():
    with pytest.raises(ValueError, match="protocol section is missing"):
        required_stack({})


def test_required_stack_rejects_missing_version_sources():
    manifest = _manifest()
    del manifest["protocol"]["receptor"]

    with pytest.raises(ValueError, match="receptor/evaluation sections are missing"):
        required_stack(manifest)


REQUIRED = {
    "rdkit_version": "2026.9.3",
    "meeko_version": "0.8.0",
    "posebusters_version": "0.6.5",
    "python_minor": "3.11",
}


def test_matching_stack_reports_no_mismatches():
    resolved = {
        "rdkit_version": "2026.9.3",
        "meeko_version": "0.8.0",
        "posebusters_version": "0.6.5",
        "python_version": "3.11.16",
    }

    assert stack_mismatches(REQUIRED, resolved) == ()


def test_python_patch_releases_are_tolerated():
    """A patch bump does not change chemistry; requiring one is unsatisfiable."""
    for patch in ("3.11.0", "3.11.16", "3.11.99"):
        resolved = {**REQUIRED, "python_version": patch}
        resolved.pop("python_minor")
        assert stack_mismatches(REQUIRED, resolved) == ()


def test_an_rdkit_upgrade_is_reported():
    resolved = {**REQUIRED, "rdkit_version": "2026.3.1", "python_version": "3.11.16"}

    mismatches = stack_mismatches(REQUIRED, resolved)

    assert len(mismatches) == 1
    assert "rdkit_version: manifest requires 2026.9.3, run resolved 2026.3.1" in mismatches[0]


def test_a_python_minor_change_is_reported():
    resolved = {**REQUIRED, "python_version": "3.12.3"}

    mismatches = stack_mismatches(REQUIRED, resolved)

    assert mismatches == ("python: manifest requires 3.11.x, run resolved 3.12.3",)


def test_every_departure_is_reported_together():
    resolved = {
        "rdkit_version": "2026.3.1",
        "meeko_version": "0.7.0",
        "posebusters_version": "0.5.0",
        "python_version": "3.12.3",
    }

    assert len(stack_mismatches(REQUIRED, resolved)) == 4


def test_absent_resolved_versions_are_reported_rather_than_ignored():
    mismatches = stack_mismatches(REQUIRED, {})

    assert len(mismatches) == 4
