"""Validated JSON produced by the B2 experts."""
from graphlib import TopologicalSorter
from typing import Literal

from pydantic import Field, model_validator

from app.schemas.consultation.contracts import Contract
from app.schemas.consultation.phase2 import Key, Positive


class Material(Contract):
    id: Key
    page: Positive
    text: Key
    source: Key
    topic: Key

    @property
    def locator(self):
        return f"{self.id}.p{self.page}"


class Concept(Contract):
    name: Key
    definition: Key
    prerequisites: list[Key]
    quote: Key


class Knowledge(Contract):
    concepts: list[Concept] = Field(min_length=1)
    inferences: list[Key]

    @model_validator(mode="after")
    def acyclic(self):
        graph = {c.name: c.prerequisites for c in self.concepts}
        if len(graph) != len(self.concepts) or any(set(v) - graph.keys() for v in graph.values()):
            raise ValueError("Duplicate or unresolved concept")
        tuple(TopologicalSorter(graph).static_order())
        return self


class Draft(Contract):
    stem: Key
    options: dict[Key, Key] = Field(min_length=2)
    answer: Key
    explanations: dict[Key, Key]
    rubric: Key

    @model_validator(mode="after")
    def check_options(self):
        if self.answer not in self.options or self.options.keys() != self.explanations.keys():
            raise ValueError("Missing option or explanation")
        if len(set(self.options.values())) != len(self.options):
            raise ValueError("Duplicate choices")
        return self


class Question(Contract):
    stem: Key
    options: dict[Key, Key] = Field(min_length=2)
    answer: Key
    rubric: Key
    topic: Key
    status: Literal["draft", "approved", "rejected"] = "draft"
    material_refs: list[Key] = Field(min_length=1)
    explanations: dict[Key, Key] = Field(default_factory=dict)
    source: Key = "独立练习"

    @model_validator(mode="after")
    def has_key(self):
        if self.answer not in self.options:
            raise ValueError("Unknown answer key")
        return self

    def public_stem(self):
        return self.stem + " " + "  ".join(f"{k}. {v}" for k, v in self.options.items())


class Blind(Contract):
    choices: list[Key]
    reasoning: Key


class Check(Contract):
    choices: list[Key]
    reason: Key
    quote: Key
    uncertain: bool


class Mark(Contract):
    criterion: Key
    earned: int = Field(strict=True, ge=0)
    maximum: Positive
    reason: Key

    @model_validator(mode="after")
    def bounded(self):
        if self.earned > self.maximum:
            raise ValueError("Invalid points")
        return self


class Grading(Contract):
    marks: list[Mark] = Field(min_length=1)
    error_type: Literal["concept", "calculation", "other", "none"]
    feedback: Key


class Verification(Contract):
    relation: Literal["support", "conflict", "insufficient"]
    quote: str
    reason: Key
