import os

import pytest
from hypothesis import settings

# Hypothesis keeps failing examples in a local database by default. Generated identity
# numbers and IBANs are valid by construction, so they must never be written to disk.
settings.register_profile("kunye", database=None, deadline=None)
settings.load_profile("kunye")


@pytest.fixture(autouse=True)
def no_aws(monkeypatch: pytest.MonkeyPatch) -> None:
    """No credentials, profile or instance role, in every test: a ``credential_process``
    or SSO refresh in the user's AWS config would run outside pytest-socket's reach."""
    for name in list(os.environ):
        if name.startswith("AWS_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("AWS_CONFIG_FILE", os.devnull)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", os.devnull)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
