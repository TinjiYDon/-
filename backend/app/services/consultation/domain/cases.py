"""Scenario and C4 inputs only. Expected outcomes belong to tests."""
import json
from pathlib import Path

from app.schemas.consultation.contracts import CaseInput
from app.schemas.consultation.phase2 import ScenarioId, ScenarioInput

CASES = Path(__file__).resolve().parents[5] / "experiments" / "cases" / "c4"


async def load_case(case_id: str, variant: str) -> CaseInput:
    if case_id != "c4":
        raise ValueError("Unknown case")
    variants = json.loads((CASES / "variants.json").read_text(encoding="utf-8"))
    if variant not in variants:
        raise ValueError("Unknown variant")
    data = json.loads((CASES / "base.json").read_text(encoding="utf-8"))
    item = variants[variant]
    for clause in item["unavailable"]:
        del data["rubric"][clause]
    return CaseInput(**data, variant=variant, answer=item["answer"])


async def load_scenario(case_id: ScenarioId) -> ScenarioInput:
    """Load a fresh B2 fixture. Never load the assessment criteria into a run."""
    if case_id not in ("c1", "c2", "c3"):
        raise ValueError("Unknown scenario")
    path = CASES.parent / case_id / "case.json"
    scenario = ScenarioInput.model_validate_json(path.read_bytes())
    if scenario.case_id != case_id:
        raise ValueError("Mismatched case ID")
    return scenario
