"""Companion-swap diagnosis over sealed replay evidence.

The frozen dashboard aggregates coordinate errors over every observation and can
look identical for two windows even when one device swapped its companion
batch inside every locked replay group.  This module reconstructs the only
comparison the replay protocol allows:

* same device (``rig``), same locked replay group (``run``) and same anchor
  fact (``anchor``);
* model, normalized reference, anchor slot and block width stay fixed;
* the two paired observations must carry two distinct companion entries;
* the movement caused by the companion change is the L1 distance between the
  two anchor output vectors -- the sum of the four per-coordinate absolute
  differences (every normalized vector has 100 cells of absolute mass).

A control whose movement is strictly greater than the operator band (default
2 cells) is a real exceedance.  The evidence only supports a verdict once at
least ``min_groups`` distinct ``(rig, run)`` groups contribute valid controls;
otherwise the verdict is ``inconclusive`` and suspected findings are still
retained for review.  The judgment is derived from record contents only: the
frozen window/bench name never participates.
"""
from collections import defaultdict

from ..vectors import number
from .bench import Bench
from .record import Trial

MOVEMENT_BAND = 2
MIN_VALID_GROUPS = 3

VERIFIED = "verified"
VIOLATION = "violation"
INCONCLUSIVE = "inconclusive"

VERDICT_TEXT = {
    VERIFIED: "核验完成：有效换陪跑对照均未超过移动带",
    VIOLATION: "出现违规：至少 3 个有效重放组中存在移动量超过 2 格的对照",
    INCONCLUSIVE: "无法下结论：有效重放组不足 3 组或对照条件不完整",
}

# Fixed-condition checks are reported in this order; every problem is kept.
CONDITION_CHECKS = (
    ("model", "model_mismatch"),
    ("width", "width_mismatch"),
    ("slot", "anchor_position_shift"),
    ("reference", "reference_mismatch"),
)


def _axis_shifts(delta):
    return [{"axis": axis, "delta": change, "moved": abs(change)}
            for axis, change in enumerate(delta) if change != 0]


def _present(trial):
    return {"side": trial.side, "peer": trial.peer, "observed": list(trial.observed),
            "reference": list(trial.reference)}


def analyze_pair(bench, rig, run, anchor, sides, threshold):
    """Analyze one (rig, run, anchor) cluster keyed by side."""
    base = {"rig": rig, "run": run, "anchor": anchor, "threshold": threshold}
    if set(sides) != {0, 1}:
        missing = [side for side in (0, 1) if side not in sides]
        present = [_present(sides[side]) for side in sorted(sides)]
        return {**base, "valid": False, "reason": "missing_side", "problems": ["missing_side"],
                "missing_sides": missing, "present": present}

    first, second = sides[0], sides[1]
    problems = []
    if first.model != second.model or first.model != bench.model:
        problems.append("model_mismatch")
    if first.width != second.width or first.width != bench.width:
        problems.append("width_mismatch")
    if first.slot != second.slot:
        problems.append("anchor_position_shift")
    if first.reference != second.reference:
        problems.append("reference_mismatch")
    if first.peer == second.peer:
        problems.append("companion_not_changed")

    if problems:
        return {**base, "valid": False, "reason": problems[0], "problems": problems,
                "side_0": _present(first), "side_1": _present(second)}

    delta = tuple(seen - base_ref for seen, base_ref in
                  zip(second.observed, first.observed))
    movement_by_axis = tuple(abs(change) for change in delta)
    movement = sum(movement_by_axis)
    return {
        **base,
        "valid": True,
        "reason": None,
        "slot": first.slot,
        "width": first.width,
        "model": first.model,
        "reference": list(first.reference),
        "side_0": _present(first),
        "side_1": _present(second),
        "peer_from": first.peer,
        "peer_to": second.peer,
        "direction": "observed[side=1] - observed[side=0]",
        "delta": list(delta),
        "movement_by_axis": list(movement_by_axis),
        "movement": movement,
        "axis_shifts": _axis_shifts(delta),
        "exceeds": movement > threshold,
    }


def _rollup_device(rig, groups, min_groups):
    valid_groups = [group for group in groups if group["valid_controls"] > 0]
    exceeded_runs = sorted(group["run"] for group in groups if group["status"] == "exceeded")
    if exceeded_runs and len(valid_groups) >= min_groups:
        verdict = VIOLATION
        reason = f"{len(exceeded_runs)} 个重放组存在超带对照，有效组 {len(valid_groups)} >= {min_groups}"
    elif not exceeded_runs and len(valid_groups) >= min_groups:
        verdict = VERIFIED
        reason = f"{len(valid_groups)} 个有效重放组全部在带内"
    elif exceeded_runs:
        verdict = INCONCLUSIVE
        reason = (f"发现 {len(exceeded_runs)} 个超带组，但有效重放组只有 {len(valid_groups)} 个，"
                  f"少于要求的 {min_groups} 组")
    else:
        verdict = INCONCLUSIVE
        reason = f"有效重放组只有 {len(valid_groups)} 个，少于要求的 {min_groups} 组"
    return {"rig": rig, "verdict": verdict, "verdict_text": VERDICT_TEXT[verdict],
            "valid_groups": len(valid_groups), "groups_seen": len(groups),
            "exceeded_runs": exceeded_runs, "reason": reason, "groups": groups}


def diagnose_companions(bench, trials, threshold=MOVEMENT_BAND, min_groups=MIN_VALID_GROUPS):
    """Return the full companion-swap diagnosis report for sealed trials."""
    threshold = number(threshold, "companion movement band", 0, 200)
    min_groups = number(min_groups, "minimum valid replay groups", 1, 4096)
    if not isinstance(bench, Bench):
        raise TypeError("diagnose_companions needs a decoded Bench")

    clusters = defaultdict(dict)
    for trial in trials:
        if not isinstance(trial, Trial):
            raise TypeError("diagnose_companions needs Trial records")
        clusters[(trial.rig, trial.run, trial.anchor)].setdefault(trial.side, trial)

    pair_records = []
    for (rig, run, anchor), sides in sorted(clusters.items()):
        pair_records.append(analyze_pair(bench, rig, run, anchor, sides, threshold))

    by_group = defaultdict(list)
    for record in pair_records:
        by_group[(record["rig"], record["run"])].append(record)

    devices = []
    total_valid_controls = 0
    total_exceeding = 0
    total_excluded = 0
    total_valid_groups = 0
    total_exceeding_groups = 0
    findings = []
    excluded = []

    for rig in sorted({rig for rig, _ in by_group}):
        groups = []
        for (group_rig, run), records in sorted(by_group.items()):
            if group_rig != rig:
                continue
            valid = [record for record in records if record["valid"]]
            exceeding = [record for record in valid if record["exceeds"]]
            for record in records:
                if not record["valid"]:
                    excluded.append(record)
            group = {
                "rig": rig,
                "run": run,
                "status": "exceeded" if exceeding else ("within-band" if valid else "incomplete"),
                "controls": len(records),
                "valid_controls": len(valid),
                "exceeding_controls": len(exceeding),
                "movement_max": max((record["movement"] for record in valid), default=0),
                "records": records,
            }
            groups.append(group)
            total_valid_controls += len(valid)
            total_exceeding += len(exceeding)
            total_excluded += len(records) - len(valid)
            if valid:
                total_valid_groups += 1
            if exceeding:
                total_exceeding_groups += 1
            findings.extend(exceeding)
        devices.append(_rollup_device(rig, groups, min_groups))

    if any(device["verdict"] == VIOLATION for device in devices):
        verdict = VIOLATION
    elif devices and all(device["verdict"] == VERIFIED for device in devices):
        verdict = VERIFIED
    else:
        verdict = INCONCLUSIVE

    return {
        "schema": "rowlens.companion-diagnosis/v1",
        "bench": bench.name,
        "model": bench.model,
        "source": bench.source,
        "threshold": threshold,
        "min_valid_groups": min_groups,
        "verdict": verdict,
        "verdict_text": VERDICT_TEXT[verdict],
        "rule": ("Pair the two side observations of one (rig,run,anchor) fact with identical "
                 "model/reference/slot/width and distinct peers; movement=sum_i|obs_side1_i-"
                 "obs_side0_i|; a control exceeds when movement>threshold; confirmation needs at "
                 "least min_groups valid (rig,run) groups."),
        "summary": {
            "devices": len(devices),
            "replay_groups": len(by_group),
            "valid_groups": total_valid_groups,
            "exceeding_groups": total_exceeding_groups,
            "pair_controls": len(pair_records),
            "valid_controls": total_valid_controls,
            "exceeding_controls": total_exceeding,
            "excluded_controls": total_excluded,
            "max_movement": max((finding["movement"] for finding in findings), default=0),
        },
        "devices": devices,
        "findings": findings,
        "excluded": excluded,
    }
