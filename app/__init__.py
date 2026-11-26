import logging
import os
import re
from urllib.parse import urlparse
from flask import Flask, url_for, request, session, g, render_template_string, jsonify
from flask_wtf.csrf import CSRFProtect, CSRFError, generate_csrf
from werkzeug.routing import BuildError
from app.config import (
    DEFAULT_DEV_BASE_URL,
    DevelopmentConfig,
    ProductionConfig,
    TestingConfig,
    get_config_class,
    is_production_mode,
    normalize_base_url,
)
from app import db
from app.routes import register_routes

logger = logging.getLogger(__name__)
csrf = CSRFProtect()

_PASSWORD_RESET_PATH_RE = re.compile(r"^(/redefinir-senha/)([^/?#]+)(.*)$")


def _sanitize_log_path(path: str) -> str:
    """Mascara tokens presentes em rotas /redefinir-senha/<token> antes de registrar logs."""
    if not path:
        return ""
    return _PASSWORD_RESET_PATH_RE.sub(r"\1[REDACTED]\3", path)

_CSRF_ERROR_TEMPLATE = """{% extends "index.html" %}
{% block title %}Sessão expirada | FightAcademy{% endblock %}
{% block content %}
<div class="container" style="max-width: 640px; margin: 110px auto 64px; padding: 0 16px;">
    <section class="p-4 p-md-5 rounded-4" role="alert" aria-labelledby="csrf-erro-titulo"
        style="background-color: var(--color-surface, #121A2B); border: 1px solid var(--color-border, #2B3A55); color: var(--color-text, #F5F7FA); box-shadow: 0 16px 40px rgba(0, 0, 0, 0.4);">
        <p class="text-uppercase fw-bold mb-2" style="color: var(--color-primary-light, #78A9FF); font-size: 0.85rem; letter-spacing: 1px;">
            Verificação de segurança
        </p>
        <h1 id="csrf-erro-titulo" class="h3 fw-bold mb-3">Sessão ou formulário expirado</h1>
        <p class="mb-4" style="color: var(--color-text-muted, #A7B2C5); line-height: 1.6;">
            Por segurança, sua solicitação não pôde ser concluída porque a sessão ou o formulário expirou ou ficou desatualizado.
            Atualize a página anterior e tente novamente.
        </p>
        <div class="d-flex flex-wrap gap-3">
            <a href="{{ voltar_url }}" class="btn btn-accent">
                Voltar e tentar novamente
            </a>
            <a href="{{ url_for('main.home') }}" class="btn btn-outline-light">
                Ir para o Início
            </a>
        </div>
    </section>
</div>
{% endblock %}"""

def create_app(config_class=None):
    """
    Application Factory: cria e configura a instância da aplicação Flask.
    Seleciona dinamicamente a configuração apropriada:
    - ProductionConfig para Vercel (VERCEL=1), APP_ENV=production ou FLASK_ENV=production.
    - DevelopmentConfig para execução local padrão.
    - TestingConfig quando explicitamente informado ou em testes.
    """
    if config_class is None:
        config_class = get_config_class()

    # Valida configurações essenciais em ambiente de produção
    validated_prod_secret = None
    if isinstance(config_class, type) and issubclass(config_class, ProductionConfig):
        config_class.validate_production_config()
        validated_prod_secret = config_class.validate_secret_key()

    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static"
    )

    if isinstance(config_class, type):
        app.config.from_object(config_class)
    elif config_class:
        app.config.from_mapping(config_class)
    else:
        app.config.from_object(DevelopmentConfig)

    if validated_prod_secret is not None:
        app.config["SECRET_KEY"] = validated_prod_secret
        app.config["WTF_CSRF_SECRET_KEY"] = validated_prod_secret
    elif app.config.get("IS_PRODUCTION") or (is_production_mode() and not app.config.get("TESTING")):
        validated_secret = ProductionConfig.validate_secret_key(app.config.get("SECRET_KEY"))
        app.config["SECRET_KEY"] = validated_secret
        if not app.config.get("WTF_CSRF_SECRET_KEY") or (
            isinstance(config_class, dict)
            and "SECRET_KEY" in config_class
            and "WTF_CSRF_SECRET_KEY" not in config_class
        ):
            app.config["WTF_CSRF_SECRET_KEY"] = validated_secret

    # Garante sincronia entre WTF_CSRF_SECRET_KEY e SECRET_KEY em qualquer modo de inicialização
    if not app.config.get("WTF_CSRF_SECRET_KEY") or (
        isinstance(config_class, dict)
        and "SECRET_KEY" in config_class
        and "WTF_CSRF_SECRET_KEY" not in config_class
    ):
        app.config["WTF_CSRF_SECRET_KEY"] = app.config["SECRET_KEY"]

    # Resolve APP_BASE_URL, PREFERRED_URL_SCHEME e TRUSTED_HOSTS conforme ambiente
    if app.config.get("IS_PRODUCTION") or (is_production_mode() and not app.config.get("TESTING")):
        prod_base_url = ProductionConfig.resolve_base_url()
        app.config["APP_BASE_URL"] = prod_base_url
        app.config["PREFERRED_URL_SCHEME"] = "https"
        app.config["TRUSTED_HOSTS"] = ProductionConfig.resolve_trusted_hosts(prod_base_url)
    elif not app.config.get("TESTING"):
        env_base = normalize_base_url(os.getenv("APP_BASE_URL"))
        if env_base:
            app.config["APP_BASE_URL"] = env_base
        elif not app.config.get("APP_BASE_URL"):
            app.config["APP_BASE_URL"] = DEFAULT_DEV_BASE_URL

    # Suporte a cabeçalhos de proxy reverso (Vercel / HTTPS)
    if app.config.get("IS_PRODUCTION") or is_production_mode():
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    # Inicialização da proteção CSRF global (Flask-WTF)
    csrf.init_app(app)

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        """
        Trata falhas de validação CSRF de forma amigável e segura, mantendo HTTP 400
        sem expor detalhes internos, stack traces ou valores de tokens.
        """
        logger.warning(
            "Requisição rejeitada pela proteção CSRF (HTTP 400): method=%s path=%s endpoint=%s",
            request.method,
            _sanitize_log_path(request.path),
            request.endpoint,
        )

        # Garante token CSRF válido na sessão para renderização segura da navbar e próxima tentativa
        if "csrf_token" not in session:
            g.pop("csrf_token", None)
            generate_csrf()

        if (
            request.accept_mimetypes.best == "application/json"
            and request.accept_mimetypes["application/json"] > request.accept_mimetypes["text/html"]
        ):
            return jsonify({
                "erro": "Sessão ou formulário expirado. Atualize a página e tente novamente."
            }), 400

        voltar_url = url_for("main.home")
        if request.referrer:
            parsed = urlparse(request.referrer)
            if (
                parsed.netloc == request.host
                and parsed.path.startswith("/")
                and not parsed.path.startswith("//")
            ):
                voltar_url = parsed.path + (f"?{parsed.query}" if parsed.query else "")

        return render_template_string(_CSRF_ERROR_TEMPLATE, voltar_url=voltar_url), 400

    _NO_CACHE_ENDPOINTS = frozenset({
        "auth.login",
        "auth.logout",
        "auth.cadastro",
        "auth.solicitar_recuperacao",
        "auth.redefinir_senha",
        "main.aula_experimental",
        "enrollment.contratar",
        "enrollment.processar_contratacao",
        "enrollment.minha_matricula",
        "enrollment.cancelar_matricula",
        "student.painel",
        "student.perfil",
        "student.alterar_senha",
    })

    @app.before_request
    def ensure_csrf_session_token():
        """
        Garante a presença do token CSRF na sessão apenas para rotas de aplicação.
        Ignora arquivos estáticos e rotas inexistentes (404, ex.: /favicon.ico) para evitar
        condições de corrida e sobrescritas indevidas do cookie de sessão no navegador.
        Limpa eventual cache em g.csrf_token quando a sessão atual não possui csrf_token.
        """
        if request.endpoint is None or request.endpoint == "static":
            return
        if request.method in ("GET", "HEAD", "OPTIONS") and "csrf_token" not in session:
            g.pop("csrf_token", None)
            generate_csrf()

    @app.after_request
    def set_security_and_cache_headers(response):
        """
        Evita armazenamento em cache de páginas autenticadas, formulários com CSRF
        e qualquer resposta de aplicação que modifique o cookie de sessão.
        """
        if request.endpoint == "static":
            return response

        if (
            "user_id" in session
            or request.endpoint in _NO_CACHE_ENDPOINTS
            or session.modified
            or response.status_code == 400
        ):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, private"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"

        # Evita vazamento do token de redefinição via Referer para origens externas,
        # preservando o Referer same-origin exigido por WTF_CSRF_SSL_STRICT em HTTPS
        if request.endpoint == "auth.redefinir_senha":
            response.headers["Referrer-Policy"] = "same-origin"

        return response

    # Ciclo de vida e teardown do PostgreSQL
    db.init_app(app)

    # Registro de Blueprints
    register_routes(app)

    # Garante compatibilidade total para chamadas url_for em templates legados sem prefixo de blueprint
    @app.context_processor
    def inject_url_for():
        def smart_url_for(endpoint, **values):
            try:
                return url_for(endpoint, **values)
            except BuildError:
                for bp in ["main", "auth", "enrollment", "student"]:
                    try:
                        return url_for(f"{bp}.{endpoint}", **values)
                    except BuildError:
                        pass
                raise
        return dict(url_for=smart_url_for)

    # Injeta helper de status da matrícula para renderização inteligente e eficiente da navbar
    @app.context_processor
    def inject_navbar_context():
        def get_aluno_matricula_status():
            if not session.get("user_id") or session.get("user_tipo") != "aluno":
                return None
            if hasattr(g, "_navbar_matricula_status"):
                return g._navbar_matricula_status
            try:
                from app.repositories.user_repository import UserRepository
                from app.repositories.enrollment_repository import EnrollmentRepository
                aluno = UserRepository.find_aluno_by_user_id(session["user_id"])
                if aluno:
                    mat = EnrollmentRepository.find_current_by_aluno_id(aluno.id)
                    if mat and mat.status in ("ativa", "pendente"):
                        g._navbar_matricula_status = mat.status
                    else:
                        g._navbar_matricula_status = "sem_matricula"
                else:
                    g._navbar_matricula_status = "sem_matricula"
            except Exception:
                g._navbar_matricula_status = "sem_matricula"
            return g._navbar_matricula_status

        return dict(aluno_matricula_status=get_aluno_matricula_status)

    return app
