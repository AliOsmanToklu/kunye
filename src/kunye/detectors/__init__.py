"""Detectors for Turkish personal data. Each one is pure: normalise, find, validate."""

from kunye.detectors import card, email, iban, phone, plate, tckn
from kunye.detectors._base import (
    Candidate,
    DataType,
    Detector,
    Strength,
    Validity,
    whole_value,
)

DETECTORS: tuple[Detector, ...] = (
    tckn.DETECTOR,
    iban.DETECTOR,
    phone.DETECTOR,
    email.DETECTOR,
    plate.DETECTOR,
    card.DETECTOR,
)

_BY_TYPE = {detector.id: detector for detector in DETECTORS}


def get(data_type: DataType) -> Detector:
    return _BY_TYPE[data_type]


__all__ = [
    "DETECTORS",
    "Candidate",
    "DataType",
    "Detector",
    "Strength",
    "Validity",
    "get",
    "whole_value",
]
