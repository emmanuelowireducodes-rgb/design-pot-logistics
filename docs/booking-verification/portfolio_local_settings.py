"""Disposable development settings for this locally executed verification only."""

import os
from pathlib import Path

from config.settings import *  # noqa: F403,F401

sandbox = Path(os.environ["DPOT_PORTFOLIO_TMP"]).resolve()
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": sandbox / "unopened.sqlite3",
        "TEST": {"NAME": sandbox / "test.sqlite3"},
    }
}
STATIC_ROOT = sandbox / "staticfiles"
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
}
# Explicitly do not enable mail or outbound push for this run.
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
WEB_PUSH_ENABLED = False
