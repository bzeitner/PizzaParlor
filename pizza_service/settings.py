import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = "local-development-only"
DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]
ROOT_URLCONF = "pizza_service.urls"
INSTALLED_APPS = ["django.contrib.contenttypes", "orders"]
MIDDLEWARE = ["django.middleware.common.CommonMiddleware", "orders.middleware.CorsMiddleware"]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 10},
        # A file, not the default in-memory DB, so the concurrency tests' threads get real connections.
        "TEST": {"NAME": BASE_DIR / "test_db.sqlite3"},
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True

# Origins allowed to call the API from a browser: the builder's local addresses by default.
BUILDER_ORIGINS = os.environ.get("BUILDER_ORIGINS", "http://localhost:8001,http://127.0.0.1:8001").split(",")
