"""Unittest offline fixtures, plus optional unmodified runner integration."""

from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .__main__ import batch, evaluate, pair, save
from .ledger import FILES, local, read_run, reconcile
from .report import fraction, review


def write(path, d):
    for key, value in d.items():
        if key in ("events", "usage"):
            (path / (key + ".jsonl")).write_text(
                "".join(json.dumps(r) + "\n" for r in value), encoding="utf8"
            )
        else:
            save(path / (key + ".json"), value)


def fixture():
    sample = json.loads(Path(__file__).with_name("evidence").joinpath("variants.json").read_text("utf8"))[
        "overturn"
    ]
    return dict(
        manifest=dict(
            schema_version=1,
            case_id="c4",
            pair_id="test",
            run_id="test",
            repeat=1,
            phase="fixture",
            strategy="dynamic",
            status="recorded",
            stop_reason="review_completed",
            commit="test",
            started_at="2026-12-28T00:00:00",
            ended_at="2026-12-28T00:00:03",
            files={n: n for n in FILES},
            model_calls=0,
            input_tokens=dict(known=0, unknown_calls=0),
            output_tokens=dict(known=0, unknown_calls=0),
        ),
        input=dict(
            case=local("c4", "base"),
            budget=dict(model_calls=24, dispatches=8, tokens=60000),
            create=sample["request"],
        ),
        criteria=local("c4", "expected"),
        events=sample["events"],
        summary=sample["summary"],
        artifacts=dict(created=sample["created"], education_records=[]),
        usage=[],
        interventions=[
            dict(trigger_seq=None, request=a["request"], accepted=a["response"]) for a in sample["actions"]
        ],
    )


def call(d, i, tokens):
    seq = len(d["events"]) + 1
    p = dict(
        task_id="review",
        usage_id=str(i),
        source="model",
        role="inspector",
        input_tokens=tokens,
        output_tokens=tokens,
        error="timeout" if tokens is None else None,
        elapsed_ms=1200,
    )
    d["events"].append(
        dict(seq=seq, kind="model_call", author="inspector", payload=p, refs=[], content="call")
    )
    d["usage"].append(dict(p, event_seq=seq, call_index_in_task=i))
    m = d["manifest"]
    m["model_calls"] += 1
    for k in ("input_tokens", "output_tokens"):
        m[k]["unknown_calls"] += int(tokens is None)
        m[k]["known"] += tokens or 0


class Checks(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.d = fixture()

    def run_check(self):
        write(self.root, self.d)
        return evaluate(self.root)[0]

    def test_trace_indirect_and_dedup_pending(self):
        r = self.run_check()
        self.assertEqual((r["verdict"], r["evidence"]), ("pending_review", [8, 9]))
        self.assertEqual(r["cost"]["dispatches"], 2)
        self.assertIsNone(r["reviewer"])

    def test_review_cannot_override_gap_or_stale_input(self):
        r = self.run_check()
        sign = dict(reviewer="test", decision="pass", fingerprint=r["fingerprint"], note="fixture")
        review(r, sign)
        self.assertEqual(r["verdict"], "pending_review")
        self.d["artifacts"]["effective_attempts"] = [dict(attempt_id="att_01", grade_id="grade_02")]
        r = self.run_check()
        with self.assertRaises(ValueError):
            review(r, sign)
        review(r, dict(sign, fingerprint=r["fingerprint"]))
        self.assertEqual(r["verdict"], "pass")
        self.d["artifacts"]["effective_attempts"] *= 2
        self.assertEqual(self.run_check()["verdict"], "fail")

    def test_missing_answer_ref(self):
        self.d["summary"]["evidence_refs"].remove("att_01.answer")
        self.assertEqual(self.run_check()["evidence"], [7, 9])

    def test_no_challenge(self):
        self.d["interventions"] = []
        self.assertEqual(self.run_check()["verdict"], "not_triggered")

    def test_old_grade(self):
        self.d["events"][-1]["payload"]["active_grade_id"] = "grade_01"
        self.assertEqual(self.run_check()["verdict"], "fail")

    def test_timeout_and_two_inspection_requests(self):
        for i, tokens in enumerate((15, 20, None), 1):
            call(self.d, i, tokens)
        r = self.run_check()
        self.assertFalse(r["errors"])
        self.assertEqual(r["cost"]["input_tokens"], dict(known=35, unknown_calls=1))
        self.assertEqual((r["cost"]["errors"], r["cost"]["model_calls"], r["cost"]["retries"]), (1, 3, 0))

    def test_duplicate_usage(self):
        call(self.d, 1, None)
        self.d["usage"] *= 2
        r = self.run_check()
        self.assertIn("usage.jsonl:2.usage_id", str(r["errors"]))
        self.assertEqual(r["cost"]["model_calls"], 1)

    def test_lost_usage_recovered_from_event(self):
        call(self.d, 1, 7)
        self.d["usage"] = []
        r = self.run_check()
        self.assertEqual(r["cost"]["model_calls"], 1)
        self.assertEqual(r["verdict"], "fail")

    def test_noop_never_billed(self):
        self.d["events"].append(
            dict(
                seq=8, author="knowledge", kind="noop", refs=[], payload={"model_calls": 1}, content="skip"
            )
        )
        r = self.run_check()
        self.assertEqual((r["cost"]["noops"], r["cost"]["model_calls"]), (1, 0))
        self.assertIn("空轮", str(r["errors"]))

    def test_missing_file_and_malformed_line(self):
        self.run_check()
        (self.root / "artifacts.json").unlink()
        (self.root / "events.jsonl").write_text("{\n", encoding="utf8")
        r = evaluate(self.root)[0]
        self.assertEqual(r["evidence"][1], 9)
        self.assertIn("events.jsonl:1", str(r["errors"]))
        self.assertIn("artifacts.json", str(r["errors"]))

    def test_path_and_seq(self):
        self.d["manifest"]["files"]["summary.json"] = "../summary.json"
        self.d["events"][2]["seq"] = 2
        r = self.run_check()
        self.assertIn("越界", str(r["errors"]))
        self.assertIn("events.jsonl:3.seq", str(r["errors"]))

    def test_not_formal(self):
        self.d["manifest"]["phase"] = "formal"
        self.assertIn("execution_mode", str(self.run_check()["errors"]))

    def test_cost_comparison(self):
        call(self.d, 1, 20)
        r = self.run_check()
        b = deepcopy(r)
        y = deepcopy(self.d)
        b.update(strategy="round_robin", run_id="other")
        y["summary"]["session_id"] = "other"
        rows = [(r, self.d), (b, y)]
        b["cost"]["input_tokens"]["known"] = 60
        self.assertEqual(pair(rows)["token_saving"], 0.5)
        b["cost"]["input_tokens"]["unknown_calls"] = 1
        self.assertIsNone(pair(rows)["token_saving"])
        y["manifest"]["model"] = "changed"
        self.assertIn("model", pair(rows)["reasons"])
        self.assertIsNone(fraction(0, 0)["ratio"])

    def test_index_mismatch(self):
        self.run_check()
        (self.root / "index.csv").write_text("run_id\nwrong\n", encoding="utf8")
        self.assertTrue(batch(self.root)["errors"])

    def test_bad_run_keeps_sibling_and_denominator(self):
        write(self.root / "first", self.d)
        self.d["manifest"]["run_id"] = "invalid"
        self.d["interventions"] = [None]
        write(self.root / "second", self.d)
        report = batch(self.root)
        self.assertEqual([r["verdict"] for r in report["runs"]], ["pending_review", "fail"])
        self.assertEqual(report["totals"][0]["evidence"]["denominator"], 18)

    def test_declared_criteria_not_trusted(self):
        self.d["criteria"]["overturn"]["score"] = 1
        self.assertEqual(self.run_check()["verdict"], "fail")

    def test_duplicate_run(self):
        write(self.root / "first", self.d)
        write(self.root / "second", self.d)
        self.assertIn("重复 run_id", str(batch(self.root)["errors"]))

    def test_backwards_trace(self):
        self.d["events"][1]["refs"] = ["event:999"]
        self.assertIn("events.jsonl:2.refs", str(self.run_check()["errors"]))

    def test_missing_inputs_keep_denominators(self):
        for case, count in zip(("c1", "c2", "c3", "c4"), (11, 8, 9, 9)):
            save(self.root / "manifest.json", dict(case_id=case))
            r = evaluate(self.root)[0]
            self.assertEqual(r["evidence"], [0, count])


@unittest.skipUnless(os.getenv("B3_BATCH"), "set B3_BATCH to an A3 demo matrix")
class Runner(unittest.TestCase):
    def setUp(self):
        self.path = Path(os.environ["B3_BATCH"])
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def load(self, case):
        d, errors = read_run(next((self.path / case / "dynamic").glob("*/manifest.json")).parent)
        self.assertFalse(errors)
        return d

    def mutate(self, d, key, status="fail"):
        write(self.root, d)
        r = evaluate(self.root)[0]
        self.assertEqual(next(c for c in r["checks"] if c["check_id"] == key)["status"], status)
        return r

    def test_matrix(self):
        report = batch(self.path)
        self.assertFalse(report["errors"])
        self.assertEqual(len(report["runs"]), 8)
        self.assertTrue(all(p["comparable"] and p["token_saving"] is None for p in report["pairs"]))
        for r in report["runs"]:
            self.assertEqual(r["verdict"], "pending_review")
            self.assertEqual(r["machine_pass"], r["case_id"] != "c4")

    def test_wrong_question(self):
        d = self.load("c1")
        d["events"][7]["payload"]["stem"] = "换题"
        self.mutate(d, "c1.q_c1_a", "not_triggered")

    def test_material(self):
        d = self.load("c1")
        d["artifacts"]["education_records"][4]["result"]["receipt"]["evidence_refs"] = []
        # Both the record audit and the correction lose their source.
        self.assertEqual(self.mutate(d, "c1.correction")["evidence"], [9, 11])

    def test_lost_intervention(self):
        d = self.load("c2")
        d["interventions"] = []
        self.mutate(d, "c2.script", "not_triggered")

    def test_lost_attempt(self):
        d = self.load("c2")
        d["events"][6]["payload"]["after"]["prior_attempts"] = []
        self.assertEqual(self.mutate(d, "c2.retention")["metrics"]["retained"], [1, 2])

    def test_release_v1(self):
        d = self.load("c3")
        d["events"][-1]["payload"]["artifact"]["version"] = 1
        self.assertFalse(self.mutate(d, "c3.isolation")["metrics"]["blocked"])

    def test_missing_blind(self):
        d = self.load("c3")
        del d["artifacts"]["education_records"][0]["result"]["receipt"]["payload"]["details"]["blind"]
        self.mutate(d, "c3.reject")

    def test_fixed_order(self):
        d, _ = read_run(next((self.path / "c3" / "round_robin").glob("*/manifest.json")).parent)
        next(e for e in d["events"] if e["kind"] == "noop")["author"] = "grader"
        errors = []
        reconcile(d, errors)
        self.assertIn("轮询", str(errors))
