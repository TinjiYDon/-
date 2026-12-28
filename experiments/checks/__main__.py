"""Run from repo root with python -m experiments.checks DIRECTORY."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from .cases import Audit
from .ledger import read_run, reconcile, structure
from .report import finish, review, aggregate, table

CASES = ("c1", "c2", "c3", "c4")
STRATEGIES = ("dynamic", "round_robin")
META = ("case_id", "strategy", "pair_id", "run_id", "repeat", "phase", "commit", "status", "stop_reason")
MANUAL = {
    "c1": "逐字核对讲义、错因、变式是否仍检验 mis_p，确认无提示",
    "c2": "核对计划理由、实际取消范围、原错题可用性",
    "c3": "对照讲义独立解答 A/C 和修订题，检查答前隐藏及修订理由",
    "c4": "逐句对照原答和 R1，核查学情有效作答明细与撤回范围",
}


def evaluate(path):
    d, errors = read_run(path)
    m = d["manifest"]
    case = m.get("case_id")
    result = {}
    for k in META:
        value = m.get(k)
        if type(value) is not (int if k == "repeat" else str):
            errors.append("manifest.json." + k + " 类型错误")
            value = None
        result[k] = value
    result.update(
        errors=errors, checks=[], cost={}, metrics={}, reviewer=None, manual=MANUAL.get(str(case))
    )
    try:
        structure(d, errors)
        for k in (*META, "files"):
            if not m.get(k):
                errors.append("manifest.json." + k)
        if (
            m.get("schema_version") != 1
            or m.get("strategy") not in STRATEGIES
            or m.get("phase") not in ("fixture", "demo", "pilot", "formal")
        ):
            errors.append("manifest.json.schema_version/strategy/phase")
        cost = result["cost"] = reconcile(d, errors)
        if (
            cost["model_calls"] > 24
            or cost["dispatches"] > 8
            or sum(cost[k]["known"] for k in ("input_tokens", "output_tokens")) > 60000
        ):
            errors.append("input.json.budget 超限")
        if case not in CASES:
            raise ValueError("manifest.json.case_id")
        audit = Audit(d)
        result.update(checks=audit.checks, metrics=audit.metrics)
        audit.common()
        getattr(audit, case)()
    except (TypeError, AttributeError, KeyError, ValueError, IndexError) as exc:
        errors.append(
            f"manifest.json / events.jsonl.payload / artifacts.json.education_records 结构错误 {exc}"
        )
    finish(result, d)
    return result, d


def comparison(d):
    m = d["manifest"]
    inp = d["input"]
    state = d["artifacts"].get("created", {}).get("initial_state", {})

    def exclude(obj, *keys):
        return {k: v for k, v in obj.items() if k not in keys}

    requests = []
    for i in d["interventions"]:
        req = exclude(i["request"], "request_id")
        if req.get("kind") == "answer":
            req["payload"] = exclude(req.get("payload", {}), "artifact_id")
        requests.append(req)
    return dict(
        model=m.get("model"),
        commit=m.get("commit"),
        criteria=d["criteria"],
        inputs=exclude(inp, "create"),
        create=exclude(inp.get("create", {}), "strategy"),
        state=exclude(state, "strategy"),
        script=requests,
    )


def pair(rows):
    reasons = []
    savings = None
    if sorted(str(r["strategy"]) for r, d in rows) != list(STRATEGIES):
        reasons.append("缺策略或同一策略存在多次尝试")
    elif any(r["errors"] for r, d in rows):
        reasons.append("记录校验失败")
    else:
        (a, x), (b, y) = sorted(rows, key=lambda item: item[0]["strategy"])
        left, right = comparison(x), comparison(y)
        reasons.extend(k for k in left if left[k] != right[k])
        if a["run_id"] == b["run_id"]:
            reasons.append("重复 run_id")
        if x["summary"].get("session_id") == y["summary"].get("session_id"):
            reasons.append("会话复用")
        if any(
            any(
                c["check_id"].endswith((".snapshot", ".script")) and c["status"] != "pass"
                for c in r["checks"]
            )
            or r["verdict"] == "not_triggered"
            for r in (a, b)
        ):
            reasons.append("输入或触发未对齐")

        def total(r):
            parts = [r["cost"][k] for k in ("input_tokens", "output_tokens")]
            if not any(p["unknown_calls"] for p in parts):
                return sum(p["known"] for p in parts)

        dynamic, fixed = total(a), total(b)
        if not reasons and fixed and dynamic is not None:
            savings = (fixed - dynamic) / fixed
    return dict(
        comparable=not reasons,
        reasons=reasons,
        token_saving=savings,
        run_ids=[r["run_id"] for r, d in rows],
    )


def batch(root, reviews=None):
    paths = sorted(root.rglob("manifest.json")) if root.is_dir() else [root]
    if not paths:
        raise ValueError("未找到 manifest.json")
    if root.is_file():
        root = root.parent
    items = []
    errors = []
    groups = defaultdict(list)
    seen = set()
    for path in paths:
        if path.name != "manifest.json":
            raise ValueError("需要 manifest.json")
        r, d = evaluate(path.parent)
        r["record_path"] = path.parent.relative_to(root).as_posix()
        if r["run_id"] in seen:
            errors.append("重复 run_id " + str(r["run_id"]))
        seen.add(r["run_id"])
        if reviews and r["run_id"] in reviews:
            review(r, reviews[r["run_id"]])
        items.append(r)
        key = tuple(r[k] for k in ("phase", "case_id", "pair_id", "repeat"))
        groups[key].append((r, d))
    index = root / "index.csv"
    if reviews and set(reviews) - seen:
        errors.append("复核含未知 run_id")
    if index.exists():
        with index.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        if len(rows) != len(items):
            errors.append("index.csv 条数不符")
        for r in items:
            found = [row for row in rows if row.get("run_id") == r["run_id"]]
            for k in (
                "case_id",
                "strategy",
                "pair_id",
                "status",
                "stop_reason",
                "record_path",
                "model_calls",
            ):
                if len(found) != 1 or found[0].get(k) != str(r.get(k, r["cost"].get(k))):
                    errors.append(f"index.csv {r['run_id']} {k}")
    pairs = [
        dict(phase=p, case_id=c, pair_id=i, repeat=n, **pair(rows)) for (p, c, i, n), rows in groups.items()
    ]
    return dict(runs=items, pairs=pairs, errors=errors, totals=aggregate(items))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--out", type=Path, default=Path("experiments/runs/b3-audit"))
    parser.add_argument("--matrix", action="store_true", help="要求同阶段四案各一对或等量重复")
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--strict", action="store_true", help="人工确认全部通过才返回 0")
    args = parser.parse_args()
    try:
        reviews = json.loads(args.reviews.read_text("utf-8-sig")) if args.reviews else {}
        if not isinstance(reviews, dict):
            raise ValueError("reviews 需要对象")
        report = batch(args.path, reviews)
    except (ValueError, OSError, csv.Error) as e:
        parser.error(str(e))
    if args.matrix:
        if not (args.path / "index.csv").is_file():
            report["errors"].append("缺少 index.csv")
        pairs = report["pairs"]
        groups = {(p["phase"], p["repeat"]) for p in pairs}
        if len({p for p, n in groups}) != 1 or any(
            sorted(str(x["case_id"]) for x in pairs if x["repeat"] == n) != list(CASES) for _, n in groups
        ):
            report["errors"].append("矩阵不完整或混合阶段")
        for p in pairs:
            if not p["comparable"]:
                report["errors"].append(str(p["pair_id"]) + str(p["reasons"]))
    for r in report["runs"]:
        save(args.out / r["record_path"] / "verdict.json", r)
        print(
            r["record_path"],
            r["verdict"],
            r["evidence"],
            r["errors"],
            [c["check_id"] for c in r["checks"] if c["status"] != "pass"],
        )
    save(args.out / "report.json", report)
    (args.out / "report.md").write_text(table(report), encoding="utf8")
    print("batch", report["errors"])
    if args.strict and any(r["verdict"] != "pass" for r in report["runs"]):
        return 1
    if report["errors"] or any(r["verdict"] in ("fail", "not_triggered") for r in report["runs"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
