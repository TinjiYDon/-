"""C4 data only. Expected outcomes belong to tests."""
import json
from pathlib import Path

from app.schemas.consultation.contracts import CaseInput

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
