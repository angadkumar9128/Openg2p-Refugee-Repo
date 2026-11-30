import os

ROW_LIMIT = 5000
SECRET_KEY = os.environ.get("SUPERSET_SECRET_KEY", "change-me-in-env")

SQLALCHEMY_DATABASE_URI = (
    f"postgresql+psycopg2://"
    f"{os.environ.get('SUPERSET_DB_USER', 'supersetuser')}:"
    f"{os.environ.get('SUPERSET_DB_PASSWORD', '')}"
    f"@postgres:5432/{os.environ.get('SUPERSET_DB_NAME', 'supersetdb')}"
)

PREVENT_UNSAFE_DB_CONNECTIONS = False
ENABLE_PROXY_FIX = True
FEATURE_FLAGS = {
    "ENABLE_TEMPLATE_PROCESSING": True,
}
TALISMAN_ENABLED = False
WTF_CSRF_ENABLED = False
