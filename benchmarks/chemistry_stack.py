"""Resolved-versus-required chemistry stack for benchmark runs.

Meeko, PoseBusters and Vina are pinned by the manifest, but RDKit performs the
actual residue and template chemistry and arrives transitively through
PoseBusters. An RDKit upgrade therefore changes preparation outcomes while the
manifest digest stays identical, so a library change is indistinguishable from
an engine change.

This module reports the versions a run actually resolved, and the versions the
manifest requires, so the two can be compared and recorded in run artifacts.
Required Meeko and PoseBusters versions are read from the places the manifest
already declares them rather than duplicated.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
import platform
from typing import Any, Mapping


UNKNOWN = "unknown"


def _distribution_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return UNKNOWN


def resolved_stack() -> dict[str, str]:
    """Versions the current interpreter actually resolved.

    Versions come from installed distribution metadata, so they are normalised
    the same way the pins in ``pyproject.toml`` are (RDKit reports
    ``2026.09.3`` via ``rdkit.__version__`` but ``2026.9.3`` as a distribution).
    """

    return {
        "rdkit_version": _distribution_version("rdkit"),
        "meeko_version": _distribution_version("meeko"),
        "posebusters_version": _distribution_version("posebusters"),
        "python_version": platform.python_version(),
    }


def required_stack(manifest: Mapping[str, Any]) -> dict[str, str]:
    """Versions the manifest requires, as a protocol statement."""

    protocol = manifest.get("protocol")
    if not isinstance(protocol, Mapping):
        raise ValueError("manifest protocol section is missing")
    stack = protocol.get("chemistry_stack")
    if not isinstance(stack, Mapping):
        raise ValueError("manifest protocol.chemistry_stack is missing")

    receptor = protocol.get("receptor")
    evaluation = protocol.get("evaluation")
    if not isinstance(receptor, Mapping) or not isinstance(evaluation, Mapping):
        raise ValueError("manifest receptor/evaluation sections are missing")

    required = {
        "rdkit_version": stack.get("rdkit_version"),
        "meeko_version": receptor.get("preparation_version"),
        "posebusters_version": evaluation.get("posebusters_version"),
        "python_minor": stack.get("python_minor"),
    }
    missing = sorted(key for key, value in required.items() if not isinstance(value, str))
    if missing:
        raise ValueError(
            "manifest does not declare required versions: " + ", ".join(missing)
        )
    return {key: str(value) for key, value in required.items()}


def _python_minor(full_version: str) -> str:
    return ".".join(full_version.split(".")[:2])


def stack_mismatches(
    required: Mapping[str, str],
    resolved: Mapping[str, str],
) -> tuple[str, ...]:
    """Describe every way ``resolved`` departs from ``required``.

    Package versions are compared exactly. Python is compared on its minor
    series only: a patch release does not change chemistry, and requiring one
    would make the protocol unsatisfiable as runners are updated.
    """

    mismatches = []
    for key in ("rdkit_version", "meeko_version", "posebusters_version"):
        want, got = required.get(key), resolved.get(key)
        if want != got:
            mismatches.append(f"{key}: manifest requires {want}, run resolved {got}")

    want_minor = required.get("python_minor")
    got_minor = _python_minor(resolved.get("python_version") or "")
    if want_minor != got_minor:
        mismatches.append(
            f"python: manifest requires {want_minor}.x, run resolved "
            f"{resolved.get('python_version')}"
        )
    return tuple(mismatches)
