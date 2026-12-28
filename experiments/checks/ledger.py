"""Read A3 exports and reconcile chargeable requests independently."""

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

FILES = (
    "input.json",
    "criteria.json",
    "events.jsonl",
    "usage.jsonl",
    "artifacts.json",
    "summary.json",
    "interventions.json",
)
ROLES = ("knowledge", "verifier", "author", "inspector", "grader")


def read_run(path):
    data, errors = {}, []
    for name in ("manifest.json", *FILES):
        rows = name.endswith("jsonl") or name == "interventions.json"
        data[name.split(".")[0]] = value = [] if rows else {}
        try:
            mapping = data["manifest"].get("files", {})
            if not isinstance(mapping, dict):
                raise ValueError("manifest.json.files")
            file = (path / mapping.get(name, name)).resolve()
            if not file.is_relative_to(path.resolve()):
                raise ValueError("manifest.json.files 路径越界")
            raw = file.read_text(encoding="utf-8-sig")
            if name.endswith("jsonl"):
                for i, line in enumerate(raw.splitlines(), 1):
                    try:
                        row = json.loads(line)
                        if not isinstance(row, dict):
                            raise ValueError("需要对象")
                        value.append(row)
                    except ValueError as e:
                        errors.append(f"{name}:{i} {e}")
            else:
                item = json.loads(raw)
                if not isinstance(item, type(value)):
                    raise ValueError("根类型错误")
                data[name.split(".")[0]] = item
        except (OSError, ValueError, TypeError) as e:
            errors.append(f"{name} {getattr(e, 'strerror', None) or e}")
    return data, errors


def structure(d, errors):
    files = d["manifest"].get("files")
    if isinstance(files, dict):
        for name in FILES:
            if name not in files:
                errors.append("manifest.json.files." + name)
    for key in ("status", "session_id", "evidence_refs", "unresolved"):
        if key not in d["summary"]:
            errors.append("summary.json." + key)
    for key in ("session_id", "initial_state"):
        if key not in d["artifacts"].get("created", {}):
            errors.append("artifacts.json.created." + key)
    for i, item in enumerate(d["interventions"]):
        for field in ("request", "accepted"):
            if not isinstance(item, dict) or not isinstance(item.get(field), dict):
                errors.append(f"interventions.json#/{i}/{field}")
    for i, e in enumerate(d["events"], 1):
        for field in ("seq", "kind", "author", "content", "payload", "refs"):
            if field not in e:
                errors.append(f"events.jsonl:{i}.{field}")
    records = d["artifacts"].get("education_records")
    if not isinstance(records, list):
        errors.append("artifacts.json#/education_records")
        return
    for i, row in enumerate(records):
        for keys in (("task_id",), ("result", "entry"), ("result", "receipt", "payload", "details")):
            value = row
            for key in keys:
                if not isinstance(value, dict) or key not in value:
                    errors.append(f"artifacts.json#/education_records/{i}/" + "/".join(keys))
                    break
                value = value[key]


def local(case, name):
    return json.loads((Path(__file__).parents[1] / "cases" / case / (name + ".json")).read_text("utf8"))


def reconcile(d, errors):
    m = d["manifest"]
    calls = {}
    events = {}
    noops = 0
    dispatch = []
    slots = []
    positions = Counter()
    for i, e in enumerate(d["events"], 1):
        loc = f"events.jsonl:{i}"
        if e.get("seq") != i:
            errors.append(loc + ".seq")
        if not all(
            isinstance(e.get(k), t)
            for k, t in (
                ("kind", str),
                ("author", str),
                ("content", str),
                ("refs", list),
                ("payload", dict),
            )
        ):
            errors.append(loc + ".kind/author/content/refs/payload")
            continue
        for ref in e["refs"]:
            if str(ref).startswith("event:"):
                num = ref[6:].split(".")[0]
                if not num.isdigit() or not 0 < int(num) < i:
                    errors.append(loc + ".refs " + ref)
        p = e["payload"]
        if e["kind"] == "noop":
            noops += 1
            slots.append(e["author"])
            if any(
                p.get(k)
                for k in (
                    "task_id",
                    "usage_refs",
                    "usage_id",
                    "model_calls",
                    "input_tokens",
                    "output_tokens",
                )
            ):
                errors.append(loc + ".payload 空轮计费或派单")
        elif e["kind"] == "decision":
            if m.get("case_id") == "c4":
                if e["author"] == "system":
                    slots.append({"inspect": "inspector", "grade": "grader"}.get(p.get("action")))
                    if p.get("task_id"):
                        dispatch.append(p["task_id"])
            else:
                slots.append(p.get("role"))
                dispatch.append(p.get("task_id"))
                if not (
                    p.get("action") in (p.get("candidates") or [])
                    and e["refs"]
                    and e["content"]
                    and p.get("role") in ROLES
                    and p.get("strategy") == m.get("strategy")
                ):
                    errors.append(loc + ".payload.candidates/role/strategy/refs")
                if not any(
                    r.get("kind") == "receipt"
                    and r.get("author") == p.get("role")
                    and r["payload"].get("task_id") == p.get("task_id")
                    and r["payload"].get("action") == p.get("action")
                    and f"event:{i}" in r["refs"]
                    for r in d["events"][i:]
                ):
                    errors.append(loc + ".payload.task_id 缺执行回执")
        elif e["kind"] == "receipt" and m.get("case_id") == "c4" and e["author"] in ROLES:
            if p.get("task_id") not in dispatch:
                dispatch.append(p.get("task_id"))
        elif e["kind"] == "model_call":
            uid = p.get("usage_id")
            if not uid or uid in events or p.get("event_seq", i) != i or p.get("role") != e["author"]:
                errors.append(loc + ".payload.usage_id/event_seq/role")
            positions[p.get("task_id")] += 1
            events[uid] = {**p, "event_seq": i, "call_index_in_task": positions[p.get("task_id")]}
    if m.get("strategy") == "round_robin" and slots != [ROLES[i % 5] for i in range(len(slots))]:
        errors.append("events.jsonl 固定轮询顺序 " + str(slots))
    if None in dispatch or len(dispatch) != len(set(dispatch)):
        errors.append("events.jsonl 派单 task_id")
    for i, row in enumerate(d["usage"], 1):
        uid = row.get("usage_id")
        loc = f"usage.jsonl:{i}"
        if not uid or uid in calls:
            errors.append(loc + ".usage_id 缺失或重复")
            continue
        if row.get("source") != "model":
            errors.append(loc + ".source 非模型请求")
            continue
        calls[uid] = row
        if uid not in events or events[uid] != row:
            errors.append(loc + ".usage_id 与 events.jsonl 不一致")
    for uid, row in events.items():
        if uid not in calls and row.get("source") == "model":
            errors.append(f"usage.jsonl 缺少 {uid}")
            calls[uid] = row
    result = dict(
        model_calls=len(calls),
        dispatches=len(dispatch),
        noops=noops,
        errors=0,
        request_ms=0,
        retries=0,
        elapsed_ms=None,
    )
    indices = {}
    coach_tasks = {e["payload"].get("task_id") for e in d["events"]
                   if e["kind"] == "decision" and e["author"] == "coach"}
    for uid, row in calls.items():
        loc = f"usage.jsonl[{uid}]"
        task = row.get("task_id")
        key = (task, row.get("call_index_in_task", row.get("attempt")))
        if not task or key in indices or not isinstance(key[1], int) or key[1] < 1:
            errors.append(loc + ".task_id/call_index_in_task")
        indices[key] = uid
        if m.get("phase") == "demo":
            errors.append(loc + ".source 演示批次含模型费用")
        if row.get("role") not in (*ROLES, "coach") or "error" not in row:
            errors.append(loc + ".role/error")
        if m.get("phase") != "fixture" and task not in dispatch and not (
            row.get("role") == "coach" and task in coach_tasks
        ):
            errors.append(loc + ".task_id 无有效派单")
        if row.get("error"):
            result["errors"] += 1
        ms = row.get("elapsed_ms")
        if type(ms) in (int, float) and ms >= 0:
            result["request_ms"] += ms
        else:
            errors.append(loc + ".elapsed_ms")
    for e in d["events"]:
        if e.get("kind") == "receipt":
            result["retries"] += e["payload"].get("retries", 0)
    for k in ("input_tokens", "output_tokens"):
        known = unknown = 0
        for uid, row in calls.items():
            n = row.get(k)
            if type(n) is int and n >= 0:
                known += n
            else:
                unknown += 1
                if k not in row or n is not None:
                    errors.append(f"usage.jsonl[{uid}].{k}")
        result[k] = dict(known=known, unknown_calls=unknown)
    for k in ("model_calls", "input_tokens", "output_tokens"):
        if result[k] != m.get(k):
            errors.append("manifest.json." + k + " 与复算不符")
    usage = d["summary"].get("usage", {})
    if usage and usage.get("calls") != len(calls):
        errors.append("summary.json.usage.calls")
    for key in ("input_tokens", "output_tokens"):
        if usage and not result[key]["unknown_calls"] and usage.get(key) != result[key]["known"]:
            errors.append("summary.json.usage." + key)
    try:
        duration = datetime.fromisoformat(m["ended_at"]) - datetime.fromisoformat(m["started_at"])
        if duration.total_seconds() < 0:
            raise ValueError
        result["elapsed_ms"] = round(duration.total_seconds() * 1000, 3)
    except (ValueError, KeyError, TypeError):
        errors.append("manifest.json.started_at/ended_at")
    if m.get("phase") in ("pilot", "formal"):
        state = d["artifacts"].get("created", {}).get("initial_state", {})
        if (
            not m.get("model")
            or state.get("execution_mode") != "model"
            or not calls
            or d["summary"].get("usage", {}).get("source") in ("fake", "demo")
        ):
            errors.append("manifest.json.model / artifacts.json.execution_mode 缺真实模型证据")
        for e in d["events"]:
            if e.get("kind") == "receipt" and e["author"] in ROLES:
                p = e["payload"]
                fixed_candidate = (
                    m.get("case_id") == "c1"
                    and isinstance(m.get("model"), dict)
                    and m["model"].get("c1_author") == "fixed_candidate"
                    and e["author"] == "author"
                    and p.get("action") == "draft"
                    and not p.get("usage_refs")
                )
                has_usage = any(
                    row.get("task_id") == p.get("task_id") and row.get("role") == e["author"]
                    for row in calls.values()
                )
                if (
                    p.get("payload", {}).get("source") in ("fake", "demo")
                    or any(str(u).startswith(("demo_", "fake_")) for u in p.get("usage_refs", []))
                    or not (has_usage or fixed_candidate)
                ):
                    errors.append(f"events.jsonl:{e['seq']} 专家缺真实用量")
    return result
