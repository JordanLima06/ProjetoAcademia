import logging
from datetime import date
from flask import Blueprint, current_app, render_template, request, redirect, url_for, flash, session, g
from flask_wtf.csrf import generate_csrf
from app.config import DEFAULT_DEV_BASE_URL, DEFAULT_PRODUCTION_BASE_URL, normalize_base_url
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService
from app.services.academy_service import AcademyService
from app.services.email_service import EmailService
from app.services.enrollment_service import EnrollmentService
from app.utils.rate_limit import password_reset_limiter

logger = logging.getLogger(__name__)
auth_bp = Blueprint("auth", __name__)


def _is_safe_next_url(next_url: str) -> bool:
    """Valida redirecionamento relativo seguro para evitar Open Redirect."""
    return bool(
        next_url
        and next_url.startswith("/")
        and not next_url.startswith("//")
        and not next_url.startswith("/\\")
    )


def _extract_contratar_slug(next_url: str):
    """Extrai o slug do plano quando next_url aponta para /contratar/<slug>."""
    if not _is_safe_next_url(next_url):
        return None
    prefix = "/contratar/"
    if not next_url.startswith(prefix):
        return None
    slug = next_url[len(prefix):].split("?", 1)[0].strip("/")
    if not slug or "/" in slug:
        return None
    return slug


def _ensure_csrf_session_sync():
    """
    Garante que session['csrf_token'] exista e esteja sincronizado com g.csrf_token,
    marcando session.modified = True para emissão explícita do cookie de sessão.
    """
    if "csrf_token" not in session:
        g.pop("csrf_token", None)
    token = generate_csrf()
    if "csrf_token" in session:
        session.modified = True
    return token


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Autentica o usuário e inicia a sessão segura preservando fluxo de contratação pendente."""
    if request.method == "POST":
        email = request.form.get("email")
        senha = request.form.get("senha")
        next_url = (request.form.get("next") or request.args.get("next") or "").strip()

        sucesso, mensagem, usuario = AuthService.authenticate(email, senha)
        if sucesso and usuario:
            # Captura seleção de plano pendente antes de limpar a sessão anônima
            pending_plan_slug = session.get("pending_plan_slug")
            pending_plan_user_id = session.get("pending_plan_user_id")

            # Limpa dados anteriores da sessão no cookie antes de preencher as novas credenciais
            session.clear()
            session.permanent = True
            session["user_id"] = usuario.id
            session["user_nome"] = usuario.nome
            session["user_email"] = usuario.email
            session["user_tipo"] = usuario.tipo
            session["auth_fingerprint"] = AuthService.get_password_fingerprint(usuario.senha)
            g.pop("csrf_token", None)
            generate_csrf()

            flash(mensagem, "success")

            next_contratar_slug = _extract_contratar_slug(next_url)
            pertence_a_outro_usuario = (
                pending_plan_user_id is not None
                and pending_plan_user_id != usuario.id
                and next_contratar_slug == pending_plan_slug
            )
            if pertence_a_outro_usuario:
                next_url = ""
                next_contratar_slug = None

            if usuario.tipo == "aluno":
                candidate_slug = next_contratar_slug
                if not candidate_slug and pending_plan_slug and (
                    pending_plan_user_id is None or pending_plan_user_id == usuario.id
                ):
                    candidate_slug = pending_plan_slug

                if candidate_slug:
                    plano_valido = AcademyService.get_plan(candidate_slug)
                    if plano_valido and plano_valido.ativo:
                        aluno = UserRepository.find_aluno_by_user_id(usuario.id)
                        matricula_atual = (
                            EnrollmentService.obter_matricula_atual(aluno.id) if aluno else None
                        )
                        possui_vigente = bool(matricula_atual and matricula_atual.esta_vigente())
                        if possui_vigente:
                            return redirect(url_for("student.painel"))

                        session["pending_plan_slug"] = plano_valido.slug
                        session["pending_plan_user_id"] = usuario.id
                        return redirect(url_for("enrollment.contratar", plano_slug=plano_valido.slug))

            # Validação de segurança de redirecionamento (apenas caminhos relativos)
            if _is_safe_next_url(next_url):
                return redirect(next_url)
            return redirect(url_for("main.home"))

        flash(mensagem, "danger")
        _ensure_csrf_session_sync()
        safe_next = next_url if _is_safe_next_url(next_url) else ""
        return render_template("login.html", next_url=safe_next)

    # Garante sincronização explícita do token CSRF e emissão do cookie de sessão no GET /login
    _ensure_csrf_session_sync()

    next_url = (request.args.get("next") or "").strip()
    if not _is_safe_next_url(next_url):
        next_url = ""

    return render_template("login.html", next_url=next_url)


@auth_bp.route("/cadastro", methods=["GET", "POST"])
def cadastro():
    """Processa o cadastro de novos alunos no FightAcademy preservando o plano e validando modalidades compatíveis."""
    planos = AcademyService.list_plans()

    if request.method == "POST":
        raw_modalidades_enviadas = request.form.getlist("modalidade")
        modalidades_enviadas = [
            m.strip() for m in raw_modalidades_enviadas if m and m.strip()
        ]
        dados = {
            "nome": request.form.get("nome"),
            "email": request.form.get("email"),
            "telefone": request.form.get("telefone"),
            "data_nascimento": request.form.get("data_nascimento"),
            "senha": request.form.get("senha"),
            "confirmar": request.form.get("confirmar"),
            "plano": request.form.get("plano"),
            "modalidade": modalidades_enviadas[0] if modalidades_enviadas else "",
            "objetivo": request.form.get("objetivo")
        }

        plano_slug = (dados.get("plano") or "").strip()
        plano_valido = None
        modalidades_disponiveis = []

        if plano_slug:
            plano_valido, modalidades_disponiveis = AcademyService.list_active_modalities_by_plan_slug(plano_slug)
            if not plano_valido:
                flash("Plano selecionado não encontrado ou indisponível.", "danger")
                _ensure_csrf_session_sync()
                return render_template(
                    "cadastro.html",
                    planos=planos,
                    modalidades=[],
                    plano_inicial_valido=False,
                    dados=dados
                ), 400

            # Validação de segurança no backend: exige modalidade válida (e rejeita vazias/incompatíveis/inativas)
            mod_ok, mod_msg, modalidades_disponiveis = AcademyService.validate_modalities_for_plan(
                plano_valido.slug,
                raw_modalidades_enviadas
            )
            if not mod_ok:
                dados["modalidade"] = ""
                flash(mod_msg, "danger")
                _ensure_csrf_session_sync()
                return render_template(
                    "cadastro.html",
                    planos=planos,
                    modalidades=modalidades_disponiveis,
                    plano_inicial_valido=True,
                    dados=dados
                ), 400

        sucesso, mensagem, usuario, aluno = AuthService.register_aluno(dados)
        if sucesso:
            _ensure_csrf_session_sync()
            if plano_valido and plano_valido.ativo:
                session["pending_plan_slug"] = plano_valido.slug
                session["pending_plan_user_id"] = usuario.id
                session.modified = True
                flash(
                    f"Cadastro realizado com sucesso! Faça login para concluir a contratação do plano {plano_valido.nome}.",
                    "success"
                )
                return redirect(
                    url_for(
                        "auth.login",
                        next=url_for("enrollment.contratar", plano_slug=plano_valido.slug)
                    )
                )

            session.pop("pending_plan_slug", None)
            session.pop("pending_plan_user_id", None)
            session.modified = True
            flash(mensagem, "success")
            return redirect(url_for("auth.login"))

        flash(mensagem, "danger")
        _ensure_csrf_session_sync()
        return render_template(
            "cadastro.html",
            planos=planos,
            modalidades=modalidades_disponiveis,
            plano_inicial_valido=bool(plano_valido),
            dados=dados
        ), 400

    # Garante sincronização explícita do token CSRF e emissão do cookie de sessão no GET /cadastro
    _ensure_csrf_session_sync()
    plano_param = (request.args.get("plano") or "").strip()
    modalidade_param = (request.args.get("modalidade") or "").strip()
    plano_inicial = None
    modalidades_disponiveis = []

    if plano_param:
        plano_inicial, modalidades_disponiveis = AcademyService.list_active_modalities_by_plan_slug(plano_param)
        if plano_inicial and modalidade_param:
            slugs_permitidos = {m.slug for m in modalidades_disponiveis}
            if modalidade_param not in slugs_permitidos:
                modalidade_param = ""
    else:
        modalidade_param = ""

    return render_template(
        "cadastro.html",
        planos=planos,
        modalidades=modalidades_disponiveis,
        plano_inicial_valido=bool(plano_inicial),
        dados={"plano": plano_inicial.slug if plano_inicial else "", "modalidade": modalidade_param}
    )

@auth_bp.post("/logout")
def logout():
    """Encerra a sessão atual com limpeza completa via POST protegido por CSRF."""
    session.clear()
    g.pop("csrf_token", None)
    generate_csrf()
    flash("Você saiu da sua conta.", "info")
    return redirect(url_for("main.home"))

def _build_password_reset_link(token: str) -> str:
    """
    Constrói a URL canônica de redefinição de senha usando exclusivamente APP_BASE_URL.
    Nunca utiliza cabeçalhos Host ou X-Forwarded-Host enviados pela requisição.
    """
    is_prod = bool(current_app.config.get("IS_PRODUCTION"))
    base_url = normalize_base_url(
        current_app.config.get("APP_BASE_URL"),
        require_https=is_prod,
    )
    if not base_url:
        base_url = DEFAULT_PRODUCTION_BASE_URL if is_prod else DEFAULT_DEV_BASE_URL

    relative_path = url_for("auth.redefinir_senha", token=token, _external=False)
    return f"{base_url}{relative_path}"


def _check_password_reset_rate_limit(email_normalizado: str):
    """
    Aplica limitação de taxa best-effort em memória na rota POST /recuperar-senha,
    antes de qualquer consulta ao banco, evitando vazamento de existência de contas.

    Retorna (permitido: bool, motivo: str, retry_after: int).
    """
    if not current_app.config.get("PASSWORD_RESET_RATE_LIMIT_ENABLED", True):
        return True, "", 0

    window_seconds = int(current_app.config.get("PASSWORD_RESET_RATE_LIMIT_WINDOW_SECONDS", 900))
    ip_max = int(current_app.config.get("PASSWORD_RESET_RATE_LIMIT_MAX_REQUESTS", 5))
    email_max = int(current_app.config.get("PASSWORD_RESET_RATE_LIMIT_EMAIL_MAX_REQUESTS", 3))

    client_ip = (request.remote_addr or "unknown").strip()
    allowed_ip, retry_ip = password_reset_limiter.check_and_record(
        f"ip:{client_ip}",
        max_requests=ip_max,
        window_seconds=window_seconds,
    )
    if not allowed_ip:
        return False, "ip", retry_ip

    allowed_email, retry_email = password_reset_limiter.check_and_record(
        f"email:{email_normalizado}",
        max_requests=email_max,
        window_seconds=window_seconds,
    )
    if not allowed_email:
        return False, "email", retry_email

    return True, "", 0


@auth_bp.route("/recuperar-senha", methods=["POST"])
def solicitar_recuperacao():
    """
    Processa a solicitação de recuperação de senha e realiza o envio real
    via API transacional da Brevo quando configurada.
    Garante resposta estritamente idêntica (anti-enumeração) para todos os
    cenários quando o serviço está configurado e nunca registra tokens,
    links completos ou chaves de API nos logs.
    """
    email = (request.form.get("email") or "").strip()
    if not email:
        flash("Informe seu e-mail.", "warning")
        return redirect(url_for("auth.login"))

    email_normalizado = email.lower()

    permitido, motivo_limite, retry_after = _check_password_reset_rate_limit(email_normalizado)
    if not permitido:
        logger.warning(
            "Evento de recuperação de senha: limite de solicitações excedido (escopo=%s, retry_after=%ss).",
            motivo_limite,
            retry_after,
        )
        flash(
            "Muitas solicitações de recuperação de senha em um curto período. "
            "Aguarde alguns minutos e tente novamente.",
            "warning",
        )
        _ensure_csrf_session_sync()
        return (
            render_template("login.html", next_url=""),
            429,
            {"Retry-After": str(retry_after)},
        )

    sucesso, mensagem, token = AuthService.generate_password_reset_token(email_normalizado)

    if "temporariamente indisponível" in (mensagem or "").lower():
        logger.warning(
            "Evento de recuperação de senha: falha temporária ao consultar base de usuários."
        )
        flash(mensagem, "warning")
        return redirect(url_for("auth.login"))

    if not EmailService.is_configured():
        mensagem_nao_configurado = (
            "Se o e-mail informado estiver cadastrado, a recuperação de acesso depende do "
            "serviço de envio de e-mails, que não está configurado neste servidor. "
            "Contate o suporte da academia para redefinir seu acesso."
        )
        if sucesso and token:
            logger.info(
                "Evento de recuperação de senha: token assinado gerado com sucesso; "
                "envio não executado porque o serviço de e-mail não está configurado."
            )
        else:
            logger.info(
                "Evento de recuperação de senha: solicitação concluída sem geração de token "
                "(conta inexistente ou inativa) e serviço de e-mail não configurado."
            )
        flash(mensagem_nao_configurado, "warning")
        return redirect(url_for("auth.login"))

    mensagem_generica_envio = (
        "Se o e-mail informado estiver cadastrado, enviaremos em instantes as "
        "instruções para redefinição de senha."
    )

    if sucesso and token:
        reset_link = _build_password_reset_link(token)
        enviado, codigo_erro, _ = EmailService.send_password_reset_email(
            recipient_email=email_normalizado,
            reset_link=reset_link,
        )
        if enviado:
            logger.info(
                "Evento de recuperação de senha: solicitação processada e e-mail enviado via Brevo."
            )
        else:
            logger.error(
                "Evento de recuperação de senha: falha no envio de e-mail via Brevo (codigo=%s).",
                codigo_erro,
            )
    else:
        logger.info(
            "Evento de recuperação de senha: solicitação concluída sem envio "
            "(conta inexistente ou inativa)."
        )

    flash(mensagem_generica_envio, "info")
    return redirect(url_for("auth.login"))

@auth_bp.route("/redefinir-senha/<token>", methods=["GET", "POST"])
def redefinir_senha(token):
    """Permite redefinir a senha através de token assinado temporário com proteção contra reutilização."""
    if request.method == "POST":
        nova_senha = request.form.get("senha") or ""
        confirmar = request.form.get("confirmar") or ""

        sucesso, mensagem = AuthService.validate_and_reset_password(token, nova_senha, confirmar)
        if sucesso:
            logger.info(
                "Evento de redefinição de senha: credencial atualizada com sucesso; "
                "encaminhando para login manual."
            )
            flash(mensagem, "success")
            return redirect(url_for("auth.login"))

        token_valido, erro_token, _ = AuthService.validate_password_reset_token(token)
        logger.info(
            "Evento de redefinição de senha: solicitação rejeitada (token_valido=%s).",
            token_valido,
        )
        flash(mensagem, "danger")
        _ensure_csrf_session_sync()
        return render_template(
            "redefinir_senha.html",
            token_redefinicao=token if token_valido else None,
            token_valido=token_valido,
            erro_token=None if token_valido else (erro_token or mensagem),
        ), 400

    token_valido, erro_token, _ = AuthService.validate_password_reset_token(token)
    if not token_valido:
        logger.info(
            "Evento de redefinição de senha: tentativa de acesso com token inválido, expirado ou já utilizado."
        )

    _ensure_csrf_session_sync()
    return render_template(
        "redefinir_senha.html",
        token_redefinicao=token if token_valido else None,
        token_valido=token_valido,
        erro_token=None if token_valido else erro_token,
    )
