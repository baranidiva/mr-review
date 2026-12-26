import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from helpers import make_settings  # noqa: E402


@pytest.fixture
def settings():
    return make_settings()
