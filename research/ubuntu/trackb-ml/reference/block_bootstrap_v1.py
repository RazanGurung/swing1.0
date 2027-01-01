import random

from collections import defaultdict
from statistics import mean

DAY_MS = 86400000


def percentile(values, p):

    ordered = sorted(values)

    index = p * (len(ordered)-1)

    low = int(index)
    high = min(low+1, len(ordered)-1)

    fraction = index-low

    return (
        ordered[low]
        + fraction*(ordered[high]-ordered[low])
    )


def compare(
    observations,
    block_days=14,
    repetitions=2000,
    seed=42
):

    if not observations:
        raise ValueError("Missing observations")

    block_ms = block_days * DAY_MS

    blocks = defaultdict(lambda: [0, 0.0, 0, 0.0])

    event_returns = []
    baseline_returns = []

    for item in observations:

        block = item["time_ms"] // block_ms
        value = item["return_pct"]

        if item["triggered"]:

            blocks[block][0] += 1
            blocks[block][1] += value
            event_returns.append(value)

        else:

            blocks[block][2] += 1
            blocks[block][3] += value
            baseline_returns.append(value)

    if not event_returns or not baseline_returns:
        raise ValueError("Missing comparison group")

    first = min(blocks)
    last = max(blocks)

    population = [
        blocks.get(i, [0, 0.0, 0, 0.0])
        for i in range(first, last+1)
    ]

    rng = random.Random(seed)

    estimates = []

    if len(population) >= 2:

        for _ in range(repetitions):

            en = bn = 0
            es = bs = 0.0

            for _ in population:

                block = rng.choice(population)

                en += block[0]
                es += block[1]

                bn += block[2]
                bs += block[3]

            if en and bn:
                estimates.append(es/en-bs/bn)

    wins = [r for r in event_returns if r > 0]
    losses = [r for r in event_returns if r < 0]

    event_blocks = sum(b[0] > 0 for b in population)

    interval = None

    if estimates:
        interval = [
            percentile(estimates, 0.025),
            percentile(estimates, 0.975)
        ]

    return {
        "event_n": len(event_returns),
        "baseline_n": len(baseline_returns),
        "event_mean_pct": mean(event_returns),
        "baseline_mean_pct": mean(baseline_returns),
        "mean_difference_pp": (
            mean(event_returns)-mean(baseline_returns)
        ),
        "event_average_positive_pct": (
            mean(wins) if wins else None
        ),
        "event_average_negative_pct": (
            mean(losses) if losses else None
        ),
        "block_days": block_days,
        "total_blocks": len(population),
        "event_blocks": event_blocks,
        "bootstrap_repetitions": repetitions,
        "successful_resamples": len(estimates),
        "exploratory_95pct_interval_pp": interval,
        "review_required": True
    }
