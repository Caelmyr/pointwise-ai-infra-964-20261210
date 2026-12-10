"""Exact descriptive summaries of the replay instrumentation."""
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction

from ..vectors import DIMENSIONS, mass


def rational(numerator, denominator):
    return str(Fraction(numerator, denominator)) if denominator else None


@dataclass
class Series:
    counts: Counter = field(default_factory=Counter)
    weight: int = 0
    total: int = 0
    squared: int = 0
    absolute: int = 0

    def add(self, number):
        self.counts[number] += 1
        self.weight += 1
        self.total += number
        self.squared += number**2
        self.absolute += abs(number)

    def quantile(self, percent):
        if not self.weight:
            return None
        remaining = (self.weight * percent + 99) // 100
        for value, counter in sorted(self.counts.items()):
            remaining -= counter
            if remaining <= 0:
                return value
        raise RuntimeError("histogram count mismatch")

    def render(self):
        size = self.weight
        return {"n": size, "sum": self.total, "mean": rational(self.total, size),
                "variance": rational(size*self.squared-self.total*self.total, size*size),
                "mae": rational(self.absolute, size), "p50": self.quantile(50), "p95": self.quantile(95),
                "max_abs": max(map(abs, self.counts), default=None),
                "histogram": {str(k): v for k, v in sorted(self.counts.items())}}


class Measurements:
    def __init__(self):
        self.axes = [Series() for _ in range(DIMENSIONS)]
        self.vector_error = Series()
        self.total_mass = Series()
        self.winner_agrees = 0

    def add(self, trial):
        for series, coordinate in zip(self.axes, trial.error):
            series.add(coordinate)
        self.vector_error.add(mass(trial.error))
        self.total_mass.add(mass(trial.observed))
        reference = biggest(trial.reference)
        if reference == biggest(trial.observed):
            self.winner_agrees += 1

    def render(self):
        count = self.vector_error.weight
        return {"rows": count, "axes": [axis.render() for axis in self.axes],
                "error_l1": self.vector_error.render(), "mass_l1": self.total_mass.render(),
                "largest_coordinate_agrees": self.winner_agrees}


def biggest(values):
    return max(range(len(values)), key=values.__getitem__)


def check_band(summary, maximum):
    width = summary["error_l1"]["max_abs"]
    if width is None:
        return "insufficient"
    return "review" if width > maximum else "within-control-band"


def support_counts(histogram, threshold):
    up = down = equal = 0
    upper = lower = 0
    for key, weight in histogram.items():
        coordinate = int(key)
        if coordinate == 0:
            equal += weight
        elif coordinate > 0:
            up += weight
            if coordinate > threshold:
                upper += weight
        else:
            down += weight
            if coordinate < -threshold:
                lower += weight
    return {"positive": up, "negative": down, "equal": equal,
            "above_tolerance": upper, "below_tolerance": lower}
