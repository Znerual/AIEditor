import os

from limits import parse


def _cors_origins():
    value = os.getenv('EDDY_CORS_ORIGINS') or 'http://localhost:3000,http://127.0.0.1:3000'
    origins = [origin.strip().rstrip('/') for origin in value.split(',') if origin.strip()]
    if '*' in origins:
        raise ValueError('EDDY_CORS_ORIGINS must list explicit origins: "*" cannot be combined with credentials')
    return origins


def _rate_limits():
    """Each limit can be changed with EDDY_RATE_LIMIT_<NAME>, e.g. EDDY_RATE_LIMIT_LOGIN=5/minute."""
    defaults = {
        'login': '10/minute',        # per client address
        'register': '5/minute',      # per client address
        'llm': '20/minute',          # per user: chat, structure upload, content selection
        'suggestions': '60/minute',  # per user: autocompletion and title generation
        'search': '60/minute',       # per user: the search embeds every term
    }
    limits = {name: os.getenv(f'EDDY_RATE_LIMIT_{name.upper()}') or default for name, default in defaults.items()}
    for value in limits.values():
        parse(value)  # refuse to start with a limit that cannot be read
    return limits


class Config:
    DEBUG = False
    SHOW_EMIT_SUCCESS = False
    # Address of the development server (python app.py). 0.0.0.0 exposes it to the network.
    HOST = os.getenv('EDDY_HOST') or '127.0.0.1'
    # Comma separated list in EDDY_CORS_ORIGINS; defaults to the React development server
    CORS_ORIGINS = _cors_origins()
    # e.g. postgresql://postgres:<password>@localhost:5432/eddy_db
    SQLALCHEMY_DATABASE_URI = os.getenv('EDDY_DATABASE_URL')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TMP_PATH = '/tmp'
    RATE_LIMIT_ENABLED = (os.getenv('EDDY_RATE_LIMIT_ENABLED') or 'true').lower() not in ('false', '0', 'no')
    RATE_LIMITS = _rate_limits()
    # Number of reverse proxies in front of the server whose X-Forwarded-For entry is trusted
    TRUSTED_PROXIES = int(os.getenv('EDDY_TRUSTED_PROXIES') or 0)
    TITLE_DOCUMENT_LENGTH_THRESHOLD = 128
