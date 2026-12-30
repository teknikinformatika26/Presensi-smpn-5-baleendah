import os
from datetime import timedelta


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    ENFORCE_PASSWORD_CHANGE = True
    MONGODB_URI = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017/")
    MONGODB_DATABASE = os.getenv("MONGODB_DATABASE", "presensi_smpn5")
    COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").strip().lower() == "true"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SECURE = COOKIE_SECURE
    SESSION_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SECURE = COOKIE_SECURE
    REMEMBER_COOKIE_DURATION = timedelta(hours=8)
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    LOGIN_MAX_FAILURES = int(os.getenv("LOGIN_MAX_FAILURES", "5"))
    LOGIN_LOCK_SECONDS = max(120, int(os.getenv("LOGIN_LOCK_SECONDS", "120")))
    LOGIN_FAILURE_WINDOW_SECONDS = int(os.getenv("LOGIN_FAILURE_WINDOW_SECONDS", "900"))
    ATTENDANCE_EDIT_WINDOW_MINUTES = int(os.getenv("ATTENDANCE_EDIT_WINDOW_MINUTES", "30"))
    SCHOOL_TIMEZONE = os.getenv("SCHOOL_TIMEZONE", "Asia/Jakarta")
    WTF_CSRF_TIME_LIMIT = 28800
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", str(8 * 1024 * 1024)))
    PROXY_FIX_ENABLED = os.getenv("PROXY_FIX_ENABLED", "false").strip().lower() == "true"
    PROXY_FIX_X_FOR = int(os.getenv("PROXY_FIX_X_FOR", "1"))
    PROXY_FIX_X_PROTO = int(os.getenv("PROXY_FIX_X_PROTO", "1"))
    PROXY_FIX_X_HOST = int(os.getenv("PROXY_FIX_X_HOST", "0"))
    PROXY_FIX_X_PORT = int(os.getenv("PROXY_FIX_X_PORT", "0"))
    PROXY_FIX_X_PREFIX = int(os.getenv("PROXY_FIX_X_PREFIX", "0"))
    PROFILE_PHOTO_MAX_BYTES = int(
        os.getenv("PROFILE_PHOTO_MAX_BYTES", str(2 * 1024 * 1024))
    )
