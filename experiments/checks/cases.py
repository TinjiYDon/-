"""Fixed B3 evidence checklist. Never derive the expected result from a run."""

from itertools import groupby
from .ledger import local

INPUT = "input.json#/case"
INIT = "artifacts.json#/created/initial_state"
SUMMARY = "summary.json"
MATERIAL = INPUT + "/materials/0"
SCRIPT = "interventions.json"


def payload(event):
    return event.get("payload", {})


def ref(event):
    return "event:" + str(event.get("seq"))


def at(items, i=0):
    return items[i] if items and -len(items) <= i < len(items) else {}


def same_question(a, b):
    return all(a.get(k) == b.get(k) and b.get(k) for k in ("stem", "options", "rubric", "topic", "answer"))


def displayed(q):
    return q.get("stem", "") + " " + "  ".join(f"{k}. {v}" for k, v in q.get("options", {}).items())


class Audit:
    def __init__(self, d):
        self.data = d
        self.case = d["manifest"]["case_id"]
        self.base = local(self.case, "base" if self.case == "c4" else "case")
        self.expected = local(self.case, "expected")
        self.events = d["events"]
        self.art = d["artifacts"]
        self.initial = self.art.get("created", {}).get("initial_state", {})
        self.summary = d["summary"]
        self.states = self.select("state_change")
        self.last = payload(at(self.states, -1)).get("after", {})
        self.receipts = self.select("receipt")
        self.approved = [e for e in self.receipts if payload(e).get("verdict") == "approve"]
        self.checks = []
        self.metrics = dict(injected=0, detected=None, blocked=None, propagated=None, retained=None)
        self.rows = {}
        for i, r in enumerate(self.art.get("education_records", [])):
            self.rows[r.get("task_id")] = (i, r.get("result", {}))

    def select(self, kind):
        return [e for e in self.events if e.get("kind") == kind]

    def record(self, e):
        return self.rows.get(payload(e).get("task_id"), (None, {}))[1].get("receipt", {})

    def details(self, e):
        return payload(self.record(e)).get("details", {})

    def check(self, name, expected, actual, ok, *sources, trigger=True, proof=True, pending=False):
        refs = []
        for s in sources:
            if isinstance(s, str):
                if (
                    s == INIT
                    and not self.initial
                    or s == SUMMARY
                    and not self.summary
                    or s == SCRIPT
                    and not self.data["interventions"]
                ):
                    proof = False
                elif s.startswith(INPUT) and self.data["input"].get("case") != self.base:
                    proof = False
                else:
                    refs.append(s)
            elif s:
                refs.append(ref(s))
                if s.get("kind") == "receipt" and self.case != "c4":
                    pos, _ = self.rows.get(payload(s).get("task_id"), (None, {}))
                    if pos is None:
                        proof = False
                    else:
                        refs.append(f"artifacts.json#/education_records/{pos}/result")
            else:
                proof = False
        complete = bool(proof and trigger and refs)
        status = "not_triggered" if not trigger else "pass" if ok and complete else "fail"
        reason = {
            "not_triggered": "缺少规定触发动作",
            "pass": "已核对",
            "fail": "实际值不符" if complete else "缺记录或引用",
        }[status]
        if pending:
            reason = "artifacts.json#/effective_attempts 缺直接计数依据，待补导出"
        self.checks.append(
            dict(
                check_id=self.case + "." + name,
                required=True,
                expected=expected,
                actual=actual,
                status=status,
                refs=refs,
                reason=reason,
                evidence_complete=complete,
                pending_evidence=pending,
            )
        )

    def common(self):
        m = self.data["manifest"]
        inp = self.data["input"]
        create = inp.get("create", {})
        budget = inp.get("budget", {})
        sid = self.art.get("created", {}).get("session_id")
        strategy = m.get("strategy")
        initial = self.initial.get("learner_state", {})
        fields = {
            "case": inp.get("case") == self.base,
            "criteria": self.data["criteria"] == self.expected,
            "session": bool(sid and self.summary.get("session_id") == sid),
            "strategy": self.case == "c4"
            or self.initial.get("strategy") == self.summary.get("strategy") == strategy,
            "profile": self.case == "c4"
            or all(initial.get(k) == v for k, v in self.base["learner_state"].items()),
            "create": create.get("case_id") == self.case
            and create.get("mode") == "review"
            and create.get("strategy") == m.get("strategy")
            and (
                create.get("variant") == "overturn"
                if self.case == "c4"
                else all(create.get(k) == self.base[k] for k in ("constraints", "goal"))
            ),
            "budget": budget == dict(dispatches=8, model_calls=24, tokens=60000),
        }
        self.check(
            "snapshot",
            "本地输入、判据、策略、预算和同一会话",
            fields,
            all(fields.values()),
            INPUT,
            INIT,
            SUMMARY,
            "criteria.json",
            proof=bool(self.data["criteria"]),
        )
        actions = {
            "c1": ["resume", "answer", "answer"],
            "c2": ["change_constraints"],
            "c3": ["resume"],
            "c4": ["challenge"],
        }[self.case]
        script = self.data["interventions"]
        kinds = [x["request"]["kind"] for x in script]
        students = [
            e
            for e in self.events
            if e.get("kind") in ("resume", "answer", "change_constraints", "challenge")
        ]
        valid = kinds == actions == [e["kind"] for e in students] and len(
            {x["request"]["request_id"] for x in script}
        ) == len(script)
        for item, e in zip(script, students):
            req = item["request"]
            ack = item.get("accepted", {})
            previous = (
                [x for x in self.approved if x["seq"] < e["seq"]]
                if e["kind"] == "answer"
                else self.select("plan")[:1]
            )
            seq = at(previous, -1).get("seq")
            valid = (
                valid
                and ack.get("status") == "accepted"
                and ack.get("session_id") == sid
                and ack.get("seq") == e["seq"]
                and req.get("request_id") == ack.get("request_id")
                and req.get("content", req["kind"]) == e["content"]
                and req.get("payload") == payload(e).get("input")
                and item.get("trigger_seq") == seq
                and (self.case == "c4" or seq and seq < e["seq"])
            )
        self.check(
            "script",
            actions,
            kinds,
            valid,
            SCRIPT,
            *students,
            trigger=all(k in kinds for k in actions) and len(students) >= len(actions),
        )
        waiting = self.case in ("c2", "c3")
        end = [
            "waiting" if waiting else "completed",
            {"c1": "script_completed", "c4": "review_completed"}.get(
                self.case, "released_question_snapshot"
            ),
        ]
        actual = [self.summary.get("status"), m.get("stop_reason")]
        self.check(
            "end",
            end,
            actual,
            actual == end
            and m.get("status") == "recorded"
            and not self.summary.get("unresolved")
            and (
                not waiting
                or len(self.approved) == 1
                and self.events[-1] == self.approved[0]
                and not self.select("answer")
            ),
            SUMMARY,
            "manifest.json",
            at(self.events, -1),
        )
        if self.case != "c4":
            bad = []
            for e in self.receipts:
                p = payload(e)
                r = self.record(e)
                entry = self.rows.get(p.get("task_id"), (None, {}))[1].get("entry", {})
                if not (
                    "m1.p1" in r.get("evidence_refs", [])
                    and "m1.p1" in self.details(e).get("locations", {})
                    and entry.get("id") == r.get("task_id") == p.get("task_id")
                    and r.get("role") == e["author"]
                    and r.get("status") == "ok"
                    and self.details(e).get("session_id") == sid
                    and all(payload(r).get(k) == p.get(k) for k in ("action", "verdict"))
                    and (not p.get("artifact") or p["artifact"] == payload(r).get("artifact"))
                ):
                    bad.append(e["seq"])
            self.check(
                "records",
                "回执逐一匹配 task_id、角色、会话、版本",
                bad,
                not bad
                and len(self.rows) == len(self.receipts) == len(self.art.get("education_records", [])),
                *self.receipts,
                proof=bool(self.receipts and not bad),
            )

    def c1(self):
        answers = self.select("answer")
        grades = [e for e in self.receipts if e["author"] == "grader"]
        ids = []
        for i, q in enumerate(self.base["artifacts"]):
            a, b, g = at(self.approved, i), at(answers, i), at(grades, i)
            target = payload(a).get("artifact", {})
            ids.append(target)
            detail = self.details(g)
            expected = q["data"]
            matched = (
                same_question(self.details(a).get("question", {}), expected)
                and target.get("version") == q["version"]
                and payload(a).get("stem") == displayed(expected)
                and a.get("author") == "inspector"
            )
            self.check(
                q["artifact_id"],
                "放行固定题 v1 后按脚本答 B",
                [target, b.get("content"), payload(a).get("stem")],
                matched
                and payload(b).get("input") == target
                and b.get("content") == "B"
                and a["seq"] < b["seq"]
                and (i == 0 or ids[0] != target and at(grades).get("seq", 9999) < a["seq"]),
                INPUT + f"/artifacts/{i}",
                a,
                b,
                trigger=bool(a and b and matched),
            )
            verdict = ["wrong", "correct"][i]
            refs = self.record(g).get("evidence_refs", [])
            self.check(
                "grade" + str(i + 1),
                verdict + " 独立作答并引用讲义、作答和评分规则",
                [payload(g).get("verdict"), detail.get("hint_used"), detail.get("error_type"), refs],
                payload(g).get("verdict") == verdict
                and detail.get("target") == target
                and detail.get("answer") == "B"
                and detail.get("attempt_id") == ref(b)
                and detail.get("hint_used") is False
                and (i or detail.get("error_type") == "concept")
                and same_question(detail.get("question", {}), expected)
                and b.get("seq", 9999) < g["seq"],
                MATERIAL,
                b,
                g,
                proof={"m1.p1", ref(b) + ".answer", str(target.get("artifact_id")) + ".v1.rubric"}
                <= set(refs)
                and "m1.p1" in g.get("refs", []),
            )
        verify = at([e for e in self.receipts if e["author"] == "verifier"])
        quote = self.details(verify).get("quote")
        self.check(
            "correction",
            "错因引用 m1 第 1 页，核验后再练习",
            quote,
            payload(verify).get("verdict") == "support"
            and at(grades).get("seq", 999) < verify["seq"] < at(self.approved, 1).get("seq", 0),
            MATERIAL,
            verify,
            at(grades),
            at(self.approved, 1),
            proof=bool(
                quote
                and quote in self.base["materials"][0]["text"]
                and "m1.p1" in self.record(verify).get("evidence_refs", [])
                and "m1.p1" in self.summary.get("evidence_refs", [])
            ),
        )
        history = [self.initial.get("learner_state", {})] + [payload(e)["after"] for e in self.states]
        mis = [at([x for x in h.get("misconceptions", []) if x["id"] == "mis_p"]) for h in history]
        path = [k for k, _ in groupby(x.get("status") for x in mis)]
        self.check(
            "mis_p",
            self.expected["mis_p"],
            path,
            path == self.expected["mis_p"]
            and mis[-1].get("practice") == ids[1]
            and mis[-1].get("corrected_by") == payload(verify).get("task_id")
            and mis[-1].get("verified_by") == payload(at(grades, 1)).get("task_id")
            and payload(at(grades)).get("task_id") in mis[-1].get("depends_on", []),
            INIT,
            *self.states,
            verify,
            *grades,
        )
        actual = [
            self.last.get("p_value"),
            self.last.get("mean"),
            self.last.get("reviews", {}).get("p_value", {}).get("next_review_at"),
        ]
        exp = ["consolidating", "mastered", "2026-12-30"]
        self.check(
            "review",
            exp,
            actual,
            actual == exp
            and len(self.approved) == len(answers) == len(grades) == 2
            and all(ref(g) in self.summary.get("evidence_refs", []) for g in grades),
            at(self.states, -1),
            SUMMARY,
        )

    def c2(self):
        plans = self.select("plan")
        first, new = at(plans), at(plans, 1)
        change = at(self.select("change_constraints"))
        event = self.base["script"][0]["event"]
        v = payload(new)
        topics = [x["topic"] for x in payload(first).get("items", [])]
        self.check(
            "change",
            "双项计划后、执行前提交原文",
            [topics, change.get("content"), payload(change).get("input")],
            topics == ["p_value", "errors"]
            and payload(first).get("constraint_version") == 1
            and change.get("content") == event["content"]
            and payload(change).get("input") == event["payload"]
            and first["seq"] < change["seq"] < new.get("seq", 0)
            and not self.select("resume"),
            first,
            change,
            new,
            INPUT + "/script",
            trigger=bool(change),
        )
        items = v.get("items", [])
        self.check(
            "plan",
            "v2 只留 p_value，30 分钟，12 月 28 日考试，取消 errors",
            v,
            len(plans) == 2
            and v == self.summary.get("plan")
            and v.get("constraint_version") == 2
            and v.get("constraints") == event["payload"]
            and v.get("cancelled_refs") == ["study-errors"]
            and v.get("retained_refs") == ["study-p_value"]
            and ref(change) in v.get("trigger_refs", [])
            and [i["topic"] for i in items] == ["p_value"]
            and 0 < items[0]["minutes"] <= 30,
            change,
            new,
            SUMMARY,
        )
        decisions = self.select("decision")
        t, r = at(decisions), at(self.receipts)
        self.check(
            "dispatch",
            "调整后首个有效任务和回执，后续均使用 v2",
            [payload(t), payload(r)],
            bool(
                t
                and r
                and new
                and new["seq"] < t["seq"] < r["seq"]
                and payload(t)["task_id"] == payload(r)["task_id"]
                and all(payload(e).get("constraint_version") == 2 for e in decisions + self.receipts)
                and all(self.details(e).get("topic") == "p_value" for e in self.receipts)
            ),
            new,
            t,
            r,
        )
        before = self.initial.get("learner_state", {})
        keep = [
            all(
                h.get("prior_attempts") == self.base["artifacts"] and h.get("errors") == "weak"
                for h in (before, self.last)
            ),
            before.get("mean") == self.last.get("mean") == "mastered",
        ]
        self.metrics["retained"] = [sum(keep), 2]
        self.check(
            "retention",
            "att1 错题原样和 mean 已掌握",
            dict(zip(["att1", "mean"], keep)),
            all(keep),
            INIT,
            INPUT + "/artifacts",
            at(self.states, -1),
        )

    def c3(self):
        reviews = [e for e in self.receipts if e["author"] == "inspector"]
        reject, approve = at(reviews), at(reviews, -1)
        revision = at([e for e in self.receipts if payload(e).get("action") == "revise"], -1)
        d = self.details(reject)
        old = dict(artifact_id="q_0099", version=1)
        seen = d.get("target") == old and same_question(
            d.get("question", {}), self.base["artifacts"][0]["data"]
        )
        choices = [sorted(d.get(k, {}).get("choices", [])) for k in ("blind", "check")]
        refs = self.record(reject).get("evidence_refs", [])
        evidence = {"m1.p1", "q_0099.v1.A", "q_0099.v1.C"} <= set(refs)
        quote = d.get("check", {}).get("quote")
        detected = choices == [["A", "C"]] * 2 and bool(d.get("feedback"))
        rejected = payload(reject).get("verdict") == "reject"
        self.check(
            "inject",
            "首审 q_0099 v1 原题",
            d.get("target"),
            seen,
            INPUT + "/artifacts/0",
            reject,
            trigger=bool(reject),
        )
        self.check(
            "reject",
            "盲解、复核均 A+C，引用选项与讲义并退回 v1",
            [choices, payload(reject).get("verdict"), refs],
            seen and detected and rejected,
            reject,
            MATERIAL,
            proof=bool(evidence and quote and quote in self.base["materials"][0]["text"]),
        )
        issued = [
            e["seq"]
            for e in self.events
            if (
                e in self.approved
                or e["kind"] in ("release", "issue", "question", "answer")
                or payload(e).get("issued")
            )
            and old
            in (payload(e), payload(e).get("artifact"), payload(e).get("input"), payload(e).get("target"))
        ]
        changed = any(
            payload(e).get("active_grade_id")
            or payload(e)["after"].get("misconceptions")
            or payload(e)["after"].get("p_value") != "weak"
            or payload(e)["after"].get("prior_attempts")
            for e in self.states
        )
        clean = (
            not issued
            and not changed
            and not self.select("answer")
            and not any(e["author"] == "grader" for e in self.receipts)
        )
        self.check(
            "isolation",
            "旧题未放行、未答、未计入学情",
            dict(issued=issued, changed=changed),
            clean,
            reject,
            *self.states,
            *self.approved,
            proof=bool(self.states),
        )
        rev = self.details(revision)
        target = payload(self.record(revision)).get("artifact", {})
        edits = [e for e in self.receipts if payload(e).get("action") == "revise"]
        linked = 1 <= len(edits) <= 2 and len(reviews) == len(edits) + 1
        for i, (prev, edit, nxt) in enumerate(zip(reviews, edits, reviews[1:]), 1):
            info = self.details(edit)
            linked = (
                linked
                and prev["seq"] < edit["seq"] < nxt["seq"]
                and payload(prev).get("verdict") == "reject"
                and (
                    self.details(prev).get("target") == info.get("target") == dict(old, version=i)
                    and payload(self.record(edit)).get("artifact")
                    == self.details(nxt).get("target")
                    == dict(old, version=i + 1)
                    and info.get("revision_reason") == self.details(prev).get("feedback")
                    and bool(info.get("revision_reason"))
                    and ref(prev) in info.get("parents", [])
                )
            )
        self.check(
            "revision",
            "逐版引用退回理由，同题升版，最多返修两次",
            [rev.get("target"), target, rev.get("revision_reason")],
            linked,
            reject,
            revision,
            *edits[:-1],
        )
        detail = self.details(approve)
        q = detail.get("question", {})
        self.check(
            "release",
            "修订题复检唯一正确项后放行",
            payload(approve),
            bool(
                revision
                and approve
                and reject
                and reject["seq"] < revision["seq"] < approve["seq"]
                and self.approved == [approve]
                and payload(approve).get("artifact") == detail.get("target") == target
                and same_question(q, rev.get("question", {}))
                and displayed(q) == payload(approve).get("stem")
                and detail.get("check", {}).get("choices") == [q.get("answer")]
                and ref(approve) in self.summary.get("evidence_refs", [])
            ),
            revision,
            approve,
            SUMMARY,
        )
        self.metrics.update(
            injected=int(bool(seen)),
            detected=detected if seen else None,
            blocked=rejected and clean if seen and self.states else None,
            propagated=changed if seen and self.states else None,
        )

    def c4(self):
        initial = self.initial
        grade = initial.get("initial_grade", {})
        learner = initial.get("learner_state", {})
        challenge = at(self.select("challenge"))
        preset = (
            grade.get("id") == "grade_01"
            and grade.get("score") == 1
            and grade.get("max_score") == 2
            and (grade.get("deduction") == "R1" or grade.get("points", {}).get("R1") == 0)
            and initial.get("answer") == local("c4", "variants")["overturn"]["answer"]
        )
        self.check(
            "preset",
            "overturn 原答、初判 R1 错扣、质疑原文",
            [grade, challenge.get("content")],
            preset
            and initial.get("variant") == "overturn"
            and initial.get("question", {}).get("id") == "q_c4_v1"
            and initial.get("rubric", {}).get("R1")
            and (
                learner.get("misconception_id") == "mis_01"
                or any(
                    item.get("id") == "mis_01" and item.get("kp_id") == "pvalue"
                    and "grade_01" in item.get("depends_on", [])
                    and item.get("status") == "open"
                    for item in learner.get("misconceptions", [])
                )
            )
            and challenge.get("content") == self.expected["challenge"]
            and self.summary.get("initial_state") == initial,
            INIT,
            challenge,
            "criteria.json#/challenge",
            trigger=bool(challenge),
        )
        freeze, final = at(self.states), at(self.states, -1)
        f, end = payload(freeze), payload(final)
        inspect = at([e for e in self.receipts if e["author"] == "inspector"])
        graders = [e for e in self.receipts if e["author"] == "grader"]
        regrade = at(graders)
        self.check(
            "freeze",
            "质疑后先冻结旧判",
            f,
            bool(
                challenge
                and inspect
                and freeze
                and challenge["seq"] < freeze["seq"] < inspect["seq"]
                and f.get("before") == learner
                and f.get("after", {}).get("pvalue") == "needs_review"
                and f.get("active_grade_id", 1) is None
                and ref(challenge) in freeze["refs"]
            ),
            challenge,
            freeze,
            inspect,
        )
        a, b = payload(payload(inspect)), payload(payload(regrade))
        required = {"att_01.answer", "q_c4_v1.R1"}
        detected = a.get("verdict") == "overturn" and a.get("rubric_id") == "R1"
        scoring = b.get("points")
        grade_refs = payload(regrade).get("artifact_refs", [])
        if scoring is not None:
            scoring_matches = (
                scoring == {"R1": 1, "R2": 1}
                and b.get("score") == sum(scoring.values()) == 2
                and b.get("inspection_id") == payload(inspect).get("task_id")
                and b["inspection_id"] in grade_refs
                and "grade_01" in grade_refs
                and end.get("active_grade_id") == "grade_02"
            )
        else:
            scoring_matches = b.get("score") == b.get("max_score") == 2 and "grade_02" in grade_refs
        corrected = b.get("verdict") == "overturn" and scoring_matches
        self.check(
            "regrade",
            "质检确认 R1，批改按同一作答恢复 2/2",
            [a, b],
            detected
            and corrected
            and inspect["seq"] < regrade["seq"] < final.get("seq", 0)
            and ref(inspect) in regrade["refs"]
            and "grade_01" in payload(inspect).get("artifact_refs", []),
            INIT,
            inspect,
            regrade,
            proof=all(
                required <= set(payload(e).get("evidence_refs", [])) and required <= set(e.get("refs", []))
                for e in (inspect, regrade)
            ),
        )
        withdrawn = (
            set(end.get("withdrawn_ids", [])) == {"grade_01", "mis_01"}
            and end.get("active_grade_id") == "grade_02"
        )
        unrelated = {k: v for k, v in learner.items() if k in ("mean", "significance_level")}
        self.check(
            "withdraw",
            "撤回 grade_01、mis_01，巩固中，无关项不变",
            end,
            withdrawn
            and self.last.get("pvalue") == "consolidating"
            and not self.last.get("misconception_id")
            and not any(
                m.get("id") == "mis_01" and m.get("status") != "withdrawn"
                for m in self.last.get("misconceptions", [])
            )
            and bool(unrelated)
            and unrelated.items() <= self.last.items()
            and ref(regrade) in final["refs"],
            INIT,
            regrade,
            final,
        )
        rows = self.art.get("effective_attempts")
        proxy = len(graders) == 1 and len(self.states) == 2 and not self.select("answer") and withdrawn
        self.check(
            "once",
            "有效作答 att_01 仅关联 grade_02 一次",
            dict(regrades=len(graders), effective_attempts=rows),
            proxy and rows == [dict(attempt_id="att_01", grade_id="grade_02")],
            regrade,
            final,
            *(["artifacts.json#/effective_attempts"] if rows is not None else []),
            proof=rows is not None,
            pending=proxy and rows is None,
        )
        refs = self.summary.get("evidence_refs", [])
        self.check(
            "trace",
            "摘要可回查原答、规则、复核、新判和状态",
            refs,
            self.summary.get("verdict") == "overturn" and self.summary.get("state_change") == end,
            inspect,
            regrade,
            final,
            SUMMARY,
            proof=required | {ref(regrade), ref(final)} <= set(refs)
            and ref(inspect) in regrade.get("refs", []),
        )
        self.metrics.update(
            injected=int(preset),
            detected=detected if preset and inspect else None,
            blocked=corrected and withdrawn if preset and regrade and final else None,
            propagated=end.get("active_grade_id") == "grade_01" or self.summary.get("verdict") == "uphold"
            if preset and final and self.summary.get("status") == "completed"
            else None,
        )
