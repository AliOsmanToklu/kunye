"""Detectors for Turkish personal data. Each one is pure: normalise, find, validate."""

from kunye.detectors._base import (
    Candidate,
    DataType,
    Detector,
    Strength,
    Validity,
    whole_value,
)

__all__ = [
    "Candidate",
    "DataType",
    "Detector",
    "Strength",
    "Validity",
    "whole_value",
]
