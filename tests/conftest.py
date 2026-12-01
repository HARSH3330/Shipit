import pytest

from shipit.runner import FakeRunner


@pytest.fixture
def fake_runner() -> FakeRunner:
    return FakeRunner()
