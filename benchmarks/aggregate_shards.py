from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
from typing import Any, Iterable

HERE = Path(__file__).resolve().parent
REPOSITORY_ROOT = HERE.parent
sys.path.insert(0, str(REPOSITORY_ROOT))

from benchmarks.chemistry_stack import required_stack, stack_mismatches
from benchmarks.common import CaseResult, summarize, write_summary
from benchmarks.interaction_summary import aggregate_family_rows, render_interaction_report
from benchmarks.reliability import reliability_cohorts


def _load_payload(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _load_cases(path: Path) -> list[dict[str, Any]]:
    payload = _load_payload(path)
    rows = payload.get("cases")
    if not isinstance(rows, list):
        raise ValueError(f"{path} must contain a cases list")
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"{path} contains a non-object case row")
    return rows


def _merge_rows(
    paths: Iterable[Path],
    *,
    label: str,
) -> list[dict[str, Any]]:
    by_case: dict[str, dict[str, Any]] = {}
    for path in sorted(paths):
        for row in _load_cases(path):
            case_id = row.get("case_id")
            if not isinstance(case_id, str) or not case_id:
                raise ValueError(f"{path} contains a case without case_id")
            if case_id in by_case:
                raise ValueError(f"duplicate {label} case_id: {case_id}")
            by_case[case_id] = row
    return [by_case[key] for key in sorted(by_case)]


def aggregate(
    *,
    engine_paths: Iterable[Path],
    evaluated_paths: Iterable[Path],
    benchmark: str,
    expected_cases: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], object]:
    engine_rows = _merge_rows(engine_paths, label="engine")
    evaluated_rows = _merge_rows(evaluated_paths, label="evaluated")

    if len(engine_rows) != expected_cases:
        raise ValueError(
            "full benchmark engine case count mismatch: "
            f"expected {expected_cases}, got {len(engine_rows)}"
        )
    if len(evaluated_rows) != expected_cases:
        raise ValueError(
            "full benchmark evaluated case count mismatch: "
            f"expected {expected_cases}, got {len(evaluated_rows)}"
        )

    engine_ids = {str(row["case_id"]) for row in engine_rows}
    evaluated_ids = {str(row["case_id"]) for row in evaluated_rows}
    if engine_ids != evaluated_ids:
        missing_evaluated = sorted(engine_ids - evaluated_ids)
        missing_engine = sorted(evaluated_ids - engine_ids)
        raise ValueError(
            "engine/evaluated case sets differ: "
            f"missing_evaluated={missing_evaluated}, "
            f"missing_engine={missing_engine}"
        )

    results = tuple(CaseResult(**row) for row in evaluated_rows)
    engine_completed = sum(row.get("completed") is True for row in engine_rows)
    engine_rate = engine_completed / expected_cases
    summary = replace(
        summarize(benchmark, results),
        engine_completed_cases=engine_completed,
        engine_execution_success_rate=engine_rate,
    )
    return engine_rows, evaluated_rows, summary



def aggregate_pose_evidence(
    evaluated_paths: Iterable[Path],
    *,
    expected_case_ids: set[str],
) -> dict[str, list[dict[str, object]]]:
    merged: dict[str, list[dict[str, object]]] = {}
    for path in sorted(evaluated_paths):
        payload = _load_payload(path)
        rows = payload.get("cases")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError(f"{path} must contain a cases list of objects")
        completed_ids = {
            str(row["case_id"])
            for row in rows
            if row.get("completed") is True
        }
        evidence = payload.get("pose_evidence")
        if not isinstance(evidence, dict):
            raise ValueError(f"{path} pose_evidence must be an object")
        evidence_ids = set(evidence)
        if evidence_ids != completed_ids:
            raise ValueError(
                f"{path} pose_evidence/completed case sets differ: "
                f"missing={sorted(completed_ids - evidence_ids)}, "
                f"unexpected={sorted(evidence_ids - completed_ids)}"
            )
        for case_id, poses in evidence.items():
            if case_id not in expected_case_ids:
                raise ValueError(f"unexpected pose_evidence case_id: {case_id}")
            if case_id in merged:
                raise ValueError(f"duplicate pose_evidence case_id: {case_id}")
            if not isinstance(poses, list) or not all(
                isinstance(pose, dict) for pose in poses
            ):
                raise ValueError(
                    f"{path} pose_evidence[{case_id!r}] must be a list of objects"
                )
            merged[case_id] = poses
    return dict(sorted(merged.items()))


def aggregate_interactions(
    *,
    interaction_paths: Iterable[Path],
    expected_case_ids: set[str],
) -> tuple[list[dict[str, Any]], dict[str, object]]:
    rows = _merge_rows(interaction_paths, label="interaction")
    interaction_ids = {str(row["case_id"]) for row in rows}
    if interaction_ids != expected_case_ids:
        missing_interaction = sorted(expected_case_ids - interaction_ids)
        unexpected_interaction = sorted(interaction_ids - expected_case_ids)
        raise ValueError(
            "engine/interaction case sets differ: "
            f"missing_interaction={missing_interaction}, "
            f"unexpected_interaction={unexpected_interaction}"
        )

    successful_families: list[list[dict[str, object]]] = []
    for row in rows:
        if row.get("completed") is not True:
            continue
        families = row.get("families")
        if not isinstance(families, list) or not all(
            isinstance(family, dict) for family in families
        ):
            raise ValueError(
                f"interaction case {row['case_id']} must contain a families list"
            )
        successful_families.append(families)

    total = len(rows)
    evaluable = len(successful_families)
    summary = {
        "total_cases": total,
        "interaction_evaluable_cases": evaluable,
        "interaction_evaluability_rate": (
            evaluable / total if total else None
        ),
        "families": aggregate_family_rows(successful_families),
    }
    return rows, summary


def shard_chemistry_stack(paths: Iterable[Path]) -> dict[str, str]:
    """The chemistry stack every shard agreed on.

    Shards perform the preparation and docking, so their resolved versions --
    not the aggregating job's -- define what produced the results. Disagreement
    means the shards did not run the same protocol and must not be combined.
    """

    stacks: dict[str, dict[str, str]] = {}
    for path in sorted(paths):
        stack = _load_payload(path).get("chemistry_stack")
        if not isinstance(stack, dict):
            raise ValueError(f"{path} does not record a chemistry_stack")
        stacks[str(path)] = {str(key): str(value) for key, value in stack.items()}
    if not stacks:
        raise ValueError("no shard chemistry stacks discovered")

    distinct = {json.dumps(stack, sort_keys=True) for stack in stacks.values()}
    if len(distinct) > 1:
        rendered = "; ".join(
            f"{path}={json.dumps(stack, sort_keys=True)}"
            for path, stack in sorted(stacks.items())
        )
        raise ValueError(f"shards resolved different chemistry stacks: {rendered}")
    return next(iter(stacks.values()))


def _write_cases(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"cases": rows}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object")
    benchmark = manifest.get("benchmark")
    expected_cases = manifest.get("dataset", {}).get("paper_case_count")
    if not isinstance(benchmark, str) or not benchmark:
        raise ValueError("manifest benchmark is missing")
    if not isinstance(expected_cases, int) or isinstance(expected_cases, bool):
        raise ValueError("manifest dataset.paper_case_count must be an integer")

    engine_paths = tuple(args.input_root.rglob("engine_cases.json"))
    evaluated_paths = tuple(args.input_root.rglob("evaluated_cases.json"))
    interaction_paths = tuple(args.input_root.rglob("interaction_cases.json"))
    if not engine_paths or not evaluated_paths:
        raise ValueError("no shard benchmark artifacts discovered")
    if not interaction_paths:
        raise ValueError("no shard interaction artifacts discovered")

    chemistry_stack = shard_chemistry_stack(engine_paths)
    mismatches = stack_mismatches(required_stack(manifest), chemistry_stack)
    if mismatches:
        raise ValueError(
            "shard chemistry stack does not satisfy the manifest protocol: "
            + "; ".join(mismatches)
        )

    engine_rows, evaluated_rows, summary = aggregate(
        engine_paths=engine_paths,
        evaluated_paths=evaluated_paths,
        benchmark=benchmark,
        expected_cases=expected_cases,
    )
    expected_case_ids = {str(row["case_id"]) for row in engine_rows}
    pose_evidence = aggregate_pose_evidence(
        evaluated_paths,
        expected_case_ids=expected_case_ids,
    )

    interaction_rows, interaction_summary = aggregate_interactions(
        interaction_paths=interaction_paths,
        expected_case_ids=expected_case_ids,
    )

    args.output_root.mkdir(parents=True, exist_ok=True)
    (args.output_root / "engine_cases.json").parent.mkdir(
        parents=True, exist_ok=True
    )
    (args.output_root / "engine_cases.json").write_text(
        json.dumps(
            {"cases": engine_rows, "chemistry_stack": chemistry_stack},
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    (args.output_root / "evaluated_cases.json").write_text(
        json.dumps(
            {"cases": evaluated_rows, "pose_evidence": pose_evidence},
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    _write_cases(args.output_root / "interaction_cases.json", interaction_rows)
    write_summary(args.output_root / "summary.json", summary)
    (args.output_root / "reliability.json").write_text(
        json.dumps(
            reliability_cohorts(engine_rows, evaluated_rows),
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    (args.output_root / "interaction_summary.json").write_text(
        json.dumps(interaction_summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (args.output_root / "interaction_report.md").write_text(
        render_interaction_report(interaction_summary) + "\n",
        encoding="utf-8",
    )
    print(args.output_root / "summary.json")
    print(args.output_root / "interaction_summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
