# src/auth.py
from functools import wraps
from typing import Union, Tuple, Callable
from events import WebSocketEvent
from flask import request, jsonify
import jwt
import logging
import os
from datetime import datetime, timedelta, timezone
from models import User, db

logger = logging.getLogger('eddy_logger')

class Auth:
    SECRET_KEY = os.getenv('EDDY_SECRET_KEY')

    @staticmethod
    def require_secret() -> str:
        if not Auth.SECRET_KEY:
            raise RuntimeError("EDDY_SECRET_KEY is not set, see backend/.env.example")
        if len(Auth.SECRET_KEY) < 32:
            logger.warning("EDDY_SECRET_KEY is shorter than 32 characters, use a long random value")
        return Auth.SECRET_KEY

    @staticmethod
    def generate_token(user_id: str, is_admin: bool) -> str:
        payload = {
            'user_id': user_id,
            'is_admin': is_admin,
            'exp': datetime.now(timezone.utc) + timedelta(days=1)
        }
        return jwt.encode(payload, Auth.require_secret(), algorithm='HS256')

    @staticmethod
    def decode_token(token: str) -> Union[Tuple[dict, None], Tuple[None, str]]:
        try:
            payload = jwt.decode(token, Auth.require_secret(), algorithms=['HS256'],
                                 options={'require': ['exp', 'user_id']})
            return payload, None
        except jwt.ExpiredSignatureError:
            return None, 'Token has expired'
        except jwt.InvalidTokenError:
            return None, 'Invalid token'

    @staticmethod
    def authenticate(token: str) -> Union[Tuple[dict, User, None], Tuple[None, None, str]]:
        """Checks the token and that its user still exists."""
        payload, error = Auth.decode_token(token)
        if error:
            return None, None, error
        try:
            user = db.session.get(User, int(payload['user_id']))
        except (TypeError, ValueError):
            user = None
        if not user:
            return None, None, 'Invalid token'
        return payload, user, None

    @staticmethod
    def _bearer_token():
        parts = (request.headers.get('Authorization') or '').split()
        if len(parts) == 2 and parts[0].lower() == 'bearer':
            return parts[1]
        return None

    @staticmethod
    def _socket_decorator(emit_event: Callable, admin: bool):
        def decorator(f):
            @wraps(f)
            def decorated(*args, **kwargs):
                def refuse(message):
                    logger.warning(f"Socket authentication failed: {message}")
                    emit_event(WebSocketEvent('server_authentication_failed', {
                        'message': message
                    }))
                    return False

                token = request.args.get('token')
                if not token:
                    return refuse('Authentication token is missing')

                payload, user, error = Auth.authenticate(token)
                if error:
                    return refuse(error)

                # The database decides, so that revoked admin rights take effect at once
                if admin and not user.is_admin:
                    return refuse('User is not an admin')

                try:
                    return f(payload['user_id'], *args, **kwargs)
                except Exception:
                    logger.exception(f"Error in socket handler {f.__name__}")
                    db.session.rollback()
                    emit_event(WebSocketEvent('error', {'message': 'The request could not be processed'}))
                    return False

            return decorated
        return decorator

    @staticmethod
    def socket_auth_required(emit_event: Callable):
        return Auth._socket_decorator(emit_event, admin=False)

    @staticmethod
    def socket_admin_auth_required(emit_event: Callable):
        return Auth._socket_decorator(emit_event, admin=True)

    @staticmethod
    def rest_auth_required(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            token = Auth._bearer_token()
            if not token:
                return jsonify({'message': 'Missing or malformed authorization header'}), 401

            payload, _, error = Auth.authenticate(token)
            if error:
                return jsonify({'message': error}), 401

            return f(payload['user_id'], *args, **kwargs)
        return decorated_function

    @staticmethod
    def rest_admin_auth_required(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            token = Auth._bearer_token()
            if not token:
                return jsonify({'message': 'Missing or malformed authorization header'}), 401

            _, user, error = Auth.authenticate(token)
            if error:
                return jsonify({'message': error}), 401

            if not user.is_admin:
                return jsonify({'message': 'Admin access required'}), 403

            # User is admin, proceed with the original function
            return f(*args, **kwargs)
        return decorated_function
