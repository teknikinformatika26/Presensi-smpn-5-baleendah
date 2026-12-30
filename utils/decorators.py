from functools import wraps

from flask import abort, session
from flask_login import current_user


def require_role(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(401)
            if role not in current_user.roles or session.get("active_role") != role:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator
