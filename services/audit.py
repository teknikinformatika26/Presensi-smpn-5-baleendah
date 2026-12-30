from datetime import datetime, timezone


def log_event(db, event, username_key, ip_key, user_id=None, details=None):
    db.audit_logs.insert_one(
        {
            "event": event,
            "username_key": username_key,
            "ip_key": ip_key,
            "user_id": str(user_id) if user_id else None,
            "details": details or {},
            "created_at": datetime.now(timezone.utc).replace(tzinfo=None),
        }
    )
