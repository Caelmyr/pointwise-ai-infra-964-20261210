"""Calibration probe input and sealed evidence API."""
from .bench import Bench, coverage, reopen, rig_intervals, sample_estimate, seal
from .diagnose import (MIN_VALID_GROUPS, MOVEMENT_BAND, INCONCLUSIVE, VERIFIED, VIOLATION,
                       analyze_pair, diagnose_companions)
from .record import fold_runs, ingest
