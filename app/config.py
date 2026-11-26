import os
from datetime import timedelta
from typing import List, Optional, Type
from urllib.parse import urlparse

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

DEFAULT_PRODUCTION_BASE_URL = "https://fightacademy.vercel.app"
DEFAULT_DEV_BASE_URL = "http://127.0.0.1:5000"


def normalize_base_url(raw_url: Optional[str], require_https: bool = False) -> Optional[str]:
    """
    Normaliza e valida uma URL base confiável (esquema + host[:porta], sem barra final).
    Em produção (require_https=True), exige obrigatoriamente HTTPS e domínio válido.
    """
    if not raw_url or not isinstance(raw_url, str):
        return None

    cleaned = raw_url.strip().rstrip("/")
    if not cleaned:
        return None

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    netloc = (parsed.netloc or "").strip()

    if scheme not in ("http", "https") or not netloc or not parsed.hostname:
        if require_https:
            raise RuntimeError(
                "Configuração inválida para produção: APP_BASE_URL deve ser uma URL HTTPS absoluta válida "
                "(ex.: https://fightacademy.vercel.app)."
            )
        return None

    if require_https and scheme != "https":
        raise RuntimeError(
            "Configuração inválida para produção: APP_BASE_URL deve utilizar obrigatoriamente o esquema HTTPS."
        )

    return f"{scheme}://{netloc}"


def resolve_trusted_hosts(
    base_url: Optional[str],
    raw_trusted_hosts: Optional[str] = None,
) -> Optional[List[str]]:
    """
    Deriva a lista de TRUSTED_HOSTS a partir da URL canônica e de eventual
    variável de ambiente TRUSTED_HOSTS separada por vírgula.
    """
    hosts: List[str] = []

    if base_url:
        parsed = urlparse(base_url)
        if parsed.netloc:
            hosts.append(parsed.netloc.lower())

    if raw_trusted_hosts:
        for item in raw_trusted_hosts.split(","):
            candidate = item.strip().lower()
            if candidate and candidate not in hosts:
                hosts.append(candidate)

    return hosts or None

def is_production_mode() -> bool:
    """
    Identifica se o ambiente de execução atual é de produção através de:
    - VERCEL=1 (ambiente serverless da Vercel)
    - APP_ENV=production
    - FLASK_ENV=production
    """
    if os.getenv("VERCEL") in ("1", "true", "True"):
        return True
    if (os.getenv("APP_ENV") or "").strip().lower() == "production":
        return True
    if (os.getenv("FLASK_ENV") or "").strip().lower() == "production":
        return True
    return False

DEFAULT_DEV_SECRET_KEY = "fightacademy-secret-key-dev-change-in-production"
INVALID_PRODUCTION_SECRET_KEYS = frozenset({
    DEFAULT_DEV_SECRET_KEY,
    "altere-esta-chave-em-producao",
})
MIN_PRODUCTION_SECRET_KEY_LENGTH = 32

class Config:
    """Configurações base da aplicação."""
    SECRET_KEY = os.getenv("SECRET_KEY", DEFAULT_DEV_SECRET_KEY)
    DEBUG = False
    TESTING = False
    IS_PRODUCTION = False

    # Configurações de Sessão e Cookies
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "False").lower() in ("true", "1")

    # Configurações de Proteção CSRF (Flask-WTF)
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600
    WTF_CSRF_CHECK_DEFAULT = True
    WTF_CSRF_SECRET_KEY = SECRET_KEY

    # Configurações do PostgreSQL
    # Prioriza DATABASE_URL e utiliza POSTGRES_URL como alternativa
    DATABASE_URL = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or None

    # Parâmetros individuais para desenvolvimento local
    DB_HOST = os.getenv("DB_HOST", "localhost")
    DB_PORT = os.getenv("DB_PORT", "5432")
    DB_NAME = os.getenv("DB_NAME", "academia")
    DB_USER = os.getenv("DB_USER", "postgres")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "admin")

    # URL canônica e proteção contra manipulação de Host
    APP_BASE_URL = normalize_base_url(os.getenv("APP_BASE_URL")) or DEFAULT_DEV_BASE_URL
    PREFERRED_URL_SCHEME = "http"
    TRUSTED_HOSTS = None

    # Rate limiting best-effort em memória para recuperação de senha
    PASSWORD_RESET_RATE_LIMIT_ENABLED = True
    PASSWORD_RESET_RATE_LIMIT_MAX_REQUESTS = 5
    PASSWORD_RESET_RATE_LIMIT_EMAIL_MAX_REQUESTS = 3
    PASSWORD_RESET_RATE_LIMIT_WINDOW_SECONDS = 900

    # Configurações de envio de e-mail transacional (Brevo)
    BREVO_API_KEY = os.getenv("Email_Recuperacao") or None
    BREVO_SENDER_EMAIL = os.getenv("BREVO_SENDER_EMAIL") or None
    BREVO_SENDER_NAME = os.getenv("BREVO_SENDER_NAME") or None
    BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"
    BREVO_TIMEOUT_SECONDS = 10

class DevelopmentConfig(Config):
    """Configurações para ambiente de desenvolvimento."""
    DEBUG = True
    SESSION_COOKIE_SECURE = False
    IS_PRODUCTION = False
    TRUSTED_HOSTS = None

class ProductionConfig(Config):
    """Configurações para ambiente de produção (Vercel + Neon)."""
    DEBUG = False
    SECRET_KEY = os.getenv("SECRET_KEY") or None
    WTF_CSRF_SECRET_KEY = SECRET_KEY
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "True").lower() in ("true", "1")
    IS_PRODUCTION = True
    PREFERRED_URL_SCHEME = "https"
    APP_BASE_URL = normalize_base_url(
        os.getenv("APP_BASE_URL") or DEFAULT_PRODUCTION_BASE_URL,
        require_https=False,
    ) or DEFAULT_PRODUCTION_BASE_URL
    TRUSTED_HOSTS = resolve_trusted_hosts(APP_BASE_URL, os.getenv("TRUSTED_HOSTS"))

    @classmethod
    def resolve_base_url(cls) -> str:
        """
        Resolve dinamicamente a URL canônica de produção a partir de APP_BASE_URL,
        adotando https://fightacademy.vercel.app como padrão confiável e exigindo HTTPS.
        """
        raw = os.getenv("APP_BASE_URL")
        candidate = raw if (raw is not None and raw.strip()) else DEFAULT_PRODUCTION_BASE_URL
        resolved = normalize_base_url(candidate, require_https=True)
        if not resolved:
            raise RuntimeError(
                "Configuração inválida para produção: APP_BASE_URL deve ser uma URL HTTPS válida."
            )
        return resolved

    @classmethod
    def resolve_trusted_hosts(cls, base_url: Optional[str] = None) -> List[str]:
        """Resolve a lista de hosts confiáveis para produção a partir de APP_BASE_URL."""
        effective_base = base_url or cls.resolve_base_url()
        hosts = resolve_trusted_hosts(effective_base, os.getenv("TRUSTED_HOSTS"))
        if not hosts:
            raise RuntimeError(
                "Configuração inválida para produção: não foi possível determinar TRUSTED_HOSTS."
            )
        return hosts

    @classmethod
    def validate_secret_key(cls, secret_key: Optional[str] = None) -> str:
        """
        Valida a SECRET_KEY obrigatória em produção.
        Rejeita ausência, valor vazio, tamanho insuficiente (< 32 caracteres)
        ou uso de chaves padrão de desenvolvimento, sem expor o valor da chave.
        """
        raw_key = os.getenv("SECRET_KEY") if secret_key is None else secret_key
        key_str = raw_key.strip() if isinstance(raw_key, str) else ""

        if not key_str:
            raise RuntimeError(
                "Configuração inválida para produção: variável de ambiente SECRET_KEY não configurada ou vazia. "
                "Defina uma chave secreta forte e exclusiva antes de iniciar a aplicação em produção."
            )

        if key_str in INVALID_PRODUCTION_SECRET_KEYS:
            raise RuntimeError(
                "Configuração inválida para produção: SECRET_KEY utiliza chave padrão de desenvolvimento. "
                "É estritamente proibido utilizar fallback de desenvolvimento em ambiente de produção."
            )

        if len(key_str) < MIN_PRODUCTION_SECRET_KEY_LENGTH:
            raise RuntimeError(
                f"Configuração inválida para produção: SECRET_KEY deve possuir no mínimo "
                f"{MIN_PRODUCTION_SECRET_KEY_LENGTH} caracteres."
            )

        return key_str

    @classmethod
    def validate_production_config(cls):
        """
        Valida a presença de configurações essenciais de produção.
        A ausência de DATABASE_URL/POSTGRES_URL ou SECRET_KEY válida gera erro explícito.
        É estritamente proibido utilizar localhost ou fallback de desenvolvimento em produção.
        """
        db_url = cls.DATABASE_URL or os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")
        if not db_url:
            raise RuntimeError(
                "Configuração inválida para produção: DATABASE_URL ou POSTGRES_URL não configurada. "
                "É estritamente proibido utilizar localhost como fallback em ambiente de produção."
            )

        cls.validate_secret_key()

class TestingConfig(Config):
    """Configurações para execução de testes."""
    TESTING = True
    DEBUG = True
    SESSION_COOKIE_SECURE = False
    WTF_CSRF_ENABLED = True
    IS_PRODUCTION = False
    APP_BASE_URL = "http://localhost"
    PREFERRED_URL_SCHEME = "http"
    TRUSTED_HOSTS = None
    PASSWORD_RESET_RATE_LIMIT_ENABLED = False
    BREVO_API_KEY = None
    BREVO_SENDER_EMAIL = None
    BREVO_SENDER_NAME = "FightAcademy"

def get_config_class() -> Type[Config]:
    """
    Identifica dinamicamente a classe de configuração baseada no ambiente.
    Considera VERCEL=1 ou APP_ENV=production ou FLASK_ENV=production para produção.
    """
    if os.getenv("FLASK_ENV") == "testing" or os.getenv("TESTING") in ("1", "true", "True"):
        return TestingConfig

    if is_production_mode():
        return ProductionConfig

    return DevelopmentConfig
