import html
import json
import logging
import os
import re
import urllib.error
import urllib.request
from typing import Dict, Optional, Tuple
from flask import current_app, has_app_context

logger = logging.getLogger(__name__)


class EmailService:
    """
    Serviço de envio de e-mails transacionais via API oficial da Brevo (v3).
    Utiliza exclusivamente a biblioteca padrão do Python (urllib.request) sem novas dependências.
    Nunca registra chaves de API, tokens ou links completos de recuperação nos logs.
    """

    BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"
    DEFAULT_SENDER_NAME = "FightAcademy"
    DEFAULT_TIMEOUT_SECONDS = 10
    MAX_ERROR_BODY_BYTES = 4096
    EMAIL_REGEX = re.compile(
        r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
    )

    @classmethod
    def is_valid_email(cls, value: Optional[str]) -> bool:
        """Valida de forma estrita o formato sintático de um endereço de e-mail."""
        if not value or not isinstance(value, str):
            return False
        cleaned = value.strip()
        if not cleaned or len(cleaned) > 254 or ".." in cleaned:
            return False
        local_part = cleaned.split("@", 1)[0]
        if not local_part or len(local_part) > 64 or local_part.startswith(".") or local_part.endswith("."):
            return False
        return bool(cls.EMAIL_REGEX.match(cleaned))

    @classmethod
    def _get_brevo_settings(cls) -> Dict[str, object]:
        """
        Carrega configurações da Brevo a partir da aplicação/variáveis de ambiente:
        - Email_Recuperacao (chave da API da Brevo)
        - BREVO_SENDER_EMAIL (e-mail remetente validado na Brevo)
        - BREVO_SENDER_NAME (nome do remetente; padrão FightAcademy)
        """
        is_testing = False
        api_key = None
        sender_email = None
        sender_name = None
        api_url = cls.BREVO_API_URL
        timeout = cls.DEFAULT_TIMEOUT_SECONDS

        if has_app_context() and current_app:
            is_testing = bool(current_app.config.get("TESTING"))
            api_key = current_app.config.get("BREVO_API_KEY")
            sender_email = current_app.config.get("BREVO_SENDER_EMAIL")
            sender_name = current_app.config.get("BREVO_SENDER_NAME")
            api_url = current_app.config.get("BREVO_API_URL") or cls.BREVO_API_URL
            timeout = current_app.config.get("BREVO_TIMEOUT_SECONDS") or cls.DEFAULT_TIMEOUT_SECONDS

        if not is_testing:
            if not api_key:
                api_key = os.getenv("Email_Recuperacao")
            if not sender_email:
                sender_email = os.getenv("BREVO_SENDER_EMAIL")
            if not sender_name:
                sender_name = os.getenv("BREVO_SENDER_NAME")

        return {
            "api_key": (api_key or "").strip(),
            "sender_email": (sender_email or "").strip(),
            "sender_name": (sender_name or cls.DEFAULT_SENDER_NAME).strip() or cls.DEFAULT_SENDER_NAME,
            "api_url": api_url,
            "timeout": timeout,
        }

    @classmethod
    def is_configured(cls) -> bool:
        """Verifica se a chave da API e um remetente válido da Brevo estão configurados."""
        cfg = cls._get_brevo_settings()
        return bool(cfg["api_key"] and cls.is_valid_email(str(cfg["sender_email"])))

    @staticmethod
    def _extract_safe_error_code(error_body: bytes) -> Tuple[str, str]:
        """
        Extrai de forma segura apenas o código e uma categoria resumida do erro JSON da Brevo,
        sem nunca expor chaves ou dados sensíveis.
        """
        try:
            decoded = json.loads(error_body.decode("utf-8", errors="ignore"))
            if isinstance(decoded, dict):
                code = str(decoded.get("code") or "").strip()[:60]
                message = str(decoded.get("message") or "").strip().lower()[:200]
                return code, message
        except Exception:
            pass
        return "", ""

    @staticmethod
    def _build_password_reset_bodies(reset_link: str, recipient_name: Optional[str] = None) -> Tuple[str, str]:
        """Monta o conteúdo HTML e texto simples do e-mail de recuperação de senha."""
        saudacao_texto = f"Olá, {recipient_name}!" if recipient_name else "Olá!"
        saudacao_html = f"Olá, {html.escape(recipient_name)}!" if recipient_name else "Olá!"
        safe_link_html = html.escape(reset_link, quote=True)

        text_content = (
            f"{saudacao_texto}\n\n"
            "Recebemos uma solicitação para redefinir a senha da sua conta no FightAcademy.\n\n"
            f"Para criar uma nova senha, acesse o link abaixo (válido por 30 minutos e de uso único):\n"
            f"{reset_link}\n\n"
            "Se você não solicitou esta alteração, pode ignorar este e-mail com segurança.\n\n"
            "Equipe FightAcademy"
        )

        html_content = (
            "<!DOCTYPE html>"
            "<html lang=\"pt-BR\">"
            "<body style=\"margin:0;padding:24px;background-color:#080B12;color:#F5F7FA;"
            "font-family:Montserrat,Arial,sans-serif;\">"
            "<div style=\"max-width:560px;margin:0 auto;background-color:#121A2B;"
            "border:1px solid #2B3A55;border-radius:12px;padding:32px;\">"
            "<h1 style=\"margin:0 0 16px;font-size:22px;color:#F5F7FA;\">Recuperação de Senha — FightAcademy</h1>"
            f"<p style=\"margin:0 0 16px;color:#F5F7FA;line-height:1.6;\">{saudacao_html}</p>"
            "<p style=\"margin:0 0 24px;color:#A7B2C5;line-height:1.6;\">"
            "Recebemos uma solicitação para redefinir a senha da sua conta no FightAcademy. "
            "Clique no botão abaixo para cadastrar uma nova senha. Este link é válido por "
            "<strong style=\"color:#F5F7FA;\">30 minutos</strong> e pode ser utilizado apenas uma vez."
            "</p>"
            "<p style=\"margin:0 0 24px;\">"
            f"<a href=\"{safe_link_html}\" style=\"display:inline-block;padding:12px 24px;"
            "background-color:#1765ED;color:#FFFFFF;text-decoration:none;font-weight:700;"
            "border-radius:8px;\">Redefinir minha senha</a>"
            "</p>"
            "<p style=\"margin:0 0 12px;color:#A7B2C5;font-size:13px;line-height:1.5;\">"
            "Se o botão não funcionar, copie e cole o link abaixo no seu navegador:"
            "</p>"
            f"<p style=\"margin:0 0 24px;word-break:break-all;font-size:13px;color:#78A9FF;\">{safe_link_html}</p>"
            "<p style=\"margin:0;color:#A7B2C5;font-size:13px;line-height:1.5;\">"
            "Se você não solicitou a recuperação de senha, ignore este e-mail. Sua conta permanecerá segura."
            "</p>"
            "</div>"
            "</body>"
            "</html>"
        )
        return html_content, text_content

    @classmethod
    def send_password_reset_email(
        cls,
        recipient_email: str,
        reset_link: str,
        recipient_name: Optional[str] = None,
    ) -> Tuple[bool, str, str]:
        """
        Envia o e-mail de recuperação de senha via API transacional da Brevo.

        Retorna: (sucesso: bool, codigo_erro: str, mensagem_tecnica_segura: str)
        Códigos possíveis:
        - 'ok'
        - 'not_configured'
        - 'invalid_payload'
        - 'auth_error'
        - 'invalid_sender'
        - 'credits_exhausted'
        - 'rate_limit'
        - 'api_error'
        - 'connection_error'
        """
        cfg = cls._get_brevo_settings()
        api_key = str(cfg["api_key"])
        sender_email = str(cfg["sender_email"])
        sender_name = str(cfg["sender_name"])
        api_url = str(cfg["api_url"])
        timeout = int(cfg["timeout"])

        if not api_key or not cls.is_valid_email(sender_email):
            logger.warning(
                "Brevo: envio de e-mail de recuperação abortado por ausência de configuração "
                "(Email_Recuperacao ou BREVO_SENDER_EMAIL ausente/inválida)."
            )
            return False, "not_configured", "Serviço de envio de e-mails não configurado."

        destinatario_limpo = (recipient_email or "").strip().lower()
        if not cls.is_valid_email(destinatario_limpo) or not reset_link:
            logger.warning("Brevo: tentativa de envio com destinatário ou link de recuperação inválido.")
            return False, "invalid_payload", "Parâmetros de envio inválidos."

        html_content, text_content = cls._build_password_reset_bodies(reset_link, recipient_name=recipient_name)

        destinatario_obj = {"email": destinatario_limpo}
        if recipient_name:
            destinatario_obj["name"] = recipient_name

        payload = {
            "sender": {
                "name": sender_name,
                "email": sender_email,
            },
            "to": [destinatario_obj],
            "subject": "FightAcademy — Recuperação de senha",
            "htmlContent": html_content,
            "textContent": text_content,
        }

        body_bytes = json.dumps(payload).encode("utf-8")
        headers = {
            "api-key": api_key,
            "accept": "application/json",
            "content-type": "application/json",
        }

        req = urllib.request.Request(
            url=api_url,
            data=body_bytes,
            headers=headers,
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status_code = getattr(resp, "status", None) or resp.getcode()
                if 200 <= status_code < 300:
                    logger.info(
                        "Brevo: e-mail de recuperação de senha aceito pela API (http_status=%s).",
                        status_code,
                    )
                    return True, "ok", "E-mail enviado com sucesso."

                logger.error(
                    "Brevo: resposta inesperada da API ao enviar e-mail de recuperação (http_status=%s).",
                    status_code,
                )
                return False, "api_error", "Falha inesperada ao comunicar com o serviço de e-mail."

        except urllib.error.HTTPError as http_err:
            status_code = http_err.code
            raw_body = b""
            try:
                raw_body = http_err.read(cls.MAX_ERROR_BODY_BYTES) or b""
            except Exception:
                raw_body = b""

            err_code, err_msg_lower = cls._extract_safe_error_code(raw_body)
            err_code_lower = err_code.lower()

            if status_code in (401, 403):
                logger.error(
                    "Brevo: falha de autenticação na API (http_status=%s, code=%s).",
                    status_code,
                    err_code or "unauthorized",
                )
                return False, "auth_error", "Falha de autenticação no serviço de e-mail."

            if status_code == 402:
                logger.warning(
                    "Brevo: possível esgotamento de créditos ou cota da conta (http_status=%s, code=%s).",
                    status_code,
                    err_code or "credits_exhausted",
                )
                return False, "credits_exhausted", "Créditos ou cota do serviço de e-mail possivelmente esgotados."

            if status_code == 429:
                logger.warning(
                    "Brevo: limite de envio excedido na API (http_status=%s, code=%s).",
                    status_code,
                    err_code or "rate_limit",
                )
                return False, "rate_limit", "Limite de envio do serviço de e-mail atingido."

            if status_code == 400:
                if (
                    "sender" in err_msg_lower
                    or "sender" in err_code_lower
                    or "unverified" in err_msg_lower
                    or "domain" in err_msg_lower
                ):
                    logger.error(
                        "Brevo: remetente inválido ou não validado na conta Brevo (http_status=%s, code=%s).",
                        status_code,
                        err_code or "invalid_sender",
                    )
                    return False, "invalid_sender", "Remetente de e-mail rejeitado pelo provedor."

                logger.error(
                    "Brevo: requisição rejeitada pela API transacional (http_status=%s, code=%s).",
                    status_code,
                    err_code or "bad_request",
                )
                return False, "api_error", "Requisição rejeitada pelo serviço de envio de e-mails."

            logger.error(
                "Brevo: erro na API transacional ao enviar e-mail de recuperação (http_status=%s, code=%s).",
                status_code,
                err_code or "api_error",
            )
            return False, "api_error", "Erro no serviço de envio de e-mails."

        except (urllib.error.URLError, TimeoutError, OSError) as conn_err:
            logger.error(
                "Brevo: falha de conexão ou timeout ao comunicar com a API (%s).",
                type(conn_err).__name__,
            )
            return False, "connection_error", "Falha de conexão com o serviço de e-mail."

        except Exception as unexpected_err:
            logger.error(
                "Brevo: erro inesperado ao enviar e-mail de recuperação (%s).",
                type(unexpected_err).__name__,
            )
            return False, "api_error", "Erro inesperado no serviço de e-mail."
