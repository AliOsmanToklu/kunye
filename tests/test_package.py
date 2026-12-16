import re

from hypothesis import settings

import kunye


def test_version_is_pep440_release() -> None:
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(\.dev[0-9]+)?", kunye.__version__)


def test_phase_3_is_released_as_0_3_0() -> None:
    assert kunye.__version__ == "0.3.0"


def test_hypothesis_never_writes_examples_to_disk() -> None:
    assert settings().database is None
