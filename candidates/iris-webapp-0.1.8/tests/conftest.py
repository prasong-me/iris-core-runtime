import os

# Isolated test credentials; production must provide its own environment secrets.
os.environ.setdefault("IRIS_AUTH_PASSWORD", "test-password-123")
os.environ.setdefault("IRIS_AUTH_SECRET", "test-secret-material-at-least-32-bytes-long")
os.environ.setdefault("IRIS_COOKIE_SECURE", "0")

os.environ.setdefault("IRIS_ADMIN_PERMISSIONS", "execute")
