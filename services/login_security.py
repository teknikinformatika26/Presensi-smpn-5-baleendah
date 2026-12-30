import hashlib
import hmac
from datetime import datetime, timedelta, timezone

from flask import current_app
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _key_hash(kind, value):
    secret = current_app.config["SECRET_KEY"].encode("utf-8")
    message = f"{kind}:{value}".encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def attempt_keys(normalized_username, remote_addr):
    return [
        ("account", _key_hash("account", normalized_username)),
        ("ip", _key_hash("ip", remote_addr or "unknown")),
    ]


def active_lock(db, keys, now=None):
    now = now or utc_now()
    latest = None
    for kind, key in keys:
        record = db.login_attempts.find_one({"_id": key})
        locked_until = record.get("locked_until") if record else None
        if locked_until and locked_until > now:
            if latest is None or locked_until > latest:
                latest = locked_until
        elif locked_until:
            db.login_attempts.update_one(
                {"_id": key, "locked_until": locked_until},
                {"$set": {"failed_attempts": 0}, "$unset": {"locked_until": ""}},
            )
    return latest


def record_failure(db, keys, now=None):
    now = now or utc_now()
    threshold = current_app.config["LOGIN_MAX_FAILURES"]
    lock_duration = current_app.config["LOGIN_LOCK_SECONDS"]
    failure_window = current_app.config["LOGIN_FAILURE_WINDOW_SECONDS"]
    window_start = now - timedelta(seconds=failure_window)
    locked_until = None
    failure_count = 0

    for kind, key in keys:
        while True:
            is_locked = {
                "$gt": [
                    {"$ifNull": ["$locked_until", datetime.min]},
                    now,
                ]
            }
            failure_window_expired = {
                "$and": [
                    {
                        "$ne": [
                            {"$ifNull": ["$last_failed_at", None]},
                            None,
                        ]
                    },
                    {"$lt": ["$last_failed_at", window_start]},
                ]
            }
            next_count = {
                "$cond": [
                    is_locked,
                    {"$ifNull": ["$failed_attempts", 0]},
                    {
                        "$cond": [
                            failure_window_expired,
                            1,
                            {
                                "$add": [
                                    {"$ifNull": ["$failed_attempts", 0]},
                                    1,
                                ]
                            },
                        ]
                    },
                ]
            }
            lock_until = {
                "$cond": [
                    is_locked,
                    "$locked_until",
                    {
                        "$cond": [
                            {"$gte": [next_count, threshold]},
                            now + timedelta(seconds=lock_duration),
                            None,
                        ]
                    },
                ]
            }
            try:
                record = db.login_attempts.find_one_and_update(
                    {"_id": key},
                    [
                        {
                            "$set": {
                                "failed_attempts": next_count,
                                "last_failed_at": {
                                    "$cond": [is_locked, "$last_failed_at", now]
                                },
                                "locked_until": lock_until,
                                "kind": kind,
                                "created_at": {
                                    "$ifNull": ["$created_at", now]
                                },
                            }
                        }
                    ],
                    upsert=True,
                    return_document=ReturnDocument.AFTER,
                )
            except DuplicateKeyError:
                continue

            failure_count = max(failure_count, record["failed_attempts"])
            record_lock = record.get("locked_until")
            if record_lock:
                locked_until = max(locked_until, record_lock) if locked_until else record_lock
            break

    return failure_count, locked_until


def record_success(db, keys, now=None):
    now = now or utc_now()
    for _kind, key in keys:
        db.login_attempts.update_one(
            {"_id": key},
            {
                "$set": {"failed_attempts": 0, "last_success_at": now},
                "$unset": {"locked_until": ""},
            },
        )
