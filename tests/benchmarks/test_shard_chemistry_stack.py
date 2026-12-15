from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from benchmarks.aggregate_shards import shard_chemistry_stack


STACK = {
    "rdkit_version": "2026.9.3",
    "meeko_version": "0.8.0",
    "posebusters_version": "0.6.5",
    "python_version": "3.11.16",
}


def _shard(path: Path, rows, stack=STACK):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"cases": rows}
    if stack is not None:
        payload["chemistry_stack"] = stack
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_agreeing_shards_yield_their_common_stack(tmp_path):
    paths = [
        _shard(tmp_path / "a" / "engine_cases.json", [{"case_id": "a"}]),
        _shard(tmp_path / "b" / "engine_cases.json", [{"case_id": "b"}]),
    ]

    assert shard_chemistry_stack(paths) == STACK


def test_disagreeing_shards_are_refused(tmp_path):
    """Shards that resolved different chemistry did not run the same protocol."""
    paths = [
        _shard(tmp_path / "a" / "engine_cases.json", [{"case_id": "a"}]),
        _shard(
            tmp_path / "b" / "engine_cases.json",
            [{"case_id": "b"}],
            stack={**STACK, "rdkit_version": "2026.3.1"},
        ),
    ]

    with pytest.raises(ValueError, match="different chemistry stacks"):
        shard_chemistry_stack(paths)


def test_a_shard_without_a_recorded_stack_is_refused(tmp_path):
    paths = [
        _shard(tmp_path / "a" / "engine_cases.json", [{"case_id": "a"}]),
        _shard(tmp_path / "b" / "engine_cases.json", [{"case_id": "b"}], stack=None),
    ]

    with pytest.raises(ValueError, match="does not record a chemistry_stack"):
        shard_chemistry_stack(paths)


def test_no_shards_at_all_is_refused():
    with pytest.raises(ValueError, match="no shard chemistry stacks"):
        shard_chemistry_stack([])


def test_run_dataset_records_the_resolved_stack(tmp_path):
    """The harness every shard uses must stamp what it actually resolved."""
    from benchmarks.chemistry_stack import resolved_stack
    from benchmarks.redocking import RedockingHarnessConfig, run_dataset

    dataset = tmp_path / "dataset"
    case = dataset / "1abc_LIG"
    case.mkdir(parents=True)
    (case / "1abc_LIG_protein.pdb").write_text("ATOM\n", encoding="utf-8")
    (case / "1abc_LIG_ligand.sdf").write_text("sdf\n", encoding="utf-8")

    path = run_dataset(
        dataset_root=dataset,
        output_root=tmp_path / "out",
        config=RedockingHarnessConfig(
            benchmark="stack-probe",
            expected_case_count=1,
            run_prefix="probe",
            worker_id="probe",
        ),
    )

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["chemistry_stack"] == resolved_stack()


def test_aggregate_cli_refuses_a_stack_the_manifest_does_not_allow(tmp_path):
    """End-to-end: the authoritative aggregate job gates on protocol identity."""
    rows = [{"case_id": "a", "completed": True}]
    evaluated = [
        {
            "case_id": "a",
            "completed": True,
            "rmsd_angstrom": 1.0,
            "pb_valid": True,
            "runtime_seconds": 1.0,
            "pose_rmsd_angstroms": [1.0],
            "pose_pb_valid": [True],
            "pose_evaluation_limit": 1,
        }
    ]
    shard = tmp_path / "shards" / "a"
    _shard(
        shard / "engine_cases.json",
        rows,
        stack={**STACK, "rdkit_version": "2026.3.1"},
    )
    (shard / "evaluated_cases.json").write_text(
        json.dumps({"cases": evaluated}), encoding="utf-8"
    )
    (shard / "interaction_cases.json").write_text(
        json.dumps({"cases": []}), encoding="utf-8"
    )

    manifest = json.loads(
        Path("benchmarks/posebusters/manifest.json").read_text(encoding="utf-8")
    )
    manifest["dataset"]["paper_case_count"] = 1
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    process = subprocess.run(
        [
            sys.executable,
            "benchmarks/aggregate_shards.py",
            "--input-root",
            str(tmp_path / "shards"),
            "--manifest",
            str(manifest_path),
            "--output-root",
            str(tmp_path / "out"),
        ],
        capture_output=True,
        text=True,
    )

    assert process.returncode != 0
    assert "does not satisfy the manifest protocol" in process.stderr
    assert "rdkit_version" in process.stderr
