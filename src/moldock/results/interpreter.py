from __future__ import annotations

from typing import Protocol, runtime_checkable

from moldock.domain import ArtifactMetadata, DockingExecutionRequest
from moldock.storage import ArtifactStore

from .analysis import PoseScientificAnalyzer
from .interactions import PoseInteractionAnalyzer
from .parser import VinaResultParser
from .repository import ScientificResultRepository


@runtime_checkable
class ScientificResultInterpreter(Protocol):
    @property
    def analysis_configuration(self) -> dict[str, object]: ...

    def interpret(
        self,
        *,
        task_id: str,
        artifact: ArtifactMetadata,
    ) -> None: ...


class NullScientificResultInterpreter:
    @property
    def analysis_configuration(self) -> dict[str, object]:
        return {}

    def interpret(
        self,
        *,
        task_id: str,
        artifact: ArtifactMetadata,
    ) -> None:
        return None


class VinaResultInterpreter:
    def __init__(
        self,
        *,
        artifact_store: ArtifactStore,
        repository: ScientificResultRepository,
        method_version: str,
        parser: VinaResultParser | None = None,
        analyzer: PoseScientificAnalyzer | None = None,
        interaction_analyzer: PoseInteractionAnalyzer | None = None,
    ) -> None:
        self._store = artifact_store
        self._repository = repository
        self._method_version = method_version
        self._parser = parser or VinaResultParser()
        self._analyzer = analyzer or PoseScientificAnalyzer(
            repository=repository
        )
        self._interaction_analyzer = (
            interaction_analyzer
            or PoseInteractionAnalyzer(repository=repository)
        )

    @property
    def analysis_configuration(self) -> dict[str, object]:
        analyzer = self._analyzer
        interactions = self._interaction_analyzer
        return {
            "rmsd": {
                "method": "pdbqt_atom_order_direct_rmsd",
                "method_version": analyzer.METHOD_VERSION,
                "aligned": False,
                "symmetry_corrected": False,
            },
            "clustering": {
                "method": "rank_ordered_leader_rmsd",
                "method_version": analyzer.METHOD_VERSION,
                "threshold_angstrom": analyzer._threshold,
            },
            "interactions": {
                "method": "pdbqt_geometric_interactions",
                "method_version": interactions.METHOD_VERSION,
                "contact_cutoff_angstrom": interactions._contact_cutoff,
                "hydrophobic_cutoff_angstrom": interactions._hydrophobic_cutoff,
                "hydrogen_bond_da_cutoff_angstrom": interactions._hbond_da_cutoff,
                "hydrogen_bond_ha_cutoff_angstrom": interactions._hbond_ha_cutoff,
                "hydrogen_bond_angle_degrees": interactions._hbond_angle,
                "donor_hydrogen_cutoff_angstrom": interactions._donor_h_cutoff,
                "salt_bridge_cutoff_angstrom": interactions._salt_bridge_cutoff,
                "ligand_positive_charge_min": interactions._ligand_positive_charge_min,
                "ligand_negative_charge_max": interactions._ligand_negative_charge_max,
            },
        }

    def interpret(
        self,
        *,
        task_id: str,
        artifact: ArtifactMetadata,
    ) -> None:
        self._interpret(
            task_id=task_id,
            artifact=artifact,
            request=None,
        )

    def interpret_with_request(
        self,
        *,
        task_id: str,
        artifact: ArtifactMetadata,
        request: DockingExecutionRequest,
    ) -> None:
        self._interpret(
            task_id=task_id,
            artifact=artifact,
            request=request,
        )

    def _interpret(
        self,
        *,
        task_id: str,
        artifact: ArtifactMetadata,
        request: DockingExecutionRequest | None,
    ) -> None:
        if artifact.kind != "docking_pose":
            return

        content = self._store.read(artifact.uri)
        parsed = self._parser.parse(
            task_id=task_id,
            attempt_id=artifact.producer_attempt_id,
            source_artifact_id=artifact.artifact_id,
            content=content,
            method_version=self._method_version,
        )

        for pose in parsed.poses:
            self._repository.register_pose(pose)
        for score in parsed.scores:
            self._repository.register_score(score)
        for ranking in parsed.rankings:
            self._repository.register_ranking(ranking)

        self._analyzer.analyze(
            attempt_id=artifact.producer_attempt_id,
            content=content,
        )
        if (
            request is not None
            and (
                b"ATOM" in request.receptor_pdbqt
                or b"HETATM" in request.receptor_pdbqt
            )
        ):
            self._interaction_analyzer.analyze(
                attempt_id=artifact.producer_attempt_id,
                receptor_pdbqt=request.receptor_pdbqt,
                pose_pdbqt=content,
            )
