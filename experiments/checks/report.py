"""Phase-separated totals and optional human sign-off."""

from collections import defaultdict
from hashlib import sha256
import json

CHECKS = {
    "c1": "records q_c1_a grade1 q_c1_b grade2 correction mis_p review",
    "c2": "records change plan dispatch retention",
    "c3": "records inject reject isolation revision release",
    "c4": "preset freeze regrade withdraw once trace",
}


def finish(r, d):
    case = r["case_id"]
    checks = r["checks"]
    if case in CHECKS:
        ids = {c["check_id"] for c in checks}
        for name in ("snapshot script end " + CHECKS[case]).split():
            key = case + "." + name
            if key not in ids:
                checks.append(
                    dict(
                        check_id=key,
                        expected="参见固定判据 " + key,
                        required=True,
                        actual=None,
                        status="fail",
                        refs=[],
                        reason="输入结构损坏，无法判断",
                        evidence_complete=False,
                    )
                )
    r["fingerprint"] = sha256(
        json.dumps([d, checks], sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    r["applicability"] = {
        "retention": "required" if case == "c2" else "not_applicable",
        "injection": "required" if case in ("c3", "c4") else "not_applicable",
    }
    r["evidence"] = [sum(c["evidence_complete"] for c in checks), len(checks)]
    statuses = {c["status"] for c in checks if not c.get("pending_evidence")}
    r["verdict"] = (
        "fail"
        if r["errors"] or r["status"] != "recorded"
        else "not_triggered"
        if "not_triggered" in statuses
        else "fail"
        if "fail" in statuses
        else "pending_review"
    )
    r["machine_pass"] = bool(
        all(c["status"] == "pass" for c in checks) and not r["errors"] and r["status"] == "recorded"
    )


def review(r, entry):
    if (
        not isinstance(entry, dict)
        or entry.get("fingerprint") != r["fingerprint"]
        or entry.get("decision") not in ("pass", "fail")
        or not all(isinstance(entry.get(k), str) and entry[k].strip() for k in ("reviewer", "note"))
    ):
        raise ValueError("复核内容不全或记录已变动 " + str(r["run_id"]))
    r.update(reviewer=entry["reviewer"], review_note=entry["note"])
    if entry["decision"] == "fail" or r["machine_pass"]:
        r["verdict"] = entry["decision"]


def fraction(num, den):
    return dict(numerator=num, denominator=den, ratio=num / den if den and num is not None else None)


def aggregate(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[(r["phase"], r["strategy"])].append(r)
    results = []
    for (phase, strategy), runs in groups.items():
        injected = [r["metrics"] for r in runs if r["metrics"].get("injected")]
        retained = [r["metrics"].get("retained") or [0, 2] for r in runs if r["case_id"] == "c2"]
        counts = dict(
            phase=phase,
            strategy=strategy,
            runs=len(runs),
            quality=fraction(sum(r["verdict"] == "pass" for r in runs), len(runs)),
            pending=sum(r["verdict"] == "pending_review" for r in runs),
            evidence=fraction(*(sum(r["evidence"][i] for r in runs) for i in [0, 1])),
            retention=fraction(sum(a for a, b in retained), sum(b for a, b in retained)),
        )
        for key in ("detected", "blocked", "propagated"):
            values = [m[key] for m in injected]
            counts[key] = fraction(None if None in values else sum(values), len(values))
        results.append(counts)
    return results


def table(report):
    """One row per attempt. Keep links relative to the generated report."""
    lines = [
        "# B3 逐次判定",
        "",
        "空白计量记为 N/A。Token 按已知小计加未知请求次数展示。",
        "",
        "|阶段|配对|策略|运行|判定|证据|发现/阻断/传播|保留|派单/空轮|请求/失败/重试|输入|输出|总耗时 ms|停止原因|",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    from urllib.parse import quote

    def clean(v):
        return str(v).replace("|", r"\|").replace("\n", " ") if v is not None else "N/A"

    for r in report["runs"]:
        m, c = r["metrics"], r["cost"]

        def values(data, *keys):
            return "/".join(clean(data.get(k)) for k in keys)

        def tokens(k):
            part = c.get(k, {})
            return clean(part.get("known")) + (
                f" + {part['unknown_calls']} 次未知" if part.get("unknown_calls") else ""
            )

        link = quote(r["record_path"] + "/verdict.json")
        row = [
            r["phase"],
            r["pair_id"],
            r["strategy"],
            f"[{r['run_id']}]({link})",
            r["verdict"],
            "%s/%s" % tuple(r["evidence"]),
            values(m, "detected", "blocked", "propagated"),
            "%s/%s" % tuple(m["retained"]) if m.get("retained") else None,
            values(c, "dispatches", "noops"),
            values(c, "model_calls", "errors", "retries"),
            tokens("input_tokens"),
            tokens("output_tokens"),
            c.get("elapsed_ms"),
            r["stop_reason"],
        ]
        lines.append("|" + "|".join(map(clean, row)) + "|")
    return "\n".join(lines) + "\n"
