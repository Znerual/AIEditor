import os


def _cors_origins():
    value = os.getenv('EDDY_CORS_ORIGINS') or 'http://localhost:3000,http://127.0.0.1:3000'
    origins = [origin.strip().rstrip('/') for origin in value.split(',') if origin.strip()]
    if '*' in origins:
        raise ValueError('EDDY_CORS_ORIGINS must list explicit origins: "*" cannot be combined with credentials')
    return origins


class Config:
    DEBUG = False
    SHOW_EMIT_SUCCESS = False
    # Comma separated list in EDDY_CORS_ORIGINS; defaults to the React development server
    CORS_ORIGINS = _cors_origins()
    # e.g. postgresql://postgres:<password>@localhost:5432/eddy_db
    SQLALCHEMY_DATABASE_URI = os.getenv('EDDY_DATABASE_URL')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TMP_PATH = '/tmp'
    TITLE_DOCUMENT_LENGTH_THRESHOLD = 128
