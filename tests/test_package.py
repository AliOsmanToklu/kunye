import re

from hypothesis import settings

import kunye


def test_version_is_pep440_dev_release() -> None:
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(\.dev[0-9]+)?", kunye.__version__)


def test_hypothesis_never_writes_examples_to_disk() -> None:
    assert settings().database is None
