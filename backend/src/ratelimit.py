"""Request limits for login, registration and the calls that cost money at the language model.

Counters live in the memory of the server process: each process counts on its own
and a restart forgets them.
"""
import logging
import math
import time
from functools import wraps

from flask import jsonify, request
from limits import parse
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter

from config import Config

logger = logging.getLogger('eddy_logger')

MESSAGE = 'Too many requests, please try again later'

_storage = MemoryStorage()
_limiter = MovingWindowRateLimiter(_storage)


def reset():
    _storage.reset()


def allow(scope, key) -> bool:
    """Counts one request of this key and says whether it is within the limit of the scope."""
    if not Config.RATE_LIMIT_ENABLED or _limiter.hit(parse(Config.RATE_LIMITS[scope]), scope, str(key)):
        return True
    logger.warning(f"Rate limit '{scope}' exceeded")
    return False


def _refusal(scope, key):
    reset_time = _limiter.get_window_stats(parse(Config.RATE_LIMITS[scope]), scope, str(key)).reset_time
    response = jsonify({'message': MESSAGE, 'error': MESSAGE})
    response.headers['Retry-After'] = str(max(1, math.ceil(reset_time - time.time())))
    return response, 429


def limit_by_address(scope):
    """For routes without a login. Behind a proxy, set EDDY_TRUSTED_PROXIES."""
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if not allow(scope, request.remote_addr):
                return _refusal(scope, request.remote_addr)
            return f(*args, **kwargs)
        return decorated
    return decorator


def limit_by_user(scope):
    """Goes below Auth.rest_auth_required, which passes the user id."""
    def decorator(f):
        @wraps(f)
        def decorated(user_id, *args, **kwargs):
            if not allow(scope, user_id):
                return _refusal(scope, user_id)
            return f(user_id, *args, **kwargs)
        return decorated
    return decorator
