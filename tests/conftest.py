import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["LLM_PROVIDER"] = "stub"   # the tests never call a paid AI service
os.environ.setdefault("XDG_CONFIG_HOME", str(ROOT / ".pytest_cache" / "cfg"))
os.environ.setdefault("APPDATA", str(ROOT / ".pytest_cache" / "cfg"))
os.environ["PCE_LOG_DIR"] = str(ROOT / ".pytest_cache" / "logs")   # the tests never write into the real run log

SAMPLE_EXPORTS = ROOT / "sample_data" / "exports"
SAMPLE_COMPANY = ROOT / "sample_data" / "company_files"


@pytest.fixture(scope="session")
def ds():
    from pce import pipeline
    return pipeline.load(SAMPLE_EXPORTS, SAMPLE_COMPANY)


@pytest.fixture()
def cfg(tmp_path):
    from pce import config
    c = config.load()
    c["LLM_PROVIDER"] = "stub"
    return c
