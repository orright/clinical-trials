import os

import pytest

from app.core.config import get_settings
from app.ingestion.storage import get_storage_service


@pytest.fixture(autouse=True, scope="session")
def isolate_tests_from_cloud_env() -> None:
    """Enforce AGENTS.md test isolation: never hit real Tencent COS or cloud OCR/LLM APIs."""
    overrides = {
        "APP_ENV": "test",
        "STORAGE_PROVIDER": "s3",
        "COS_BUCKET": "",
        "COS_SECRET_ID": "",
        "COS_SECRET_KEY": "",
        "OCR_PROVIDER": "mock",
        "TEXTIN_APP_ID": "",
        "TEXTIN_SECRET_CODE": "",
        "VLM_API_KEY": "",
        "LLM_API_KEY": "",
    }
    for k, v in overrides.items():
        os.environ[k] = v
    get_settings.cache_clear()
    get_storage_service.cache_clear()
