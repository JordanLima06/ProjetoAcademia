import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from werkzeug.security import generate_password_hash

from app import create_app
from app.config import TestingConfig
from app.models.academy import Modalidade, Plano
from app.models.enrollment import Matricula, MatriculaModalidade
from app.models.payment import Pagamento
from app.models.user import Aluno, User
from app.repositories.enrollment_repository import EnrollmentRepository
from app.repositories.payment_repository import PaymentRepository
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService
from app.services.student_service import StudentService
from app.utils.datetime_utils import get_brasilia_timezone, hoje_brasilia


class StudentFinancialPanelEtapa4TestCase(unittest.TestCase):
    """
    Suíte de testes automatizados da Etapa 4 — Painel Financeiro do Aluno.
    Executa com repositórios em memória de teste (TestingConfig) e mocks de relógio,
    sem alterar o PostgreSQL real.
    """

    def setUp(self):
        self.app = create_app(TestingConfig)
        self.client = self.app.test_client()

        UserRepository._TEST_USERS.clear()
        UserRepository._TEST_ALUNOS.clear()
        EnrollmentRepository._TEST_MATRICULAS.clear()
        EnrollmentRepository._TEST_MATRICULA_MODALIDADES.clear()
        PaymentRepository._TEST_PAGAMENTOS.clear()

        UserRepository._TEST_ID_SEQ = 1
        EnrollmentRepository._TEST_ID_SEQ = 1
        PaymentRepository._TEST_ID_SEQ = 1

        self.user_aluno = User(
            id=1,
            nome="Camila Ferreira",
            email="camila.ferreira@teste.com",
            senha=generate_password_hash("SenhaSegura123"),
            tipo="aluno",
            ativo=True,
        )
        UserRepository._TEST_USERS[1] = self.user_aluno

        self.aluno = Aluno(
            id=1,
            usuario_id=1,
            data_nascimento=date(1996, 7, 10),
            telefone="(11) 98765-0001",
            data_cadastro=hoje_brasilia(),
            objetivo="Boxe e condicionamento",
            usuario=self.user_aluno,
        )
        UserRepository._TEST_ALUNOS[1] = self.aluno

        self.plano_anual = Plano(id=4, slug="anual", nome="Anual", preco=1399.90, duracao_dias=365)
        self.mod_boxe = Modalidade(id=1, slug="boxe", nome="Boxe", descricao="Aulas de Boxe")
        self.mod_muay = Modalidade(id=2, slug="muay-thai", nome="Muay Thai", descricao="Aulas de Muay Thai")

    def _login_aluno(self):
        with self.client.session_transaction() as sess:
            sess["user_id"] = self.user_aluno.id
            sess["user_nome"] = self.user_aluno.nome
            sess["user_email"] = self.user_aluno.email
            sess["user_tipo"] = self.user_aluno.tipo
            with self.app.app_context():
                sess["auth_fingerprint"] = AuthService.get_password_fingerprint(self.user_aluno.senha)

    def _criar_matricula_ativa(self, mat_id=10, data_fim_offset=365, data_fim_none=False):
        hoje = hoje_brasilia()
        mat = Matricula(
            id=mat_id,
            aluno_id=1,
            plano_id=4,
            opcao_pagamento_id=5,
            data_inicio=hoje - timedelta(days=60),
            data_fim=None if data_fim_none else hoje + timedelta(days=data_fim_offset),
            status="ativa",
            tipo_cobranca="mensal",
            valor_cobranca=Decimal("116.66"),
            valor_total_contratado=Decimal("1399.90"),
            quantidade_parcelas=12,
            plano=self.plano_anual,
        )
        mat.modalidades = [self.mod_boxe, self.mod_muay]
        EnrollmentRepository._TEST_MATRICULAS[mat_id] = mat
        EnrollmentRepository._TEST_MATRICULA_MODALIDADES[mat_id] = [
            MatriculaModalidade(matricula_id=mat_id, plano_id=4, modalidade_id=1),
            MatriculaModalidade(matricula_id=mat_id, plano_id=4, modalidade_id=2),
        ]
        return mat

    # ------------------------------------------------------------------
    # CENÁRIOS 1 A 7: CLASSIFICAÇÃO INDIVIDUAL DE CADA STATUS/VENCIMENTO
    # ------------------------------------------------------------------

    def test_01_cobranca_pendente_com_vencimento_futuro(self):
        """Cenário 1: Cobrança pendente com vencimento futuro entra em aberto e é o próximo vencimento."""
        hoje = date(2026, 6, 15)
        pag = Pagamento(id=1, matricula_id=10, numero_parcela=1, valor=Decimal("116.66"), vencimento=date(2026, 7, 15), forma_pagamento="pix", status="pendente")
        res = StudentService.resumir_pagamentos([pag], data_referencia=hoje)

        self.assertEqual(res["pagamentos_classificados"][0]["status_exibicao"], "pendente")
        self.assertEqual(res["total_em_aberto"], Decimal("116.66"))
        self.assertEqual(res["qtd_atrasadas"], 0)
        self.assertEqual(res["total_atrasado"], Decimal("0.00"))
        self.assertEqual(res["proximo_vencimento"], date(2026, 7, 15))
        self.assertEqual(res["situacao_financeira"], "pendente")

    def test_02_cobranca_pendente_com_vencimento_hoje(self):
        """Cenário 2: Cobrança pendente com vencimento hoje (hoje_brasilia) NÃO é atrasada e é o próximo vencimento."""
        hoje = date(2026, 6, 15)
        pag = Pagamento(id=1, matricula_id=10, numero_parcela=1, valor=Decimal("116.66"), vencimento=hoje, forma_pagamento="pix", status="pendente")
        res = StudentService.resumir_pagamentos([pag], data_referencia=hoje)

        self.assertEqual(res["pagamentos_classificados"][0]["status_exibicao"], "pendente")
        self.assertEqual(res["qtd_atrasadas"], 0)
        self.assertEqual(res["total_atrasado"], Decimal("0.00"))
        self.assertEqual(res["total_em_aberto"], Decimal("116.66"))
        self.assertEqual(res["proximo_vencimento"], hoje)
        self.assertEqual(res["situacao_financeira"], "pendente")

    def test_03_cobranca_pendente_com_vencimento_passado_classificada_vencida_sem_mutar_registro(self):
        """Cenário 3: Cobrança pendente com vencimento passado é classificada como atrasada sem alterar o objeto/DB."""
        hoje = date(2026, 6, 15)
        pag = Pagamento(id=1, matricula_id=10, numero_parcela=1, valor=Decimal("116.66"), vencimento=date(2026, 6, 14), forma_pagamento="pix", status="pendente")
        res = StudentService.resumir_pagamentos([pag], data_referencia=hoje)

        # Registro armazenado preservado sem mutação
        self.assertEqual(pag.status, "pendente")
        # Classificação de exibição e totais
        self.assertEqual(res["pagamentos_classificados"][0]["status_exibicao"], "atrasado")
        self.assertEqual(res["qtd_atrasadas"], 1)
        self.assertEqual(res["total_atrasado"], Decimal("116.66"))
        self.assertEqual(res["total_em_aberto"], Decimal("116.66"))
        self.assertIsNone(res["proximo_vencimento"])  # Não seleciona vencida!
        self.assertEqual(res["situacao_financeira"], "atrasado")
        self.assertEqual(res["situacao_financeira_rotulo"], "Em atraso")

    def test_04_cobranca_com_status_atrasado(self):
        """Cenário 4: Cobrança com status atrasado entra no total em aberto, total atrasado e nunca é 'Em dia'."""
        hoje = date(2026, 6, 15)
        pag = Pagamento(id=1, matricula_id=10, numero_parcela=1, valor=Decimal("116.66"), vencimento=date(2026, 5, 15), forma_pagamento="boleto", status="atrasado")
        res = StudentService.resumir_pagamentos([pag], data_referencia=hoje)

        self.assertEqual(res["pagamentos_classificados"][0]["status_exibicao"], "atrasado")
        self.assertEqual(res["qtd_atrasadas"], 1)
        self.assertEqual(res["total_atrasado"], Decimal("116.66"))
        self.assertEqual(res["total_em_aberto"], Decimal("116.66"))
        self.assertIsNone(res["proximo_vencimento"])
        self.assertEqual(res["situacao_financeira"], "atrasado")

    def test_05_cobrancas_pago_cancelado_estornado_nao_entram_em_aberto(self):
        """Cenários 5, 6 e 7: Cobranças pago, cancelado e estornado nunca entram nos valores em aberto ou atrasados."""
        hoje = date(2026, 6, 15)
        p_pago = Pagamento(id=1, matricula_id=10, numero_parcela=1, valor=Decimal("116.66"), vencimento=date(2026, 4, 15), forma_pagamento="pix", status="pago", pagamento_data=datetime(2026, 4, 15, 10, 0))
        p_canc = Pagamento(id=2, matricula_id=10, numero_parcela=2, valor=Decimal("116.66"), vencimento=date(2026, 5, 15), forma_pagamento="pix", status="cancelado")
        p_est = Pagamento(id=3, matricula_id=10, numero_parcela=3, valor=Decimal("116.66"), vencimento=date(2026, 5, 20), forma_pagamento="cartao_credito", status="estornado")

        res = StudentService.resumir_pagamentos([p_pago, p_canc, p_est], data_referencia=hoje)
        self.assertEqual([i["status_exibicao"] for i in res["pagamentos_classificados"]], ["pago", "cancelado", "estornado"])
        self.assertEqual(res["total_pago"], Decimal("116.66"))
        self.assertEqual(res["total_em_aberto"], Decimal("0.00"))
        self.assertEqual(res["total_atrasado"], Decimal("0.00"))
        self.assertEqual(res["qtd_atrasadas"], 0)
        self.assertEqual(res["qtd_em_aberto"], 0)
        self.assertIsNone(res["proximo_vencimento"])
        self.assertEqual(res["situacao_financeira"], "em_dia")

    # ------------------------------------------------------------------
    # CENÁRIOS 8 A 13: MÚLTIPLAS COBRANÇAS, PAINEL, MINHA MATRÍCULA E BRASÍLIA
    # ------------------------------------------------------------------

    def test_06_multiplas_cobrancas_proximo_vencimento_ignora_vencidas_e_badges_minha_matricula(self):
        """
        Cenários 8 e 13: Múltiplas cobranças com diferentes status e vencimentos.
        - Próximo vencimento escolhe somente a menor data pendente >= hoje_brasilia().
        - Total em aberto soma pendentes a vencer + atrasadas (exclui pago, cancelado, estornado).
        - GET /minha-matricula renderiza todos os 5 estados visuais corretos.
        """
        hoje = hoje_brasilia()
        self._criar_matricula_ativa(mat_id=10)

        pags = [
            Pagamento(id=1, matricula_id=10, numero_parcela=1, valor=Decimal("100.00"), vencimento=hoje - timedelta(days=90), forma_pagamento="pix", status="pago", pagamento_data=datetime.now()),
            Pagamento(id=2, matricula_id=10, numero_parcela=2, valor=Decimal("100.00"), vencimento=hoje - timedelta(days=60), forma_pagamento="boleto", status="atrasado"),
            Pagamento(id=3, matricula_id=10, numero_parcela=3, valor=Decimal("100.00"), vencimento=hoje - timedelta(days=10), forma_pagamento="boleto", status="pendente"),  # vencida!
            Pagamento(id=4, matricula_id=10, numero_parcela=4, valor=Decimal("100.00"), vencimento=hoje + timedelta(days=5), forma_pagamento="cartao_credito", status="pendente"),   # próximo vencimento!
            Pagamento(id=5, matricula_id=10, numero_parcela=5, valor=Decimal("100.00"), vencimento=hoje + timedelta(days=35), forma_pagamento="cartao_credito", status="pendente"),
            Pagamento(id=6, matricula_id=10, numero_parcela=6, valor=Decimal("100.00"), vencimento=hoje + timedelta(days=65), forma_pagamento="cartao_credito", status="cancelado"),
            Pagamento(id=7, matricula_id=10, numero_parcela=7, valor=Decimal("100.00"), vencimento=hoje - timedelta(days=30), forma_pagamento="cartao_credito", status="estornado"),
        ]
        for p in pags:
            PaymentRepository._TEST_PAGAMENTOS[p.id] = p

        with self.app.app_context():
            dash = StudentService.obter_dashboard_aluno(1)

        self.assertEqual(dash["qtd_atrasadas"], 2)
        self.assertEqual(dash["total_atrasado"], Decimal("200.00"))
        self.assertEqual(dash["qtd_a_vencer"], 2)
        self.assertEqual(dash["total_em_aberto"], Decimal("400.00"))
        self.assertEqual(dash["total_pago"], Decimal("100.00"))
        # Próximo vencimento é hoje+5 (ignora hoje-60 e hoje-10!)
        self.assertEqual(dash["proximo_vencimento"], hoje + timedelta(days=5))
        self.assertEqual(dash["situacao_financeira"], "atrasado")

        # Verifica badges visuais em GET /minha-matricula
        self._login_aluno()
        res_mm = self.client.get("/minha-matricula")
        self.assertEqual(res_mm.status_code, 200)
        html_mm = res_mm.get_data(as_text=True)
        for css_cls in ("status-pago", "status-atrasado", "status-pendente", "status-cancelado", "status-estornado"):
            self.assertIn(css_cls, html_mm)
        self.assertIn("2 cobrança(s) em atraso", html_mm)
        self.assertIn("200,00", html_mm)
        self.assertIn("400,00", html_mm)

    def test_07_matricula_ativa_com_parcelas_atrasadas_mantem_modalidades_e_nao_exibe_em_dia(self):
        """
        Cenários 9 e 12: Matrícula ativa com cobranças exclusivamente atrasadas:
        - Matrícula permanece ativa e libera todas as modalidades.
        - Painel NÃO exibe 'Em dia'.
        - Exibe 'Em atraso', quantidade de cobranças atrasadas, valor em atraso e total em aberto.
        """
        hoje = hoje_brasilia()
        self._criar_matricula_ativa(mat_id=10)

        PaymentRepository._TEST_PAGAMENTOS[1] = Pagamento(
            id=1, matricula_id=10, numero_parcela=1, valor=Decimal("116.66"),
            vencimento=hoje - timedelta(days=20), forma_pagamento="boleto", status="atrasado"
        )
        PaymentRepository._TEST_PAGAMENTOS[2] = Pagamento(
            id=2, matricula_id=10, numero_parcela=2, valor=Decimal("116.66"),
            vencimento=hoje - timedelta(days=2), forma_pagamento="boleto", status="pendente"
        )

        self._login_aluno()
        res = self.client.get("/aluno/painel")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Matrícula ativa e modalidades preservadas!
        self.assertIn("Acesso Liberado para Treinos", html)
        self.assertIn("Boxe", html)
        self.assertIn("Muay Thai", html)

        # Situação financeira coerente: NUNCA "Em dia" quando há atraso!
        self.assertNotIn("Em dia", html)
        self.assertIn("Em atraso", html)
        self.assertIn("Sem vencimento futuro", html)
        self.assertIn("2 cobrança(s) em atraso", html)
        self.assertIn("233,32", html)

    def test_08_matricula_com_data_fim_nula_exibe_painel_financeiro_normalmente(self):
        """Cenário 10: Matrícula ativa com data_fim nula exibe painel e resumo financeiro sem erros."""
        hoje = hoje_brasilia()
        self._criar_matricula_ativa(mat_id=11, data_fim_none=True)
        PaymentRepository._TEST_PAGAMENTOS[1] = Pagamento(
            id=1, matricula_id=11, numero_parcela=1, valor=Decimal("116.66"),
            vencimento=hoje + timedelta(days=10), forma_pagamento="pix", status="pendente"
        )

        self._login_aluno()
        res_painel = self.client.get("/aluno/painel")
        self.assertEqual(res_painel.status_code, 200)
        html_p = res_painel.get_data(as_text=True)
        self.assertIn("sem data de término definida", html_p.lower())
        self.assertIn("116,66", html_p)
        self.assertIn((hoje + timedelta(days=10)).strftime("%d/%m/%Y"), html_p)

        res_mm = self.client.get("/minha-matricula")
        self.assertEqual(res_mm.status_code, 200)
        self.assertIn("Sem término definido", res_mm.get_data(as_text=True))

    def test_09_ausencia_de_cobrancas_em_aberto_sem_inventar_valores(self):
        """Cenário 11: Sem cobranças em aberto (todas pagas ou lista vazia) exibe R$ 0,00 e Sem pendências."""
        self._criar_matricula_ativa(mat_id=12)
        PaymentRepository._TEST_PAGAMENTOS[1] = Pagamento(
            id=1, matricula_id=12, numero_parcela=1, valor=Decimal("1399.90"),
            vencimento=hoje_brasilia() - timedelta(days=5), forma_pagamento="pix",
            status="pago", pagamento_data=datetime.now()
        )

        self._login_aluno()
        res = self.client.get("/aluno/painel")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("Sem pendências", html)
        self.assertIn("Nenhuma cobrança em aberto", html)
        self.assertIn("R$ 0,00", html)
        self.assertNotIn("Atenção financeira:", html)

    def test_10_classificacao_usa_hoje_brasilia_perto_da_meia_noite_utc(self):
        """Valida que às 22h30 BRT (01h30 UTC do dia seguinte), cobrança de hoje em Brasília não é marcada vencida."""
        momento_br_2230 = datetime(2026, 5, 10, 22, 30, 0, tzinfo=get_brasilia_timezone())
        pag_hoje_br = Pagamento(
            id=1, matricula_id=10, numero_parcela=1, valor=Decimal("116.66"),
            vencimento=date(2026, 5, 10), forma_pagamento="pix", status="pendente"
        )
        pag_ontem_br = Pagamento(
            id=2, matricula_id=10, numero_parcela=2, valor=Decimal("116.66"),
            vencimento=date(2026, 5, 9), forma_pagamento="pix", status="pendente"
        )

        with patch("app.utils.datetime_utils.agora_brasilia", return_value=momento_br_2230):
            res = StudentService.resumir_pagamentos([pag_ontem_br, pag_hoje_br])

        self.assertEqual(res["qtd_atrasadas"], 1)
        self.assertEqual(res["qtd_a_vencer"], 1)
        self.assertEqual(res["proximo_vencimento"], date(2026, 5, 10))
        self.assertEqual(res["total_atrasado"], Decimal("116.66"))
        self.assertEqual(res["total_em_aberto"], Decimal("233.32"))


if __name__ == "__main__":
    unittest.main()
