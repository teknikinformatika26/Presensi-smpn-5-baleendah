from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app


def school_now():
    timezone = ZoneInfo(current_app.config.get("SCHOOL_TIMEZONE", "Asia/Jakarta"))
    return datetime.now(timezone)
