import re
import unittest
from datetime import date
from unittest.mock import patch
from werkzeug.security import generate_password_hash, check_password_hash

from app import create_app
from app.config import TestingConfig
from app.models.user import User, Aluno
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService
from app.services.student_service import StudentService
from tests.csrf_helper import get_csrf_token


class PasswordManagementEtapa2TestCase(unittest.TestCase):
    """
    Suíte de testes automatizados da Etapa 2 — Autenticação e Gerenciamento de Senhas.
    Executa contra os repositórios em memória de teste (TestingConfig, sem alterar o PostgreSQL real).
    Valida:
    1. Fluxo completo de redefinição de senha via token assinado (GET/POST, estados válidos e inválidos).
    2. Segurança dos logs (zero vazamento de tokens brutos, senhas ou hashes).
    3. Padronização da senha mínima de 8 caracteres em todos os fluxos.
    4. Alteração de senha autenticada, preservação da sessão atual, revogação de outras sessões e CSRF.
    """

    def setUp(self):
        self.app = create_app(TestingConfig)
        self.client = self.app.test_client()

        UserRepository._TEST_USERS.clear()
        UserRepository._TEST_ALUNOS.clear()
        UserRepository._TEST_ID_SEQ = 1

        self.senha_inicial = "SenhaInicial123"
        self.user = User(
            id=1,
            nome="Lucas Andrade",
            email="lucas.andrade@teste.com",
            senha=generate_password_hash(self.senha_inicial),
            tipo="aluno",
            ativo=True,
        )
        UserRepository._TEST_USERS[1] = self.user

        self.aluno = Aluno(
            id=1,
            usuario_id=1,
            data_nascimento=date(1995, 8, 12),
            telefone="(11) 98888-1234",
            data_cadastro=date.today(),
            objetivo="Condicionamento físico",
            usuario=self.user,
        )
        UserRepository._TEST_ALUNOS[1] = self.aluno

    def _generate_reset_token(self, email: str):
        with self.app.app_context():
            return AuthService.generate_password_reset_token(email)

    def _extract_csrf_from_html(self, html: str) -> str:
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
        self.assertIsNotNone(match, "Campo csrf_token não encontrado no HTML renderizado.")
        return match.group(1)

    def _login_manual(self, client, email: str, senha: str):
        res_get = client.get("/login")
        self.assertEqual(res_get.status_code, 200)
        csrf_token = self._extract_csrf_from_html(res_get.get_data(as_text=True))
        return client.post(
            "/login",
            data={"email": email, "senha": senha, "csrf_token": csrf_token},
            follow_redirects=False,
        )

    # ------------------------------------------------------------------
    # 1. REDEFINIÇÃO DE SENHA VIA TOKEN
    # ------------------------------------------------------------------

    def test_01_redefinicao_token_valido_exibe_formulario_acessivel_com_csrf(self):
        """GET /redefinir-senha/<token> com token válido exibe formulário de nova senha com CSRF."""
        sucesso, _, token = self._generate_reset_token(self.user.email)
        self.assertTrue(sucesso)
        self.assertIsNotNone(token)

        res = self.client.get(f"/redefinir-senha/{token}")
        self.assertEqual(res.status_code, 200)
        self.assertIn("no-store", res.headers.get("Cache-Control", ""))
        html = res.get_data(as_text=True)

        self.assertIn('id="redefinir-form"', html)
        self.assertIn(f'action="/redefinir-senha/{token}"', html)
        self.assertIn('name="csrf_token"', html)
        self.assertIn('name="senha"', html)
        self.assertIn('name="confirmar"', html)
        self.assertIn('minlength="8"', html)
        self.assertIn("data-toggle-senha", html)
        self.assertIn("redefinir_senha.js", html)

    def test_02_redefinicao_token_invalido_bloqueia_formulario_e_post(self):
        """Token inválido/adulterado não exibe formulário de alteração e rejeita POST."""
        res_get = self.client.get("/redefinir-senha/token-invalido-forjado")
        self.assertEqual(res_get.status_code, 200)
        html_get = res_get.get_data(as_text=True)
        self.assertNotIn('id="redefinir-form"', html_get)
        self.assertIn("Link indisponível", html_get)
        self.assertIn("Solicitar nova recuperação", html_get)

        csrf_token = self._extract_csrf_from_html(html_get)
        hash_antes = self.user.senha

        res_post = self.client.post(
            "/redefinir-senha/token-invalido-forjado",
            data={
                "senha": "NovaSenhaValida123",
                "confirmar": "NovaSenhaValida123",
                "csrf_token": csrf_token,
            },
        )
        self.assertEqual(res_post.status_code, 400)
        self.assertIn("inválido ou corrompido", res_post.get_data(as_text=True).lower())
        self.assertEqual(self.user.senha, hash_antes)

    def test_03_redefinicao_token_expirado_rejeitado_no_get_e_post(self):
        """Token expirado (SignatureExpired real via URLSafeTimedSerializer) é bloqueado em GET e POST."""
        _, _, token = self._generate_reset_token(self.user.email)
        hash_antes = self.user.senha

        with patch.object(AuthService, "TOKEN_MAX_AGE_SECONDS", -1):
            res_get = self.client.get(f"/redefinir-senha/{token}")
            self.assertEqual(res_get.status_code, 200)
            html_get = res_get.get_data(as_text=True)
            self.assertNotIn('id="redefinir-form"', html_get)
            self.assertIn("expirou", html_get.lower())

            csrf_token = self._extract_csrf_from_html(html_get)
            res_post = self.client.post(
                f"/redefinir-senha/{token}",
                data={
                    "senha": "NovaSenhaValida123",
                    "confirmar": "NovaSenhaValida123",
                    "csrf_token": csrf_token,
                },
            )
            self.assertEqual(res_post.status_code, 400)
            self.assertIn("expirou", res_post.get_data(as_text=True).lower())
            self.assertEqual(self.user.senha, hash_antes)

    def test_04_redefinicao_rejeita_senha_menor_que_8_caracteres_e_confirmacao_divergente(self):
        """POST /redefinir-senha/<token> rejeita senha com 7 caracteres e confirmação divergente mantendo o formulário."""
        _, _, token = self._generate_reset_token(self.user.email)
        res_get = self.client.get(f"/redefinir-senha/{token}")
        csrf_token = self._extract_csrf_from_html(res_get.get_data(as_text=True))
        hash_antes = self.user.senha

        # 7 caracteres -> rejeitado
        res_curta = self.client.post(
            f"/redefinir-senha/{token}",
            data={
                "senha": "1234567",
                "confirmar": "1234567",
                "csrf_token": csrf_token,
            },
        )
        self.assertEqual(res_curta.status_code, 400)
        html_curta = res_curta.get_data(as_text=True)
        self.assertIn("pelo menos 8 caracteres", html_curta)
        self.assertIn('id="redefinir-form"', html_curta)
        self.assertEqual(self.user.senha, hash_antes)

        # Confirmação divergente -> rejeitado
        csrf_token2 = self._extract_csrf_from_html(html_curta)
        res_div = self.client.post(
            f"/redefinir-senha/{token}",
            data={
                "senha": "SenhaValida8",
                "confirmar": "OutraSenha99",
                "csrf_token": csrf_token2,
            },
        )
        self.assertEqual(res_div.status_code, 400)
        self.assertIn("não coincide", res_div.get_data(as_text=True))
        self.assertEqual(self.user.senha, hash_antes)

    def test_05_redefinicao_com_exatamente_8_caracteres_sucesso_sem_autologin_e_invalida_token(self):
        """
        Redefinição com senha de exatamente 8 caracteres:
        - Persiste novo hash seguro.
        - Redireciona para /login sem autenticar automaticamente.
        - Invalida o token após o uso (reuso bloqueado em GET e POST).
        - Senha antiga falha e nova senha autentica no login manual.
        """
        _, _, token = self._generate_reset_token(self.user.email)
        res_get = self.client.get(f"/redefinir-senha/{token}")
        csrf_token = self._extract_csrf_from_html(res_get.get_data(as_text=True))

        nova_senha_8 = "Abcd1234"  # exatamente 8 caracteres
        res_post = self.client.post(
            f"/redefinir-senha/{token}",
            data={
                "senha": nova_senha_8,
                "confirmar": nova_senha_8,
                "csrf_token": csrf_token,
            },
            follow_redirects=False,
        )
        self.assertEqual(res_post.status_code, 302)
        self.assertIn("/login", res_post.headers["Location"])

        # Usuário NÃO deve ser autenticado automaticamente
        with self.client.session_transaction() as sess:
            self.assertNotIn("user_id", sess)
            self.assertNotIn("auth_fingerprint", sess)
        res_painel = self.client.get("/aluno/painel", follow_redirects=False)
        self.assertEqual(res_painel.status_code, 302)
        self.assertIn("/login", res_painel.headers["Location"])

        # Novo hash persistido com segurança
        self.assertNotEqual(self.user.senha, nova_senha_8)
        self.assertTrue(check_password_hash(self.user.senha, nova_senha_8))
        self.assertFalse(check_password_hash(self.user.senha, self.senha_inicial))

        # Reutilização do token bloqueada em GET e POST
        res_reuso_get = self.client.get(f"/redefinir-senha/{token}")
        self.assertEqual(res_reuso_get.status_code, 200)
        html_reuso = res_reuso_get.get_data(as_text=True)
        self.assertNotIn('id="redefinir-form"', html_reuso)
        self.assertIn("já foi utilizado", html_reuso.lower())

        csrf_reuso = self._extract_csrf_from_html(html_reuso)
        res_reuso_post = self.client.post(
            f"/redefinir-senha/{token}",
            data={
                "senha": "TerceiraSenha999",
                "confirmar": "TerceiraSenha999",
                "csrf_token": csrf_reuso,
            },
        )
        self.assertEqual(res_reuso_post.status_code, 400)
        self.assertIn("já foi utilizado", res_reuso_post.get_data(as_text=True).lower())

        # Login manual: senha antiga rejeitada, nova senha de 8 chars aceita
        res_login_antiga = self._login_manual(self.client, self.user.email, self.senha_inicial)
        self.assertEqual(res_login_antiga.status_code, 200)
        self.assertIn("incorretos", res_login_antiga.get_data(as_text=True).lower())

        res_login_nova = self._login_manual(self.client, self.user.email, nova_senha_8)
        self.assertEqual(res_login_nova.status_code, 302)
        with self.client.session_transaction() as sess:
            self.assertEqual(sess.get("user_id"), self.user.id)

    def test_06_recuperacao_senha_nao_revela_existencia_de_email(self):
        """POST /recuperar-senha retorna a mesma resposta genérica para e-mail existente ou inexistente."""
        token_csrf_1 = get_csrf_token(self.client, self.app)
        res_existente = self.client.post(
            "/recuperar-senha",
            data={"email": self.user.email, "csrf_token": token_csrf_1},
            follow_redirects=True,
        )
        self.assertEqual(res_existente.status_code, 200)
        msg_existente = re.search(r'role="alert">\s*<div>([^<]+)</div>', res_existente.get_data(as_text=True))
        self.assertIsNotNone(msg_existente)

        token_csrf_2 = get_csrf_token(self.client, self.app)
        res_inexistente = self.client.post(
            "/recuperar-senha",
            data={"email": "nao.existe.jamais@teste.com", "csrf_token": token_csrf_2},
            follow_redirects=True,
        )
        self.assertEqual(res_inexistente.status_code, 200)
        msg_inexistente = re.search(r'role="alert">\s*<div>([^<]+)</div>', res_inexistente.get_data(as_text=True))
        self.assertIsNotNone(msg_inexistente)

        self.assertEqual(msg_existente.group(1).strip(), msg_inexistente.group(1).strip())

    # ------------------------------------------------------------------
    # 2. SEGURANÇA DOS LOGS (ZERO VAZAMENTO DE TOKENS, SENHAS E HASHES)
    # ------------------------------------------------------------------

    def test_07_logs_recuperacao_e_redefinicao_nao_vazam_token_senha_ou_hash(self):
        """
        Garante que logs de /recuperar-senha e /redefinir-senha/<token>:
        - Nunca registram o token bruto nem URLs com o token.
        - Nunca registram senhas em texto puro nem hashes de senha.
        - Continuam registrando eventos técnicos seguros para diagnóstico.
        """
        hash_inicial = self.user.senha
        captured_tokens = []
        orig_gen = AuthService.generate_password_reset_token

        def spy_gen(email):
            res = orig_gen(email)
            if res[2]:
                captured_tokens.append(res[2])
            return res

        csrf_token = get_csrf_token(self.client, self.app)
        with patch.object(AuthService, "generate_password_reset_token", side_effect=spy_gen):
            with self.assertLogs("app", level="INFO") as cm_rec:
                res_rec = self.client.post(
                    "/recuperar-senha",
                    data={"email": self.user.email, "csrf_token": csrf_token},
                    follow_redirects=False,
                )
        self.assertEqual(res_rec.status_code, 302)
        self.assertEqual(len(captured_tokens), 1)
        token_gerado = captured_tokens[0]

        logs_rec = "\n".join(cm_rec.output)
        self.assertIn("Evento de recuperação de senha", logs_rec)
        self.assertNotIn(token_gerado, logs_rec)
        self.assertNotIn("/redefinir-senha/", logs_rec)
        self.assertNotIn(self.senha_inicial, logs_rec)
        self.assertNotIn(hash_inicial, logs_rec)

        # Agora executa a redefinição e inspeciona logs
        res_get = self.client.get(f"/redefinir-senha/{token_gerado}")
        csrf_reset = self._extract_csrf_from_html(res_get.get_data(as_text=True))
        nova_senha_secreta = "SegredoSuperConfidencial#2026"

        with self.assertLogs("app", level="INFO") as cm_reset:
            res_reset = self.client.post(
                f"/redefinir-senha/{token_gerado}",
                data={
                    "senha": nova_senha_secreta,
                    "confirmar": nova_senha_secreta,
                    "csrf_token": csrf_reset,
                },
                follow_redirects=False,
            )
        self.assertEqual(res_reset.status_code, 302)

        hash_novo = self.user.senha
        logs_reset = "\n".join(cm_reset.output)
        self.assertIn("redefinição de senha", logs_reset.lower())
        self.assertNotIn(token_gerado, logs_reset)
        self.assertNotIn(nova_senha_secreta, logs_reset)
        self.assertNotIn(hash_inicial, logs_reset)
        self.assertNotIn(hash_novo, logs_reset)

    def test_08_logs_alteracao_senha_autenticada_nao_vazam_senha_ou_hash(self):
        """Garante que a alteração de senha autenticada registra apenas log técnico seguro."""
        res_login = self._login_manual(self.client, self.user.email, self.senha_inicial)
        self.assertEqual(res_login.status_code, 302)

        res_perfil = self.client.get("/aluno/perfil")
        csrf_token = self._extract_csrf_from_html(res_perfil.get_data(as_text=True))
        hash_antes = self.user.senha
        nova_senha = "MinhaNovaSenha!987"

        with self.assertLogs("app", level="INFO") as cm:
            res_post = self.client.post(
                "/aluno/alterar-senha",
                data={
                    "senha_atual": self.senha_inicial,
                    "nova_senha": nova_senha,
                    "confirmar_senha": nova_senha,
                    "csrf_token": csrf_token,
                },
                follow_redirects=False,
            )
        self.assertEqual(res_post.status_code, 302)

        logs = "\n".join(cm.output)
        self.assertIn("alterada com sucesso", logs)
        self.assertNotIn(self.senha_inicial, logs)
        self.assertNotIn(nova_senha, logs)
        self.assertNotIn(hash_antes, logs)
        self.assertNotIn(self.user.senha, logs)

    # ------------------------------------------------------------------
    # 3. ALTERAÇÃO DE SENHA AUTENTICADA, MÍNIMO DE 8 CHARS E SESSÕES
    # ------------------------------------------------------------------

    def test_09_alteracao_senha_autenticada_regras_minimo_8_e_perfil_html(self):
        """
        Valida a padronização para mínimo de 8 caracteres no serviço, na rota e no template perfil.html,
        rejeitando 7 caracteres e aceitando exatamente 8 caracteres.
        """
        # Serviço direto: 7 caracteres rejeitado
        with self.app.app_context():
            ok_7, msg_7 = StudentService.alterar_senha(self.user.id, self.senha_inicial, "1234567", "1234567")
        self.assertFalse(ok_7)
        self.assertIn("pelo menos 8 caracteres", msg_7)

        # Login manual
        res_login = self._login_manual(self.client, self.user.email, self.senha_inicial)
        self.assertEqual(res_login.status_code, 302)

        # Verifica indicação de 8 caracteres e preservação do formulário em /aluno/perfil
        res_perfil = self.client.get("/aluno/perfil")
        self.assertEqual(res_perfil.status_code, 200)
        html_perfil = res_perfil.get_data(as_text=True)
        self.assertIn("pelo menos 8 caracteres", html_perfil)
        self.assertNotIn("pelo menos 6 caracteres", html_perfil)
        self.assertIn('id="nova_senha" name="nova_senha" minlength="8"', html_perfil)
        self.assertIn('id="confirmar_senha" name="confirmar_senha" minlength="8"', html_perfil)

        # Rota POST com 7 caracteres -> rejeitado
        csrf_1 = self._extract_csrf_from_html(html_perfil)
        res_7 = self.client.post(
            "/aluno/alterar-senha",
            data={
                "senha_atual": self.senha_inicial,
                "nova_senha": "Abcd123",
                "confirmar_senha": "Abcd123",
                "csrf_token": csrf_1,
            },
            follow_redirects=True,
        )
        self.assertEqual(res_7.status_code, 200)
        self.assertIn("pelo menos 8 caracteres", res_7.get_data(as_text=True))
        self.assertTrue(check_password_hash(self.user.senha, self.senha_inicial))

        # Rota POST com exatamente 8 caracteres -> aceito
        csrf_2 = self._extract_csrf_from_html(res_7.get_data(as_text=True))
        nova_8 = "Nova1234"
        res_8 = self.client.post(
            "/aluno/alterar-senha",
            data={
                "senha_atual": self.senha_inicial,
                "nova_senha": nova_8,
                "confirmar_senha": nova_8,
                "csrf_token": csrf_2,
            },
            follow_redirects=True,
        )
        self.assertEqual(res_8.status_code, 200)
        self.assertIn("Senha alterada com sucesso!", res_8.get_data(as_text=True))
        self.assertTrue(check_password_hash(self.user.senha, nova_8))
        self.assertFalse(check_password_hash(self.user.senha, self.senha_inicial))

    def test_10_alteracao_senha_preserva_sessao_atual_invalida_outras_e_mantem_csrf(self):
        """
        Valida fluxo completo real (login manual em 2 clientes distintos):
        - Cliente A altera a senha.
        - Cliente A continua autenticado com novo HMAC-SHA256 fingerprint e CSRF funcional.
        - Cliente B tem sessão revogada imediatamente.
        - Novo login rejeita senha antiga e aceita nova senha.
        """
        client_a = self.app.test_client()
        client_b = self.app.test_client()

        self.assertEqual(self._login_manual(client_a, self.user.email, self.senha_inicial).status_code, 302)
        self.assertEqual(self._login_manual(client_b, self.user.email, self.senha_inicial).status_code, 302)

        self.assertEqual(client_a.get("/aluno/painel").status_code, 200)
        self.assertEqual(client_b.get("/aluno/painel").status_code, 200)

        with client_a.session_transaction() as sess_a_antes:
            fp_antigo = sess_a_antes.get("auth_fingerprint")
        self.assertEqual(len(fp_antigo), 64)

        # Cliente A altera senha via formulário com CSRF real
        html_perfil = client_a.get("/aluno/perfil").get_data(as_text=True)
        csrf_a = self._extract_csrf_from_html(html_perfil)
        nova_senha = "NovaSenhaForte#88"

        res_troca = client_a.post(
            "/aluno/alterar-senha",
            data={
                "senha_atual": self.senha_inicial,
                "nova_senha": nova_senha,
                "confirmar_senha": nova_senha,
                "csrf_token": csrf_a,
            },
            follow_redirects=True,
        )
        self.assertEqual(res_troca.status_code, 200)
        self.assertIn("Senha alterada com sucesso!", res_troca.get_data(as_text=True))

        # 1. Sessão A continua autenticada e com novo fingerprint HMAC-SHA256
        with self.app.app_context():
            fp_esperado = AuthService.get_password_fingerprint(self.user.senha)
        with client_a.session_transaction() as sess_a_depois:
            self.assertEqual(sess_a_depois.get("user_id"), self.user.id)
            fp_novo = sess_a_depois.get("auth_fingerprint")
            self.assertEqual(len(fp_novo), 64)
            self.assertNotEqual(fp_novo, fp_antigo)
            self.assertEqual(fp_novo, fp_esperado)

        self.assertEqual(client_a.get("/aluno/painel").status_code, 200)

        # 2. CSRF continua funcionando na sessão A após alteração de senha (ex.: atualização de perfil)
        csrf_a_pos = self._extract_csrf_from_html(client_a.get("/aluno/perfil").get_data(as_text=True))
        res_perfil_post = client_a.post(
            "/aluno/perfil",
            data={
                "telefone": "(11) 97777-4321",
                "data_nascimento": "1995-08-12",
                "objetivo": "Muay Thai avançado",
                "csrf_token": csrf_a_pos,
            },
            follow_redirects=True,
        )
        self.assertEqual(res_perfil_post.status_code, 200)
        self.assertIn("Perfil atualizado com sucesso!", res_perfil_post.get_data(as_text=True))

        # 3. Sessão B é invalidada imediatamente
        res_b = client_b.get("/aluno/painel", follow_redirects=False)
        self.assertEqual(res_b.status_code, 302)
        self.assertIn("/login", res_b.headers["Location"])
        with client_b.session_transaction() as sess_b:
            self.assertNotIn("user_id", sess_b)
            self.assertNotIn("auth_fingerprint", sess_b)

        # 4. Novo cliente C: senha antiga falha, nova senha autentica
        client_c = self.app.test_client()
        res_c_old = self._login_manual(client_c, self.user.email, self.senha_inicial)
        self.assertEqual(res_c_old.status_code, 200)
        self.assertIn("incorretos", res_c_old.get_data(as_text=True).lower())

        res_c_new = self._login_manual(client_c, self.user.email, nova_senha)
        self.assertEqual(res_c_new.status_code, 302)
        self.assertEqual(client_c.get("/aluno/painel").status_code, 200)

    def test_11_alteracao_senha_rejeita_sem_csrf_e_rejeita_confirmacao_e_senha_atual_incorreta(self):
        """Valida proteção CSRF e rejeição de senha atual errada / confirmação divergente na alteração autenticada."""
        self.assertEqual(self._login_manual(self.client, self.user.email, self.senha_inicial).status_code, 302)
        hash_original = self.user.senha

        # Sem CSRF -> 400 amigável
        res_no_csrf = self.client.post(
            "/aluno/alterar-senha",
            data={
                "senha_atual": self.senha_inicial,
                "nova_senha": "NovaSenhaValida88",
                "confirmar_senha": "NovaSenhaValida88",
            },
        )
        self.assertEqual(res_no_csrf.status_code, 400)
        self.assertIn("Sessão ou formulário expirado", res_no_csrf.get_data(as_text=True))
        self.assertEqual(self.user.senha, hash_original)

        # Senha atual incorreta -> rejeitada
        csrf_1 = self._extract_csrf_from_html(self.client.get("/aluno/perfil").get_data(as_text=True))
        res_err = self.client.post(
            "/aluno/alterar-senha",
            data={
                "senha_atual": "SenhaErrada999",
                "nova_senha": "NovaSenhaValida88",
                "confirmar_senha": "NovaSenhaValida88",
                "csrf_token": csrf_1,
            },
            follow_redirects=True,
        )
        self.assertEqual(res_err.status_code, 200)
        self.assertIn("senha atual informada está incorreta", res_err.get_data(as_text=True).lower())
        self.assertEqual(self.user.senha, hash_original)

        # Confirmação divergente -> rejeitada
        csrf_2 = self._extract_csrf_from_html(res_err.get_data(as_text=True))
        res_div = self.client.post(
            "/aluno/alterar-senha",
            data={
                "senha_atual": self.senha_inicial,
                "nova_senha": "NovaSenhaValida88",
                "confirmar_senha": "OutraSenhaValida99",
                "csrf_token": csrf_2,
            },
            follow_redirects=True,
        )
        self.assertEqual(res_div.status_code, 200)
        self.assertIn("confirmação da nova senha não confere", res_div.get_data(as_text=True).lower())
        self.assertEqual(self.user.senha, hash_original)


if __name__ == "__main__":
    unittest.main()
