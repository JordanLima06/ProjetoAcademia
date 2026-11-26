import io
import json
import re
import unittest
import urllib.error
from datetime import date
from unittest.mock import MagicMock, patch
from werkzeug.security import check_password_hash, generate_password_hash

from app import create_app
from app.config import DevelopmentConfig, ProductionConfig, TestingConfig
from app.models.user import Aluno, User
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService
from app.services.email_service import EmailService
from app.utils.rate_limit import password_reset_limiter
from tests.csrf_helper import get_csrf_token


def _make_mock_http_response(status: int = 201, body: dict = None):
    resp = MagicMock()
    resp.status = status
    resp.getcode.return_value = status
    resp.read.return_value = json.dumps(body or {"messageId": "<mock-msg@brevo>"}).encode("utf-8")
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def _make_http_error(status: int, payload: dict):
    raw = json.dumps(payload).encode("utf-8")
    return urllib.error.HTTPError(
        url="https://api.brevo.com/v3/smtp/email",
        code=status,
        msg="Error",
        hdrs={},
        fp=io.BytesIO(raw),
    )


class BrevoPasswordRecoveryTestCase(unittest.TestCase):
    """
    Suíte de testes automatizados para integração e hardening da recuperação de senha com a API da Brevo.
    Todas as chamadas HTTP são simuladas via mock (nenhum e-mail real é enviado).
    """

    def setUp(self):
        password_reset_limiter.reset()
        self.app = create_app(TestingConfig)
        self.client = self.app.test_client()

        UserRepository._TEST_USERS.clear()
        UserRepository._TEST_ALUNOS.clear()
        UserRepository._TEST_ID_SEQ = 1

        self.senha_inicial = "SenhaInicial123"
        self.user = User(
            id=1,
            nome="Diego Santos",
            email="diego.santos@teste.com",
            senha=generate_password_hash(self.senha_inicial),
            tipo="aluno",
            ativo=True,
        )
        UserRepository._TEST_USERS[1] = self.user

        self.inactive_user = User(
            id=2,
            nome="Conta Inativa",
            email="inativa@teste.com",
            senha=generate_password_hash(self.senha_inicial),
            tipo="aluno",
            ativo=False,
        )
        UserRepository._TEST_USERS[2] = self.inactive_user

        self.aluno = Aluno(
            id=1,
            usuario_id=1,
            data_nascimento=date(1995, 2, 14),
            telefone="(11) 99876-5432",
            data_cadastro=date.today(),
            objetivo="Condicionamento",
            usuario=self.user,
        )
        UserRepository._TEST_ALUNOS[1] = self.aluno

        self.fake_api_key = "xkeysib-segredo-ficticio-nao-vazar-999999"
        self.fake_sender_email = "no-reply@fightacademy.com.br"
        self.fake_sender_name = "FightAcademy"

    def tearDown(self):
        password_reset_limiter.reset()

    def _enable_brevo(self, app=None):
        target = app or self.app
        target.config["BREVO_API_KEY"] = self.fake_api_key
        target.config["BREVO_SENDER_EMAIL"] = self.fake_sender_email
        target.config["BREVO_SENDER_NAME"] = self.fake_sender_name

    @staticmethod
    def _extract_csrf(html: str) -> str:
        m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
        assert m is not None, "Campo csrf_token não encontrado no HTML"
        return m.group(1)

    @staticmethod
    def _extract_alert_text(html: str) -> str:
        m = re.search(r'role="alert">\s*<div>([^<]+)</div>', html)
        assert m is not None, "Mensagem flash não encontrada no HTML"
        return m.group(1).strip()

    def _post_recovery_and_capture_response(self, email: str, side_effect=None, return_value=None):
        """
        Envia POST /recuperar-senha e retorna (status_code, location, flashes, call_count)
        para comparação exata de anti-enumeração.
        """
        client = self.app.test_client()
        csrf_token = get_csrf_token(client, self.app)
        patch_kwargs = {}
        if side_effect is not None:
            patch_kwargs["side_effect"] = side_effect
        else:
            patch_kwargs["return_value"] = return_value or _make_mock_http_response(201)

        with patch("app.services.email_service.urllib.request.urlopen", **patch_kwargs) as mock_open:
            res = client.post(
                "/recuperar-senha",
                data={"email": email, "csrf_token": csrf_token},
                follow_redirects=False,
            )
            call_count = mock_open.call_count

        with client.session_transaction() as sess:
            flashes = list(sess.get("_flashes", []))

        return res.status_code, res.headers.get("Location"), flashes, call_count

    # ------------------------------------------------------------------
    # 1. ENVIO BEM-SUCEDIDO + HEADERS + PAYLOAD + LOGS SEGUROS
    # ------------------------------------------------------------------

    def test_01_envio_brevo_sucesso_headers_payload_e_logs_seguros(self):
        """Valida POST https://api.brevo.com/v3/smtp/email, cabeçalhos, HTML/texto com link e logs sem segredos."""
        self._enable_brevo()
        captured_requests = []

        def fake_urlopen(req, timeout=None):
            captured_requests.append((req, timeout))
            return _make_mock_http_response(201, {"messageId": "<ok-1@brevo>"})

        csrf_token = get_csrf_token(self.client, self.app)
        with patch("app.services.email_service.urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertLogs("app", level="INFO") as cm:
                res = self.client.post(
                    "/recuperar-senha",
                    data={"email": self.user.email, "csrf_token": csrf_token},
                    follow_redirects=True,
                )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(captured_requests), 1)

        req, timeout = captured_requests[0]
        self.assertEqual(req.full_url, "https://api.brevo.com/v3/smtp/email")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(timeout, 10)

        headers_lower = {k.lower(): v for k, v in req.header_items()}
        self.assertEqual(headers_lower.get("api-key"), self.fake_api_key)
        self.assertEqual(headers_lower.get("accept"), "application/json")
        self.assertEqual(headers_lower.get("content-type"), "application/json")

        payload = json.loads(req.data.decode("utf-8"))
        self.assertEqual(payload["sender"]["email"], self.fake_sender_email)
        self.assertEqual(payload["sender"]["name"], self.fake_sender_name)
        self.assertEqual(payload["to"], [{"email": self.user.email}])
        self.assertIn("Recuperação de senha", payload["subject"])
        self.assertIn("/redefinir-senha/", payload["htmlContent"])
        self.assertIn("/redefinir-senha/", payload["textContent"])

        m_link = re.search(r"(https?://[^\s\"']+/redefinir-senha/([^\s\"'<]+))", payload["textContent"])
        self.assertIsNotNone(m_link)
        full_link = m_link.group(1)
        raw_token = m_link.group(2)

        alert_msg = self._extract_alert_text(res.get_data(as_text=True))
        self.assertIn("Se o e-mail informado estiver cadastrado", alert_msg)

        logs_joined = "\n".join(cm.output)
        self.assertNotIn(self.fake_api_key, logs_joined)
        self.assertNotIn(raw_token, logs_joined)
        self.assertNotIn(full_link, logs_joined)
        self.assertNotIn("/redefinir-senha/", logs_joined)
        self.assertIn("Brevo", logs_joined)

    # ------------------------------------------------------------------
    # 2. ANTI-ENUMERAÇÃO ESTRITA EM TODOS OS CENÁRIOS
    # ------------------------------------------------------------------

    def test_02_anti_enumeracao_identica_em_todos_os_cenarios(self):
        """
        Compara status HTTP, redirecionamento, categoria de flash e mensagem exata entre:
        - E-mail cadastrado com envio bem-sucedido
        - E-mail não cadastrado
        - Conta inativa
        - Falhas Brevo: 401, 403, 400 (remetente), 400 (genérico), 402, 429, 500, URLError, TimeoutError
        Todos devem retornar resposta indistinguível para o visitante.
        """
        self._enable_brevo()

        # Referência: e-mail cadastrado com sucesso
        ref_status, ref_loc, ref_flashes, ref_calls = self._post_recovery_and_capture_response(
            self.user.email,
            return_value=_make_mock_http_response(201),
        )
        self.assertEqual(ref_status, 302)
        self.assertEqual(ref_loc, "/login")
        self.assertEqual(len(ref_flashes), 1)
        self.assertEqual(ref_flashes[0][0], "info")
        self.assertEqual(ref_calls, 1)

        cenarios_sem_chamada_http = [
            ("nao_cadastrado", "nao.existe.jamais@teste.com"),
            ("conta_inativa", self.inactive_user.email),
        ]
        for nome, email_teste in cenarios_sem_chamada_http:
            with self.subTest(cenario=nome):
                st, loc, flashes, calls = self._post_recovery_and_capture_response(email_teste)
                self.assertEqual(st, ref_status)
                self.assertEqual(loc, ref_loc)
                self.assertEqual(flashes, ref_flashes)
                self.assertEqual(calls, 0)

        cenarios_falha_brevo = [
            ("brevo_401", lambda: _make_http_error(401, {"code": "unauthorized", "message": "Key not found"})),
            ("brevo_403", lambda: _make_http_error(403, {"code": "permission_denied", "message": "Forbidden"})),
            ("brevo_400_sender", lambda: _make_http_error(400, {"code": "invalid_parameter", "message": "Sender unverified"})),
            ("brevo_400_generic", lambda: _make_http_error(400, {"code": "invalid_parameter", "message": "Subject character limit exceeded"})),
            ("brevo_402", lambda: _make_http_error(402, {"code": "not_enough_credits", "message": "Payment required"})),
            ("brevo_429", lambda: _make_http_error(429, {"code": "too_many_requests", "message": "Rate limit exceeded"})),
            ("brevo_500", lambda: _make_http_error(500, {"code": "internal_error", "message": "Upstream error"})),
            ("brevo_url_error", lambda: urllib.error.URLError("Connection refused")),
            ("brevo_timeout", lambda: TimeoutError("timed out")),
        ]
        for nome, exc_factory in cenarios_falha_brevo:
            with self.subTest(cenario=nome):
                with self.assertLogs("app", level="ERROR") as cm:
                    st, loc, flashes, calls = self._post_recovery_and_capture_response(
                        self.user.email,
                        side_effect=exc_factory(),
                    )
                self.assertEqual(st, ref_status)
                self.assertEqual(loc, ref_loc)
                self.assertEqual(flashes, ref_flashes)
                self.assertEqual(calls, 1)

                logs = "\n".join(cm.output)
                self.assertNotIn(self.fake_api_key, logs)
                self.assertNotIn("/redefinir-senha/", logs)

    # ------------------------------------------------------------------
    # 3. CLASSIFICAÇÃO DE ERROS DA API BREVO + LIMITE DE 4096 BYTES
    # ------------------------------------------------------------------

    def test_03_classificacao_erros_brevo_400_401_402_403_429_500_timeout_e_limite_leitura(self):
        """
        Valida classificação precisa de erros HTTP da Brevo:
        - 401/403 -> auth_error
        - 400 remetente -> invalid_sender
        - 400 mencionando 'limit' -> api_error (NÃO confundido com rate_limit)
        - 402 -> credits_exhausted
        - 429 -> rate_limit
        - 500 -> api_error
        - URLError / TimeoutError -> connection_error
        - Leitura do corpo de erro limitada a no máximo 4096 bytes.
        """
        self._enable_brevo()

        casos = [
            (401, {"code": "unauthorized", "message": "Key not found"}, "auth_error"),
            (403, {"code": "permission_denied", "message": "Forbidden"}, "auth_error"),
            (400, {"code": "invalid_parameter", "message": "Sender is not valid or unverified"}, "invalid_sender"),
            (400, {"code": "invalid_parameter", "message": "Subject character limit exceeded"}, "api_error"),
            (402, {"code": "not_enough_credits", "message": "No credits left"}, "credits_exhausted"),
            (429, {"code": "too_many_requests", "message": "Rate limit reached"}, "rate_limit"),
            (500, {"code": "internal_error", "message": "Server error"}, "api_error"),
        ]

        with self.app.app_context():
            for status_code, payload, expected_code in casos:
                with self.subTest(status=status_code, expected=expected_code):
                    err = _make_http_error(status_code, payload)
                    with patch("app.services.email_service.urllib.request.urlopen", side_effect=err):
                        ok, code, _ = EmailService.send_password_reset_email(
                            self.user.email,
                            "https://fightacademy.vercel.app/redefinir-senha/tok-secreto",
                        )
                    self.assertFalse(ok)
                    self.assertEqual(code, expected_code)

            for exc in (urllib.error.URLError("DNS error"), TimeoutError("timed out")):
                with patch("app.services.email_service.urllib.request.urlopen", side_effect=exc):
                    ok, code, _ = EmailService.send_password_reset_email(
                        self.user.email,
                        "https://fightacademy.vercel.app/redefinir-senha/tok-secreto",
                    )
                self.assertFalse(ok)
                self.assertEqual(code, "connection_error")

            # Confirma leitura limitada a 4096 bytes no corpo de erro HTTP
            big_body = b"{" + (b"x" * 20000) + b"}"
            err_big = urllib.error.HTTPError(
                url="https://api.brevo.com/v3/smtp/email",
                code=500,
                msg="Server Error",
                hdrs={},
                fp=io.BytesIO(big_body),
            )
            read_sizes = []
            original_read = err_big.read

            def spy_read(amt=-1):
                read_sizes.append(amt)
                return original_read(amt)

            err_big.read = spy_read
            with patch("app.services.email_service.urllib.request.urlopen", side_effect=err_big):
                ok, code, _ = EmailService.send_password_reset_email(
                    self.user.email,
                    "https://fightacademy.vercel.app/redefinir-senha/tok-big",
                )
            self.assertFalse(ok)
            self.assertEqual(code, "api_error")
            self.assertEqual(read_sizes, [4096])

    # ------------------------------------------------------------------
    # 4. URL CANÔNICA HTTPS EM PRODUÇÃO + PROTEÇÃO HOST / X-FORWARDED-HOST
    # ------------------------------------------------------------------

    def test_04_url_canonica_https_em_producao_e_protecao_contra_manipulacao_host(self):
        """
        Valida que em produção:
        - APP_BASE_URL padrão é https://fightacademy.vercel.app
        - PREFERRED_URL_SCHEME é 'https' e TRUSTED_HOSTS contém 'fightacademy.vercel.app'
        - Host / X-Forwarded-Host maliciosos ou domínios de preview são rejeitados por TRUSTED_HOSTS
        - Mesmo se o request chegar por outro host/proto, o link gerado usa exclusivamente APP_BASE_URL HTTPS
        - APP_BASE_URL com HTTP em produção é rejeitado explicitamente.
        """
        env_prod = {
            "DATABASE_URL": "postgresql://user:pass@ep-prod.neon.tech/academia?sslmode=require",
            "SECRET_KEY": "prod-secret-key-fightacademy-9f8e7d6c5b4a3210abcdef",
            "VERCEL": "1",
            "APP_BASE_URL": "https://fightacademy.vercel.app/",
            "Email_Recuperacao": self.fake_api_key,
            "BREVO_SENDER_EMAIL": self.fake_sender_email,
            "BREVO_SENDER_NAME": self.fake_sender_name,
        }

        with patch.dict("os.environ", env_prod, clear=False):
            app_prod = create_app(ProductionConfig)
            self.assertEqual(app_prod.config["APP_BASE_URL"], "https://fightacademy.vercel.app")
            self.assertEqual(app_prod.config["PREFERRED_URL_SCHEME"], "https")
            self.assertEqual(app_prod.config["TRUSTED_HOSTS"], ["fightacademy.vercel.app"])

            # 1. Host malicioso, X-Forwarded-Host malicioso e domínio de preview são bloqueados (HTTP 400)
            client_prod = app_prod.test_client()
            for headers in (
                {"Host": "evil.attacker.com"},
                {"Host": "fightacademy.vercel.app", "X-Forwarded-Host": "evil.attacker.com"},
                {"Host": "fightacademy-git-preview-branch.vercel.app"},
            ):
                res_bad = client_prod.get("/login", headers=headers)
                self.assertEqual(res_bad.status_code, 400, f"Esperava HTTP 400 para headers={headers}")

            # 2. Mesmo com X-Forwarded-Proto: http ou Host de preview (simulando TRUSTED_HOSTS relaxado),
            # o link de recuperação enviado à Brevo usa EXCLUSIVAMENTE https://fightacademy.vercel.app
            sent_payloads = []

            def fake_urlopen(req, timeout=None):
                sent_payloads.append(json.loads(req.data.decode("utf-8")))
                return _make_mock_http_response(201)

            # Desativa rate limit apenas para o teste funcional de URL
            app_prod.config["PASSWORD_RESET_RATE_LIMIT_ENABLED"] = False

            # Requisição legítima no domínio de produção
            res_login = client_prod.get(
                "/login",
                headers={"Host": "fightacademy.vercel.app", "X-Forwarded-Proto": "https"},
            )
            self.assertEqual(res_login.status_code, 200)
            csrf_prod = self._extract_csrf(res_login.get_data(as_text=True))

            with patch.object(UserRepository, "find_by_email", return_value=self.user):
                with patch("app.services.email_service.urllib.request.urlopen", side_effect=fake_urlopen):
                    res_rec = client_prod.post(
                        "/recuperar-senha",
                        data={"email": self.user.email, "csrf_token": csrf_prod},
                        headers={
                            "Host": "fightacademy.vercel.app",
                            "X-Forwarded-Proto": "http",
                        },
                        follow_redirects=False,
                    )

            self.assertEqual(res_rec.status_code, 302)
            self.assertEqual(len(sent_payloads), 1)
            text_body = sent_payloads[0]["textContent"]
            html_body = sent_payloads[0]["htmlContent"]
            self.assertIn("https://fightacademy.vercel.app/redefinir-senha/", text_body)
            self.assertIn("https://fightacademy.vercel.app/redefinir-senha/", html_body)
            self.assertNotIn("http://fightacademy.vercel.app", text_body)

            # 3. Simula tentativa de manipulação direta em ambiente sem TRUSTED_HOSTS (ex.: preview/local)
            self.app.config["APP_BASE_URL"] = "https://fightacademy.vercel.app"
            self._enable_brevo(self.app)
            sent_spoof = []

            def fake_urlopen_spoof(req, timeout=None):
                sent_spoof.append(json.loads(req.data.decode("utf-8")))
                return _make_mock_http_response(201)

            spoof_headers = {
                "Host": "evil.attacker.com",
                "X-Forwarded-Host": "fightacademy-preview-123.vercel.app",
                "X-Forwarded-Proto": "http",
            }
            spoof_client = self.app.test_client()
            res_login_spoof = spoof_client.get("/login", headers=spoof_headers)
            self.assertEqual(res_login_spoof.status_code, 200)
            csrf_local = self._extract_csrf(res_login_spoof.get_data(as_text=True))

            with patch("app.services.email_service.urllib.request.urlopen", side_effect=fake_urlopen_spoof):
                res_spoof = spoof_client.post(
                    "/recuperar-senha",
                    data={"email": self.user.email, "csrf_token": csrf_local},
                    headers=spoof_headers,
                    follow_redirects=False,
                )
            self.assertEqual(res_spoof.status_code, 302)
            self.assertEqual(len(sent_spoof), 1)
            self.assertIn("https://fightacademy.vercel.app/redefinir-senha/", sent_spoof[0]["textContent"])
            self.assertNotIn("evil.attacker.com", sent_spoof[0]["textContent"])
            self.assertNotIn("fightacademy-preview-123.vercel.app", sent_spoof[0]["textContent"])

        # 4. Produção rejeita APP_BASE_URL insegura (HTTP)
        env_http_invalido = dict(env_prod, APP_BASE_URL="http://fightacademy.vercel.app")
        with patch.dict("os.environ", env_http_invalido, clear=False):
            with self.assertRaises(RuntimeError) as ctx_err:
                create_app(ProductionConfig)
            self.assertIn("HTTPS", str(ctx_err.exception))

    # ------------------------------------------------------------------
    # 5. MASCARAMENTO DE TOKEN NOS LOGS DE ERRO CSRF
    # ------------------------------------------------------------------

    def test_05_mascaramento_token_nos_logs_erro_csrf(self):
        """
        Valida que falhas CSRF em POST /redefinir-senha/<token> mascaram o token
        como /redefinir-senha/[REDACTED] nos logs, preservando método e endpoint.
        """
        token_secreto = "eyJ1c2VyX2lkIjoxfQ.TOKEN_SECRETO_NAO_LOGAR.assinatura123"
        with self.assertLogs("app", level="WARNING") as cm:
            res = self.client.post(
                f"/redefinir-senha/{token_secreto}",
                data={"senha": "NovaSenha123!", "confirmar": "NovaSenha123!"},
            )

        self.assertEqual(res.status_code, 400)
        logs_joined = "\n".join(cm.output)
        self.assertIn("POST", logs_joined)
        self.assertIn("/redefinir-senha/[REDACTED]", logs_joined)
        self.assertIn("endpoint=auth.redefinir_senha", logs_joined)
        self.assertNotIn(token_secreto, logs_joined)
        self.assertNotIn("TOKEN_SECRETO_NAO_LOGAR", logs_joined)

    # ------------------------------------------------------------------
    # 6. CABEÇALHO Referrer-Policy: same-origin + VALIDAÇÃO HTTPS CSRF
    # ------------------------------------------------------------------

    def test_06_header_referrer_policy_same_origin_e_validacao_referer_https(self):
        """
        Valida que:
        - /redefinir-senha/<token> envia Referrer-Policy: same-origin preservando anti-cache
        - Outras rotas (ex.: /login) não são alteradas desnecessariamente
        - Em produção HTTPS (X-Forwarded-Proto: https) com WTF_CSRF_SSL_STRICT=True:
          * POST sem Referer é rejeitado com HTTP 400
          * POST com Referer de domínio externo é rejeitado com HTTP 400
          * POST com CSRF válido e Referer do mesmo domínio é aceito e atualiza a senha.
        """
        with self.app.app_context():
            ok, _, token = AuthService.generate_password_reset_token(self.user.email)
            self.assertTrue(ok)

        # GET /redefinir-senha/<token>
        res_get = self.client.get(f"/redefinir-senha/{token}")
        self.assertEqual(res_get.status_code, 200)
        self.assertEqual(res_get.headers.get("Referrer-Policy"), "same-origin")
        self.assertIn("no-store", res_get.headers.get("Cache-Control", ""))
        self.assertEqual(res_get.headers.get("Pragma"), "no-cache")

        # POST /redefinir-senha/<token> com erro de validação (400)
        csrf_token = self._extract_csrf(res_get.get_data(as_text=True))
        res_post_err = self.client.post(
            f"/redefinir-senha/{token}",
            data={"csrf_token": csrf_token, "senha": "curta", "confirmar": "curta"},
        )
        self.assertEqual(res_post_err.status_code, 400)
        self.assertEqual(res_post_err.headers.get("Referrer-Policy"), "same-origin")
        self.assertIn("no-store", res_post_err.headers.get("Cache-Control", ""))

        # POST /redefinir-senha/<token> com erro CSRF (400)
        res_csrf_err = self.client.post(
            f"/redefinir-senha/{token}",
            data={"senha": "NovaSenhaValida123!", "confirmar": "NovaSenhaValida123!"},
        )
        self.assertEqual(res_csrf_err.status_code, 400)
        self.assertEqual(res_csrf_err.headers.get("Referrer-Policy"), "same-origin")

        # Outra página (ex.: /login) preserva comportamento sem sobrescrever desnecessariamente
        res_login = self.client.get("/login")
        self.assertEqual(res_login.status_code, 200)
        self.assertNotIn("Referrer-Policy", res_login.headers)

        # Simulação HTTPS em produção (ProxyFix + X-Forwarded-Proto: https + WTF_CSRF_SSL_STRICT=True)
        env_prod = {
            "DATABASE_URL": "postgresql://user:pass@ep-prod.neon.tech/academia?sslmode=require",
            "SECRET_KEY": "prod-secret-key-fightacademy-9f8e7d6c5b4a3210abcdef",
            "VERCEL": "1",
            "APP_BASE_URL": "https://fightacademy.vercel.app",
        }
        with patch.dict("os.environ", env_prod, clear=False):
            app_prod = create_app(ProductionConfig)
            self.assertTrue(app_prod.config.get("WTF_CSRF_SSL_STRICT", True))

            with app_prod.app_context():
                with patch.object(UserRepository, "find_by_email", return_value=self.user):
                    ok_prod, _, token_prod = AuthService.generate_password_reset_token(self.user.email)
                self.assertTrue(ok_prod)

            client_prod = app_prod.test_client()
            https_headers = {
                "Host": "fightacademy.vercel.app",
                "X-Forwarded-Proto": "https",
            }
            reset_path = f"/redefinir-senha/{token_prod}"

            with patch.object(UserRepository, "find_by_id", return_value=self.user):
                res_get_https = client_prod.get(reset_path, headers=https_headers)
                self.assertEqual(res_get_https.status_code, 200)
                self.assertEqual(res_get_https.headers.get("Referrer-Policy"), "same-origin")
                csrf_https = self._extract_csrf(res_get_https.get_data(as_text=True))

                # 1. Ausência de Referer em HTTPS continua rejeitada (HTTP 400)
                res_sem_referer = client_prod.post(
                    reset_path,
                    data={
                        "csrf_token": csrf_https,
                        "senha": "NovaSenhaHttps2026!",
                        "confirmar": "NovaSenhaHttps2026!",
                    },
                    headers=https_headers,
                    follow_redirects=False,
                )
                self.assertEqual(res_sem_referer.status_code, 400)

                # 2. Referer de domínio externo em HTTPS é rejeitado (HTTP 400)
                res_referer_externo = client_prod.post(
                    reset_path,
                    data={
                        "csrf_token": csrf_https,
                        "senha": "NovaSenhaHttps2026!",
                        "confirmar": "NovaSenhaHttps2026!",
                    },
                    headers={
                        **https_headers,
                        "Referer": "https://evil.attacker.com/redefinir-senha/falso",
                    },
                    follow_redirects=False,
                )
                self.assertEqual(res_referer_externo.status_code, 400)

                # 3. CSRF válido + Referer do mesmo domínio em HTTPS é aceito (HTTP 302 -> /login)
                def fake_update_password(user_id, new_hash):
                    self.user.senha = new_hash
                    return True

                with patch.object(UserRepository, "update_password", side_effect=fake_update_password):
                    res_ok_https = client_prod.post(
                        reset_path,
                        data={
                            "csrf_token": csrf_https,
                            "senha": "NovaSenhaHttps2026!",
                            "confirmar": "NovaSenhaHttps2026!",
                        },
                        headers={
                            **https_headers,
                            "Referer": f"https://fightacademy.vercel.app{reset_path}",
                        },
                        follow_redirects=False,
                    )
                self.assertEqual(res_ok_https.status_code, 302)
                self.assertIn("/login", res_ok_https.headers.get("Location", ""))
                self.assertTrue(check_password_hash(self.user.senha, "NovaSenhaHttps2026!"))

    # ------------------------------------------------------------------
    # 7. VALIDAÇÃO DE REMETENTES INVÁLIDOS E VARIÁVEIS DE AMBIENTE
    # ------------------------------------------------------------------

    def test_07_validacao_remetentes_invalidos_e_variaveis_ambiente_brevo(self):
        """
        Valida rejeição estrita de BREVO_SENDER_EMAIL malformado, aceitação de Gmail verificado
        e leitura das variáveis de ambiente oficiais fora do modo TESTING.
        """
        self.app.config["BREVO_API_KEY"] = self.fake_api_key
        remetentes_invalidos = [
            "",
            "   ",
            "@",
            "sem-dominio@",
            "@dominio.com",
            "usuario@localhost",
            "usuario@.com",
            "usuario@dom..com",
            "com espaco@gmail.com",
            ".inicio@gmail.com",
            "fim.@gmail.com",
            "invalido",
        ]

        with self.app.app_context():
            for remetente in remetentes_invalidos:
                with self.subTest(remetente=remetente):
                    self.app.config["BREVO_SENDER_EMAIL"] = remetente
                    self.assertFalse(EmailService.is_configured())
                    with patch("app.services.email_service.urllib.request.urlopen") as mock_open:
                        ok, code, _ = EmailService.send_password_reset_email(
                            self.user.email, "https://fightacademy.vercel.app/redefinir-senha/tok"
                        )
                        self.assertFalse(ok)
                        self.assertEqual(code, "not_configured")
                        mock_open.assert_not_called()

            # Gmail válido verificado na Brevo é aceito normalmente
            self.app.config["BREVO_SENDER_EMAIL"] = "fightacademy.suporte@gmail.com"
            self.assertTrue(EmailService.is_configured())

        # Rota sem configuração válida -> aviso honesto e 0 chamadas HTTP
        self.app.config["BREVO_SENDER_EMAIL"] = "@"
        csrf_token = get_csrf_token(self.client, self.app)
        with patch("app.services.email_service.urllib.request.urlopen") as mock_open:
            res = self.client.post(
                "/recuperar-senha",
                data={"email": self.user.email, "csrf_token": csrf_token},
                follow_redirects=True,
            )
            mock_open.assert_not_called()
        self.assertIn("não está configurado", res.get_data(as_text=True))

        # Fora de TESTING (DevelopmentConfig), lê Email_Recuperacao, BREVO_SENDER_EMAIL e BREVO_SENDER_NAME
        env_vars = {
            "Email_Recuperacao": "xkeysib-env-test-123",
            "BREVO_SENDER_EMAIL": "fightacademy.suporte@gmail.com",
            "BREVO_SENDER_NAME": "FightAcademy Oficial",
        }
        with patch.dict("os.environ", env_vars, clear=False):
            app_dev = create_app(DevelopmentConfig)
            app_dev.config["BREVO_API_KEY"] = None
            app_dev.config["BREVO_SENDER_EMAIL"] = None
            app_dev.config["BREVO_SENDER_NAME"] = None
            with app_dev.app_context():
                cfg = EmailService._get_brevo_settings()
                self.assertEqual(cfg["api_key"], "xkeysib-env-test-123")
                self.assertEqual(cfg["sender_email"], "fightacademy.suporte@gmail.com")
                self.assertEqual(cfg["sender_name"], "FightAcademy Oficial")
                self.assertTrue(EmailService.is_configured())

    # ------------------------------------------------------------------
    # 8. NORMALIZAÇÃO DE E-MAIL COM ESPAÇOS E MAIÚSCULAS
    # ------------------------------------------------------------------

    def test_08_normalizacao_email_com_espacos_e_maiusculas(self):
        """
        Valida que e-mails enviados com espaços extras e letras maiúsculas são normalizados
        tanto na busca da conta quanto no destinatário enviado à Brevo.
        """
        self._enable_brevo()
        sent_payloads = []

        def fake_urlopen(req, timeout=None):
            sent_payloads.append(json.loads(req.data.decode("utf-8")))
            return _make_mock_http_response(201)

        csrf_token = get_csrf_token(self.client, self.app)
        with patch("app.services.email_service.urllib.request.urlopen", side_effect=fake_urlopen):
            res = self.client.post(
                "/recuperar-senha",
                data={"email": "   DIEGO.SANTOS@TESTE.COM   ", "csrf_token": csrf_token},
                follow_redirects=False,
            )

        self.assertEqual(res.status_code, 302)
        self.assertEqual(len(sent_payloads), 1)
        self.assertEqual(sent_payloads[0]["to"], [{"email": "diego.santos@teste.com"}])

    # ------------------------------------------------------------------
    # 9. RATE LIMITING EM POST /recuperar-senha (BEST-EFFORT EM MEMÓRIA)
    # ------------------------------------------------------------------

    def test_09_rate_limiting_protege_recuperar_senha_sem_enumeracao(self):
        """
        Valida que tentativas excessivas em POST /recuperar-senha retornam HTTP 429 + Retry-After
        tanto para e-mails cadastrados quanto inexistentes, sem acionar a API Brevo após o limite.
        """
        self._enable_brevo()
        self.app.config["PASSWORD_RESET_RATE_LIMIT_ENABLED"] = True
        self.app.config["PASSWORD_RESET_RATE_LIMIT_EMAIL_MAX_REQUESTS"] = 2
        self.app.config["PASSWORD_RESET_RATE_LIMIT_MAX_REQUESTS"] = 5
        self.app.config["PASSWORD_RESET_RATE_LIMIT_WINDOW_SECONDS"] = 60

        with patch("app.services.email_service.urllib.request.urlopen", return_value=_make_mock_http_response(201)) as mock_open:
            # 1ª e 2ª tentativas para e-mail existente -> permitidas (302)
            for _ in range(2):
                csrf = get_csrf_token(self.client, self.app)
                res = self.client.post(
                    "/recuperar-senha",
                    data={"email": "  DIEGO.SANTOS@TESTE.COM ", "csrf_token": csrf},
                    follow_redirects=False,
                )
                self.assertEqual(res.status_code, 302)

            self.assertEqual(mock_open.call_count, 2)

            # 3ª tentativa para o mesmo e-mail -> bloqueada com HTTP 429 e 0 novas chamadas à Brevo
            csrf_3 = get_csrf_token(self.client, self.app)
            res_limited = self.client.post(
                "/recuperar-senha",
                data={"email": self.user.email, "csrf_token": csrf_3},
                follow_redirects=False,
            )
            self.assertEqual(res_limited.status_code, 429)
            self.assertIn("Retry-After", res_limited.headers)
            self.assertIn("Muitas solicitações", res_limited.get_data(as_text=True))
            self.assertEqual(mock_open.call_count, 2)

            # E-mail inexistente também é limitado igualmente após o mesmo limite por e-mail
            password_reset_limiter.reset()
            for _ in range(2):
                csrf = get_csrf_token(self.client, self.app)
                res = self.client.post(
                    "/recuperar-senha",
                    data={"email": "inexistente@teste.com", "csrf_token": csrf},
                    follow_redirects=False,
                )
                self.assertEqual(res.status_code, 302)

            csrf_inex_3 = get_csrf_token(self.client, self.app)
            res_inex_429 = self.client.post(
                "/recuperar-senha",
                data={"email": "inexistente@teste.com", "csrf_token": csrf_inex_3},
                follow_redirects=False,
            )
            self.assertEqual(res_inex_429.status_code, 429)
            self.assertIn("Retry-After", res_inex_429.headers)

            # Limite por IP bloqueia múltiplas tentativas distribuídas em e-mails diferentes
            password_reset_limiter.reset()
            self.app.config["PASSWORD_RESET_RATE_LIMIT_MAX_REQUESTS"] = 3
            for idx in range(3):
                csrf = get_csrf_token(self.client, self.app)
                res = self.client.post(
                    "/recuperar-senha",
                    data={"email": f"outro{idx}@teste.com", "csrf_token": csrf},
                    follow_redirects=False,
                )
                self.assertEqual(res.status_code, 302)

            csrf_ip_4 = get_csrf_token(self.client, self.app)
            res_ip_429 = self.client.post(
                "/recuperar-senha",
                data={"email": "outro99@teste.com", "csrf_token": csrf_ip_4},
                follow_redirects=False,
            )
            self.assertEqual(res_ip_429.status_code, 429)

    # ------------------------------------------------------------------
    # 10. PRESERVAÇÃO INTEGRAL DA SEGURANÇA DOS TOKENS E CSRF
    # ------------------------------------------------------------------

    def test_10_fluxo_completo_recuperacao_brevo_preserva_token_uso_unico_expiracao_e_csrf(self):
        """
        Valida ponta a ponta que o link enviado no e-mail da Brevo:
        - Continua exigindo CSRF no POST /recuperar-senha e POST /redefinir-senha/<token>.
        - Permite redefinir a senha 1 única vez e redireciona para /login sem autenticar automaticamente.
        - Invalida imediatamente o token após o primeiro uso.
        - Continua respeitando expiração de 30 minutos (SignatureExpired).
        """
        self._enable_brevo()

        # 1. POST /recuperar-senha sem CSRF continua rejeitado com 400
        res_no_csrf = self.client.post("/recuperar-senha", data={"email": self.user.email})
        self.assertEqual(res_no_csrf.status_code, 400)

        # 2. Dispara recuperação e captura o link real enviado à API simulada da Brevo
        sent_payloads = []

        def fake_urlopen(req, timeout=None):
            sent_payloads.append(json.loads(req.data.decode("utf-8")))
            return _make_mock_http_response(201)

        csrf_1 = get_csrf_token(self.client, self.app)
        with patch("app.services.email_service.urllib.request.urlopen", side_effect=fake_urlopen):
            res_rec = self.client.post(
                "/recuperar-senha",
                data={"email": self.user.email, "csrf_token": csrf_1},
                follow_redirects=False,
            )
        self.assertEqual(res_rec.status_code, 302)
        self.assertEqual(len(sent_payloads), 1)

        m_path = re.search(r"(/redefinir-senha/[^\s\"'<]+)", sent_payloads[0]["textContent"])
        self.assertIsNotNone(m_path)
        reset_path = m_path.group(1)

        # 3. Token expirado continua rejeitado
        with patch.object(AuthService, "TOKEN_MAX_AGE_SECONDS", -1):
            res_exp = self.client.get(reset_path)
            self.assertEqual(res_exp.status_code, 200)
            self.assertNotIn('id="redefinir-form"', res_exp.get_data(as_text=True))
            self.assertIn("expirou", res_exp.get_data(as_text=True).lower())

        # 4. Token válido abre o formulário e redefine a senha sem auto-login
        res_form = self.client.get(reset_path)
        self.assertEqual(res_form.status_code, 200)
        html_form = res_form.get_data(as_text=True)
        self.assertIn('id="redefinir-form"', html_form)
        csrf_reset = self._extract_csrf(html_form)

        res_reset = self.client.post(
            reset_path,
            data={
                "csrf_token": csrf_reset,
                "senha": "NovaSenhaBrevo2026!",
                "confirmar": "NovaSenhaBrevo2026!",
            },
            follow_redirects=False,
        )
        self.assertEqual(res_reset.status_code, 302)
        self.assertIn("/login", res_reset.headers["Location"])

        with self.client.session_transaction() as sess:
            self.assertNotIn("user_id", sess)

        self.assertTrue(check_password_hash(self.user.senha, "NovaSenhaBrevo2026!"))
        self.assertFalse(check_password_hash(self.user.senha, self.senha_inicial))

        # 5. Reutilização do mesmo link é bloqueada (uso único preservado)
        res_reuse = self.client.get(reset_path)
        self.assertEqual(res_reuse.status_code, 200)
        html_reuse = res_reuse.get_data(as_text=True)
        self.assertNotIn('id="redefinir-form"', html_reuse)
        self.assertIn("já foi utilizado", html_reuse.lower())


if __name__ == "__main__":
    unittest.main()
