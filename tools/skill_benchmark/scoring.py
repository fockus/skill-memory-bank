"""Solve-rate, cost and time summaries and run estimates for the skill benchmark."""

from __future__ import annotations

import statistics

ARMS = ("none", "baseline", "head")


def summarize(rows: list[dict]) -> list[dict]:
    """Per arm: solve rate, median cost and wall time, and the spread of solve rate across draws."""
    out = []
    for arm in sorted(
        {r["arm"] for r in rows}, key=lambda a: (a not in ARMS, ARMS.index(a) if a in ARMS else a)
    ):
        runs = [r for r in rows if r["arm"] == arm]
        draws = sorted({r["draw"] for r in runs})
        by_draw = [statistics.fmean(r["solved"] for r in runs if r["draw"] == d) for d in draws]

        out.append({
            "arm": arm,
            "tasks": len({r["task"] for r in runs}),
            "runs": len(runs),
            "solve_rate": statistics.fmean(r["solved"] for r in runs),
            "median_cost_usd": _median([r.get("cost_usd") for r in runs]),
            "median_wall_sec": _median([r.get("wall_sec") for r in runs]),
            "solve_rate_by_draw": by_draw,
            "draw_spread": max(by_draw) - min(by_draw),
        })  # fmt: skip
    return out


def _median(values: list) -> float | None:
    numbers = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return statistics.median(numbers) if numbers else None


def estimate(tasks: int, draws: int, arms: list[str], cost: dict, seconds: dict) -> dict:
    """Run count, cost and sequential hours from per-run medians ("none" vs "skill" arms)."""
    kinds = ["none" if a == "none" else "skill" for a in arms]
    per_task_cost = sum(cost[k] for k in kinds)
    per_task_sec = sum(seconds[k] for k in kinds)
    return {
        "runs": tasks * draws * len(arms),
        "cost_usd": round(tasks * draws * per_task_cost, 2),
        "sequential_hours": tasks * draws * per_task_sec / 3600,
    }
