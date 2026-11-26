import re
import unittest
from datetime import date, timedelta
from decimal import Decimal
from werkzeug.security import generate_password_hash

from app import create_app
from app.config import TestingConfig
from app.models.user import User, Aluno
from app.models.academy import Plano, Modalidade, OpcaoPagamento
from app.models.enrollment import Matricula, MatriculaModalidade
from app.models.payment import Pagamento
from app.repositories.user_repository import UserRepository
from app.repositories.enrollment_repository import EnrollmentRepository
from app.repositories.payment_repository import PaymentRepository
from app.repositories.plan_repository import PlanRepository
from app.services.auth_service import AuthService
from app.services.enrollment_service import EnrollmentService
from app.services.payment_service import PaymentService
from tests.csrf_helper import get_csrf_token


class NavigationCardsAndEnrollmentTestCase(unittest.TestCase):
    """
    Suíte de testes automatizados para validar:
    1. Navbar inteligente e adaptativa conforme o estado da matrícula (visitante, sem matrícula, ativa, pendente).
    2. Identificação da página ativa na navbar com classe 'active' e 'aria-current="page"'.
    3. Cards de planos na home com transporte do slug para visitantes e alunos, exibição monetária com vírgula e teaser de benefícios.
    4. Garantia estrita de login manual: cadastro não autentica e preserva a intenção de contratação.
    5. Compatibilidade entre condição comercial (parcelamento) e forma de pagamento demonstrativa (cartão de crédito).
    6. Rejeição de formas não oferecidas e tratamento seguro de exceções sem vazamento de str(e).
    7. Matrícula ativa imediata com parcelas pendentes e modalidades liberadas.
    """

    def setUp(self):
        self.app = create_app(TestingConfig)
        self.client = self.app.test_client()
        self.ctx = self.app.test_request_context()
        self.ctx.push()

        # Limpeza de fixtures em memória
        UserRepository._TEST_USERS.clear()
        UserRepository._TEST_ALUNOS.clear()
        EnrollmentRepository._TEST_MATRICULAS.clear()
        EnrollmentRepository._TEST_MATRICULA_MODALIDADES.clear()
        PaymentRepository._TEST_PAGAMENTOS.clear()

        UserRepository._TEST_ID_SEQ = 1
        EnrollmentRepository._TEST_ID_SEQ = 1
        PaymentRepository._TEST_ID_SEQ = 1

        # Aluno de teste padrão
        self.user_aluno = User(
            id=1,
            nome="Carlos Oliveira",
            email="carlos@teste.com",
            senha=generate_password_hash("SenhaForte123"),
            tipo="aluno",
            ativo=True
        )
        UserRepository._TEST_USERS[1] = self.user_aluno

        self.aluno = Aluno(
            id=1,
            usuario_id=1,
            data_nascimento=date(1995, 4, 20),
            telefone="(11) 98765-4321",
            data_cadastro=date.today(),
            objetivo="Boxe e condicionamento",
            usuario=self.user_aluno
        )
        UserRepository._TEST_ALUNOS[1] = self.aluno

    def tearDown(self):
        self.ctx.pop()

    def _login_client(self, client, user):
        """Inicia sessão autenticada com fingerprint e token CSRF válidos."""
        with client.session_transaction() as sess:
            sess["user_id"] = user.id
            sess["user_nome"] = user.nome
            sess["user_email"] = user.email
            sess["user_tipo"] = user.tipo
            sess["auth_fingerprint"] = AuthService.get_password_fingerprint(user.senha)

    @staticmethod
    def _extract_csrf(html: str) -> str:
        m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
        assert m is not None, "Token CSRF não localizado no HTML"
        return m.group(1)

    @staticmethod
    def _extract_navbar(html: str) -> str:
        m = re.search(r'<nav\b[^>]*class="[^"]*navbar[^"]*"[^>]*>(.*?)</nav>', html, re.DOTALL)
        if m:
            return m.group(1)
        return html

    # -------------------------------------------------------------
    # 1. TESTES DA NAVBAR INTELIGENTE
    # -------------------------------------------------------------

    def test_01_navbar_visitante_opcoes_institucionais(self):
        """Visitante visualiza opções institucionais e botões de entrar/cadastrar na navbar."""
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        self.assertIn("Início", html)
        self.assertIn("Planos", html)
        self.assertIn("Modalidades", html)
        self.assertIn("Aula experimental", html)
        self.assertIn("Sobre nós", html)
        self.assertIn("Matricule-se", html)
        self.assertIn("Sou aluno", html)

        # Não deve exibir links exclusivos de alunos autenticados
        self.assertNotIn("Meu Painel", html)
        self.assertNotIn("Minha Matrícula", html)
        self.assertNotIn("Meu Perfil", html)
        self.assertNotIn('action="/logout"', html)

    def test_02_navbar_aluno_sem_matricula_exibe_contratar_plano(self):
        """Aluno autenticado sem matrícula ativa vê 'Meu Painel', 'Meu Perfil', 'Contratar plano' e 'Sair' na navbar."""
        self._login_client(self.client, self.user_aluno)
        res = self.client.get("/aluno/painel")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        navbar = self._extract_navbar(html)

        self.assertIn("Meu Painel", navbar)
        self.assertIn("Meu Perfil", navbar)
        self.assertIn("Contratar plano", navbar)
        self.assertIn('action="/logout"', navbar)

        # Não deve exibir "Minha Matrícula" na navbar pois o aluno ainda não possui matrícula
        self.assertNotIn("Minha Matrícula", navbar)

    def test_03_navbar_aluno_com_matricula_ativa_exibe_minha_matricula(self):
        """Aluno com matrícula ativa visualiza 'Minha Matrícula' e NÃO vê 'Contratar plano' na navbar."""
        self._login_client(self.client, self.user_aluno)

        plano = PlanRepository.get_by_slug("essencial")
        mat_ativa = Matricula(
            id=10,
            aluno_id=1,
            plano_id=plano.id if plano else 1,
            data_inicio=date.today(),
            data_fim=date.today() + timedelta(days=30),
            status="ativa",
            quantidade_parcelas=1,
            valor_cobranca=Decimal("79.90"),
            valor_total_contratado=Decimal("79.90"),
            plano=plano
        )
        EnrollmentRepository._TEST_MATRICULAS[10] = mat_ativa

        res = self.client.get("/aluno/painel")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        navbar = self._extract_navbar(html)

        self.assertIn("Meu Painel", navbar)
        self.assertIn("Minha Matrícula", navbar)
        self.assertIn("Meu Perfil", navbar)
        self.assertIn('action="/logout"', navbar)

        # Não deve induzir a criar segunda contratação na navbar
        self.assertNotIn("Contratar plano", navbar)

    def test_04_navbar_aluno_com_matricula_pendente_exibe_minha_matricula(self):
        """Aluno com matrícula pendente de pagamento vê opção para acompanhar sua matrícula na navbar."""
        self._login_client(self.client, self.user_aluno)

        plano = PlanRepository.get_by_slug("perfomance")
        mat_pendente = Matricula(
            id=11,
            aluno_id=1,
            plano_id=plano.id if plano else 2,
            data_inicio=date.today(),
            data_fim=date.today() + timedelta(days=30),
            status="pendente",
            quantidade_parcelas=1,
            valor_cobranca=Decimal("109.90"),
            valor_total_contratado=Decimal("109.90"),
            plano=plano
        )
        EnrollmentRepository._TEST_MATRICULAS[11] = mat_pendente

        res = self.client.get("/aluno/painel")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        navbar = self._extract_navbar(html)

        self.assertIn("Meu Painel", navbar)
        self.assertIn("Minha Matrícula", navbar)
        self.assertNotIn("Contratar plano", navbar)

    def test_05_navbar_destaque_ativo_e_aria_current_nas_rotas(self):
        """Valida que a rota atual recebe a classe 'active' e o atributo 'aria-current=\"page\"'."""
        # 1. Página inicial
        res_home = self.client.get("/")
        html_home = res_home.get_data(as_text=True)
        self.assertRegex(html_home, r'<a[^>]*class="[^"]*nav-link[^"]*active[^"]*"[^>]*href="/"[^>]*aria-current="page">Início</a>')

        # 2. Planos
        res_planos = self.client.get("/planos")
        html_planos = res_planos.get_data(as_text=True)
        self.assertRegex(html_planos, r'<a[^>]*class="[^"]*nav-link[^"]*active[^"]*"[^>]*href="/planos"[^>]*aria-current="page">Planos</a>')

        # 3. Modalidades
        res_mod = self.client.get("/modalidades")
        html_mod = res_mod.get_data(as_text=True)
        self.assertRegex(html_mod, r'<a[^>]*class="[^"]*nav-link[^"]*active[^"]*"[^>]*href="/modalidades"[^>]*aria-current="page">Modalidades</a>')

        # 4. Aula Experimental
        res_aula = self.client.get("/aula-experimental")
        html_aula = res_aula.get_data(as_text=True)
        self.assertRegex(html_aula, r'<a[^>]*class="[^"]*nav-link[^"]*active[^"]*"[^>]*href="/aula-experimental"[^>]*aria-current="page">Aula experimental</a>')

        # 5. Sobre nós
        res_sobre = self.client.get("/sobre")
        html_sobre = res_sobre.get_data(as_text=True)
        self.assertRegex(html_sobre, r'<a[^>]*class="[^"]*nav-link[^"]*active[^"]*"[^>]*href="/sobre"[^>]*aria-current="page">Sobre nós</a>')

        # 6. Painel (autenticado)
        self._login_client(self.client, self.user_aluno)
        res_painel = self.client.get("/aluno/painel")
        html_painel = res_painel.get_data(as_text=True)
        self.assertRegex(html_painel, r'<a[^>]*class="[^"]*nav-link[^"]*active[^"]*"[^>]*href="/aluno/painel"[^>]*aria-current="page">Meu Painel</a>')

        # 7. Perfil (autenticado)
        res_perfil = self.client.get("/aluno/perfil")
        html_perfil = res_perfil.get_data(as_text=True)
        self.assertRegex(html_perfil, r'<a[^>]*class="[^"]*nav-link[^"]*active[^"]*"[^>]*href="/aluno/perfil"[^>]*aria-current="page">Meu Perfil</a>')

    # -------------------------------------------------------------
    # 2. TESTES DOS CARDS DE PLANOS NA HOME
    # -------------------------------------------------------------

    def test_06_cards_home_visitante_transporta_slug_e_formata_preco(self):
        """Cards da home direcionam visitante para /cadastro?plano=<slug> com preços com vírgula e teaser de benefícios."""
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Preços com R$ e vírgula decimal
        self.assertIn("R$ 79,90", html)
        self.assertIn("R$ 109,90", html)
        self.assertIn("R$ 139,90", html)

        # CTAs com slug para cadastro
        self.assertIn('href="/cadastro?plano=essencial"', html)
        self.assertIn('href="/cadastro?plano=perfomance"', html)
        self.assertIn('href="/cadastro?plano=premium"', html)

        # Teaser de benefícios organizado e acessível sem contador artificial
        self.assertIn("plan-benefits--teaser", html)
        self.assertIn("benefit-teaser-item", html)
        self.assertNotIn("benefícios inclusos", html)
        self.assertNotIn("plan-benefits-badge", html)

    def test_07_cards_home_aluno_sem_matricula_direciona_para_contratar(self):
        """Aluno autenticado sem matrícula vê CTA nos cards da home direcionando direto para /contratar/<slug>."""
        self._login_client(self.client, self.user_aluno)
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        self.assertIn('href="/contratar/essencial"', html)
        self.assertIn('href="/contratar/perfomance"', html)
        self.assertIn('href="/contratar/premium"', html)

    def test_08_cards_home_aluno_com_matricula_ativa_direciona_ao_painel(self):
        """Aluno com matrícula ativa vê nos cards da home botão direcionando para o painel, evitando duplicidade."""
        self._login_client(self.client, self.user_aluno)
        mat_ativa = Matricula(
            id=12,
            aluno_id=1,
            plano_id=1,
            data_inicio=date.today(),
            data_fim=date.today() + timedelta(days=30),
            status="ativa"
        )
        EnrollmentRepository._TEST_MATRICULAS[12] = mat_ativa

        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Direciona para o painel
        self.assertIn('href="/aluno/painel"', html)
        self.assertIn("Ver meu painel", html)
        # Não oferece contratação direta
        self.assertNotIn('href="/contratar/essencial"', html)

    # -------------------------------------------------------------
    # 3. TESTES DE CADASTRO E LOGIN MANUAL
    # -------------------------------------------------------------

    def test_09_cadastro_nao_autentica_e_exige_login_manual(self):
        """Validação estrita de negócio: cadastro cria a conta mas NÃO autentica o usuário (exige login manual)."""
        token = get_csrf_token(self.client, self.app)

        res_cad = self.client.post("/cadastro", data={
            "csrf_token": token,
            "nome": "Mariana Santos",
            "email": "mariana@teste.com",
            "telefone": "(11) 98888-2222",
            "data_nascimento": "1998-05-12",
            "senha": "SenhaMariana123!",
            "confirmar": "SenhaMariana123!",
            "plano": "premium",
            "modalidade": "boxe",
            "objetivo": "Condicionamento físico"
        }, follow_redirects=False)

        # Redireciona para /login informando next
        self.assertEqual(res_cad.status_code, 302)
        self.assertIn("/login", res_cad.headers["Location"])
        self.assertIn("next=/contratar/premium", res_cad.headers["Location"])

        # Sessão NÃO possui user_id autenticado!
        with self.client.session_transaction() as sess:
            self.assertNotIn("user_id", sess)
            self.assertNotIn("auth_fingerprint", sess)
            # Intenção de contratação preservada de forma vinculada
            self.assertEqual(sess.get("pending_plan_slug"), "premium")
            self.assertIsNotNone(sess.get("pending_plan_user_id"))

        # Segue para a tela de login
        res_login_page = self.client.get(res_cad.headers["Location"])
        self.assertEqual(res_login_page.status_code, 200)
        html_login = res_login_page.get_data(as_text=True)
        csrf_login = self._extract_csrf(html_login)

        # Usuário preenche manualmente suas credenciais
        res_login = self.client.post("/login", data={
            "csrf_token": csrf_login,
            "next": "/contratar/premium",
            "email": "mariana@teste.com",
            "senha": "SenhaMariana123!"
        }, follow_redirects=False)

        # Autentica e encaminha para a contratação do plano pretendido
        self.assertEqual(res_login.status_code, 302)
        self.assertEqual(res_login.headers["Location"], "/contratar/premium")

        # Agora sim a sessão possui autenticação ativa com fingerprint HMAC
        with self.client.session_transaction() as sess:
            self.assertIsNotNone(sess.get("user_id"))
            self.assertEqual(sess.get("user_tipo"), "aluno")
            self.assertIn("auth_fingerprint", sess)

    def test_10_tentativa_login_invalida_nao_perde_intencao_de_contratacao(self):
        """Tentativa de login com senha errada preserva a intenção de contratação para a próxima tentativa."""
        token = get_csrf_token(self.client, self.app)
        self.client.post("/cadastro", data={
            "csrf_token": token,
            "nome": "Renato Silva",
            "email": "renato@teste.com",
            "telefone": "(11) 97777-3333",
            "data_nascimento": "1994-03-10",
            "senha": "SenhaRenato123!",
            "confirmar": "SenhaRenato123!",
            "plano": "essencial",
            "modalidade": "musculacao"
        }, follow_redirects=False)

        # Primeira tentativa de login com senha incorreta
        token_login1 = get_csrf_token(self.client, self.app)
        res_falha = self.client.post("/login", data={
            "csrf_token": token_login1,
            "next": "/contratar/essencial",
            "email": "renato@teste.com",
            "senha": "SenhaErrada999"
        }, follow_redirects=False)
        self.assertEqual(res_falha.status_code, 200)

        # A intenção do plano continua preservada na sessão
        with self.client.session_transaction() as sess:
            self.assertEqual(sess.get("pending_plan_slug"), "essencial")

        # Segunda tentativa com senha correta -> autentica e encaminha para contratação
        token_login2 = get_csrf_token(self.client, self.app)
        res_sucesso = self.client.post("/login", data={
            "csrf_token": token_login2,
            "next": "/contratar/essencial",
            "email": "renato@teste.com",
            "senha": "SenhaRenato123!"
        }, follow_redirects=False)
        self.assertEqual(res_sucesso.status_code, 302)
        self.assertEqual(res_sucesso.headers["Location"], "/contratar/essencial")

    # -------------------------------------------------------------
    # 4. TESTES DE COMPATIBILIDADE E FORMAS DE PAGAMENTO
    # -------------------------------------------------------------

    def test_11_opcao_parcelada_exige_cartao_credito_e_rejeita_pix_ou_boleto(self):
        """Opção com múltiplas parcelas exige cartão de crédito e rejeita PIX ou boleto com mensagem explicativa."""
        # Tentativa 1: 12x no PIX -> deve falhar
        sucesso1, mat1, msg1 = EnrollmentService.contratar_plano_demonstrativo(
            aluno_id=1,
            plano_slug="anual",
            opcao_pagamento_id=5,  # 12 parcelas mensais sem juros
            forma_pagamento="pix"
        )
        self.assertFalse(sucesso1)
        self.assertIsNone(mat1)
        self.assertIn("Cartão de Crédito", msg1)

        # Tentativa 2: 12x no Boleto -> deve falhar
        sucesso2, mat2, msg2 = EnrollmentService.contratar_plano_demonstrativo(
            aluno_id=1,
            plano_slug="anual",
            opcao_pagamento_id=5,
            forma_pagamento="boleto"
        )
        self.assertFalse(sucesso2)
        self.assertIsNone(mat2)
        self.assertIn("Cartão de Crédito", msg2)

        # Tentativa 3: 12x no Cartão de Crédito -> sucesso absoluto
        sucesso3, mat3, msg3 = EnrollmentService.contratar_plano_demonstrativo(
            aluno_id=1,
            plano_slug="anual",
            opcao_pagamento_id=5,
            forma_pagamento="cartao_credito"
        )
        self.assertTrue(sucesso3)
        self.assertIsNotNone(mat3)
        self.assertEqual(mat3.status, "ativa")
        self.assertEqual(mat3.quantidade_parcelas, 12)

    def test_12_formas_de_pagamento_nao_ofertadas_sao_rejeitadas(self):
        """Formas não demonstrativas (ex: 'dinheiro', 'outro', 'transferencia') são rejeitadas pelo serviço."""
        for forma_invalida in ("dinheiro", "outro", "transferencia", "bitcoin"):
            sucesso, mat, msg = EnrollmentService.contratar_plano_demonstrativo(
                aluno_id=1,
                plano_slug="essencial",
                opcao_pagamento_id=1,
                forma_pagamento=forma_invalida
            )
            self.assertFalse(sucesso)
            self.assertIsNone(mat)
            self.assertIn("não permitida", msg)

    def test_13_matrcula_ativa_com_parcelas_pendentes_e_modalidades_associadas(self):
        """Confirma que a contratação cria matrícula 'ativa', parcelas 'pendente' e associa modalidades."""
        sucesso, matricula, msg = EnrollmentService.contratar_plano_demonstrativo(
            aluno_id=1,
            plano_slug="perfomance",
            opcao_pagamento_id=2,  # Perfomance mensal
            forma_pagamento="pix"
        )
        self.assertTrue(sucesso)
        self.assertIsNotNone(matricula)
        self.assertEqual(matricula.status, "ativa")

        # Modalidades associadas ao plano contratado
        self.assertTrue(len(matricula.modalidades) > 0)

        # Parcelas devem permanecer exclusivamente com status 'pendente'
        parcelas = PaymentService.listar_pagamentos_por_matricula(matricula.id)
        self.assertTrue(len(parcelas) >= 1)
        for p in parcelas:
            self.assertEqual(p.status, "pendente")
            self.assertIsNone(p.pagamento_data)

    # -------------------------------------------------------------
    # 5. TESTES DE DESFOQUE PERMANENTE E CTAS DINÂMICAS
    # -------------------------------------------------------------

    def test_14_cards_desfoque_permanente_css(self):
        """Valida que o CSS dos cards mantém o desfoque permanente sem regras de hover/foco para revelação."""
        with open("app/static/css/style.css", "r", encoding="utf-8") as f:
            css = f.read()

        # O desfoque permanente existe
        self.assertIn("filter: blur(1px)", css)
        self.assertIn("opacity: 0.55", css)

        # Não deve haver regra de hover ou focus-within para revelar itens desfocados
        self.assertNotIn(":hover .plan-benefits--teaser .benefit-teaser-item", css)
        self.assertNotIn(":focus-within .plan-benefits--teaser .benefit-teaser-item", css)

        # Não deve haver badge de contagem artificial
        self.assertNotIn(".plan-benefits-badge", css)

    def test_15_modalidades_cta_visitante(self):
        """Página de modalidades exibe convite ao cadastro para visitantes."""
        res = self.client.get("/modalidades")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        self.assertIn("Vamos começar?", html)
        self.assertIn("Faça seu cadastro e dê o primeiro passo na sua jornada.", html)
        self.assertIn('href="/cadastro"', html)
        self.assertIn("Quero me cadastrar", html)

    def test_16_modalidades_cta_aluno_sem_matricula(self):
        """Página de modalidades substitui cadastro por planos para aluno sem matrícula."""
        self._login_client(self.client, self.user_aluno)
        res = self.client.get("/modalidades")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        self.assertIn("Escolha seu plano e comece a treinar.", html)
        self.assertIn("Confira os planos disponíveis e encontre a melhor opção para sua jornada.", html)
        self.assertIn('href="/planos"', html)
        self.assertIn("Ver planos", html)

        # Não deve oferecer cadastro a usuário autenticado
        self.assertNotIn("Vamos começar?", html)
        self.assertNotIn("Quero me cadastrar", html)
        self.assertNotIn('href="/cadastro"', html)

    def test_17_modalidades_cta_aluno_com_matricula_ativa(self):
        """Página de modalidades exibe atalho para o painel para aluno com matrícula ativa."""
        self._login_client(self.client, self.user_aluno)
        mat_ativa = Matricula(
            id=20,
            aluno_id=1,
            plano_id=1,
            data_inicio=date.today(),
            data_fim=date.today() + timedelta(days=30),
            status="ativa",
            quantidade_parcelas=1,
            valor_cobranca=Decimal("79.90"),
            valor_total_contratado=Decimal("79.90")
        )
        EnrollmentRepository._TEST_MATRICULAS[20] = mat_ativa

        res = self.client.get("/modalidades")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        self.assertIn("Sua jornada continua aqui.", html)
        self.assertIn("Acesse sua área do aluno e acompanhe sua evolução na FightAcademy.", html)
        self.assertIn('href="/aluno/painel"', html)
        self.assertIn("Acessar meu painel", html)

        self.assertNotIn('href="/cadastro"', html)
        self.assertNotIn("Quero me cadastrar", html)

    def test_18_modalidades_cta_aluno_com_matricula_pendente(self):
        """Página de modalidades exibe atalho de acompanhamento para aluno com matrícula pendente."""
        self._login_client(self.client, self.user_aluno)
        mat_pendente = Matricula(
            id=21,
            aluno_id=1,
            plano_id=2,
            data_inicio=date.today(),
            data_fim=date.today() + timedelta(days=30),
            status="pendente",
            quantidade_parcelas=1,
            valor_cobranca=Decimal("109.90"),
            valor_total_contratado=Decimal("109.90")
        )
        EnrollmentRepository._TEST_MATRICULAS[21] = mat_pendente

        res = self.client.get("/modalidades")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        self.assertIn("Acompanhe sua matrícula.", html)
        self.assertIn('href="/minha-matricula"', html)
        self.assertIn("Acompanhar matrícula", html)

        self.assertNotIn('href="/cadastro"', html)
        self.assertNotIn("Quero me cadastrar", html)

    def test_19_home_ctas_aluno_sem_matricula(self):
        """Home substitui todos os CTAs de cadastro por planos para aluno autenticado sem matrícula."""
        self._login_client(self.client, self.user_aluno)
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Hero
        self.assertIn("Escolha seu plano e comece a treinar", html)
        self.assertIn('href="/planos"', html)
        self.assertIn("Escolher meu plano", html)

        # Rodapé CTA
        self.assertIn("Escolha seu plano e comece a treinar.", html)
        self.assertIn("Ver planos", html)

        # Não deve haver links de cadastro na home
        self.assertNotIn("Quero me matricular", html)
        self.assertNotIn("Comece agora", html)
        self.assertNotIn('href="/cadastro"', html)

    def test_20_home_ctas_aluno_com_matricula_ativa(self):
        """Home exibe atalhos para painel e matrícula para aluno matriculado, sem cadastro ou indução a novo plano."""
        self._login_client(self.client, self.user_aluno)
        mat_ativa = Matricula(
            id=22,
            aluno_id=1,
            plano_id=1,
            data_inicio=date.today(),
            data_fim=date.today() + timedelta(days=30),
            status="ativa",
            quantidade_parcelas=1,
            valor_cobranca=Decimal("79.90"),
            valor_total_contratado=Decimal("79.90")
        )
        EnrollmentRepository._TEST_MATRICULAS[22] = mat_ativa

        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Hero
        self.assertIn("Acessar meu painel", html)
        self.assertIn('href="/aluno/painel"', html)
        self.assertIn('href="/minha-matricula"', html)

        # Rodapé CTA
        self.assertIn("Sua jornada continua aqui.", html)

        # Cards apontam para o painel
        self.assertIn("Ver meu painel", html)

        # Nenhum link de cadastro
        self.assertNotIn('href="/cadastro"', html)
        self.assertNotIn("Quero me matricular", html)

    def test_21_home_ctas_aluno_com_matricula_pendente(self):
        """Home exibe atalhos de acompanhamento de matrícula para aluno com status pendente."""
        self._login_client(self.client, self.user_aluno)
        mat_pendente = Matricula(
            id=23,
            aluno_id=1,
            plano_id=2,
            data_inicio=date.today(),
            data_fim=date.today() + timedelta(days=30),
            status="pendente",
            quantidade_parcelas=1,
            valor_cobranca=Decimal("109.90"),
            valor_total_contratado=Decimal("109.90")
        )
        EnrollmentRepository._TEST_MATRICULAS[23] = mat_pendente

        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Hero e Cards com acompanhamento
        self.assertIn("Acompanhar matrícula", html)
        self.assertIn('href="/minha-matricula"', html)
        self.assertNotIn('href="/cadastro"', html)


if __name__ == "__main__":
    unittest.main()
