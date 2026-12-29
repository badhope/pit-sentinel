"""误报漏报评估：基于现场标注样本计算混淆矩阵与告警质量指标。"""
from __future__ import annotations

from typing import Any


def _ratio(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def _block(tp: int, fp: int, fn: int, tn: int) -> dict[str, Any]:
    return {
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "metrics": {
            "precision": _ratio(tp, tp + fp),
            "recall": _ratio(tp, tp + fn),
            "f1": round(2 * tp / (2 * tp + fp + fn), 4) if (2 * tp + fp + fn) else None,
            "false_alarm_rate": _ratio(fp, fp + tn),
            "miss_rate": _ratio(fn, fn + tp),
            "accuracy": _ratio(tp + tn, tp + fp + fn + tn),
        },
    }


def summarize_evaluation(cases: list[dict[str, Any]]) -> dict[str, Any]:
    tp = fp = fn = tn = 0
    by_rule: dict[str, dict[str, int]] = {}
    for c in cases:
        pred = bool(c.get("predicted"))
        truth = bool(c.get("ground_truth"))
        if pred and truth:
            tp += 1
            bucket = "tp"
        elif pred and not truth:
            fp += 1
            bucket = "fp"
        elif not pred and truth:
            fn += 1
            bucket = "fn"
        else:
            tn += 1
            bucket = "tn"
        rule = str(c.get("rule") or "unknown")
        by_rule.setdefault(rule, {"tp": 0, "fp": 0, "fn": 0, "tn": 0})
        by_rule[rule][bucket] += 1
    total = tp + fp + fn + tn
    out = {"total": total, **_block(tp, fp, fn, tn), "by_rule": {}}
    for rule, counts in sorted(by_rule.items()):
        out["by_rule"][rule] = _block(counts["tp"], counts["fp"], counts["fn"], counts["tn"])
    return out
