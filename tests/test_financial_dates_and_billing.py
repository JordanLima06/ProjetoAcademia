import re
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch
from werkzeug.security import generate_password_hash

from app import create_app
from app.config import TestingConfig
from app.models.academy import Modalidade, Plano
from app.models.enrollment import Matricula, MatriculaModalidade
from app.models.payment import Pagamento, calcular_vencimento_mensal
from app.models.user import Aluno, User
from app.repositories.enrollment_repository import EnrollmentRepository
from app.repositories.payment_repository import PaymentRepository
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService
from app.services.enrollment_service import EnrollmentService
from app.services.payment_service import PaymentService
from app.utils.datetime_utils import (
    TIMEZONE_BRASILIA_NAME,
    agora_brasilia,
    agora_brasilia_naive,
    converter_para_data_brasilia,
    get_brasilia_timezone,
    hoje_brasilia,
)


class FinancialDatesAndBillingEtapa3TestCase(unittest.TestCase):
    """
    Suíte de testes automatizados da Etapa 3 — Datas, Cobranças e Regras Financeiras.
    Executa com repositórios em memória de teste (TestingConfig) e mocks pontuais de relógio/cursor,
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
            nome="Rafael Mendes",
            email="rafael.mendes@teste.com",
            senha=generate_password_hash("SenhaForte123"),
            tipo="aluno",
            ativo=True,
        )
        UserRepository._TEST_USERS[1] = self.user_aluno

        self.aluno = Aluno(
            id=1,
            usuario_id=1,
            data_nascimento=date(1994, 3, 18),
            telefone="(11) 99123-4567",
            data_cadastro=hoje_brasilia(),
            objetivo="Condicionamento e Muay Thai",
            usuario=self.user_aluno,
        )
        UserRepository._TEST_ALUNOS[1] = self.aluno

    def _login_aluno(self):
        with self.client.session_transaction() as sess:
            sess["user_id"] = self.user_aluno.id
            sess["user_nome"] = self.user_aluno.nome
            sess["user_email"] = self.user_aluno.email
            sess["user_tipo"] = self.user_aluno.tipo
            with self.app.app_context():
                sess["auth_fingerprint"] = AuthService.get_password_fingerprint(self.user_aluno.senha)

    # ------------------------------------------------------------------
    # 1. FUSO HORÁRIO (America/Sao_Paulo)
    # ------------------------------------------------------------------

    def test_01_fuso_horario_brasilia_compatibilidade_date_e_timestamp(self):
        """Valida helpers centralizados de fuso horário America/Sao_Paulo e tipos compatíveis com PostgreSQL."""
        tz = get_brasilia_timezone()
        dt_aware = agora_brasilia()
        dt_naive = agora_brasilia_naive()
        dt_date = hoje_brasilia()

        self.assertEqual(TIMEZONE_BRASILIA_NAME, "America/Sao_Paulo")
        self.assertIsNotNone(dt_aware.tzinfo)
        self.assertEqual(dt_aware.utcoffset(), timedelta(hours=-3))
        self.assertIsNone(dt_naive.tzinfo)
        self.assertIsInstance(dt_date, date)
        self.assertNotIsInstance(dt_date, datetime)
        self.assertEqual(dt_date, dt_aware.date())
        self.assertIsNotNone(tz)

    def test_02_fuso_horario_proximo_meia_noite_diferenca_utc_vs_brasilia(self):
        """
        Simula 22h30 em Brasília (01h30 do dia seguinte em UTC):
        garante que hoje_brasilia() retorna a data brasileira e NÃO a data UTC.
        """
        # 2026-05-11 01:30:00 UTC == 2026-05-10 22:30:00 America/Sao_Paulo
        momento_utc_madrugada = datetime(2026, 5, 11, 1, 30, 0, tzinfo=timezone.utc)
        self.assertEqual(momento_utc_madrugada.date(), date(2026, 5, 11))
        self.assertEqual(converter_para_data_brasilia(momento_utc_madrugada), date(2026, 5, 10))

        # 2026-05-11 02:59:59 UTC == 2026-05-10 23:59:59 America/Sao_Paulo
        quase_meia_noite_br = datetime(2026, 5, 11, 2, 59, 59, tzinfo=timezone.utc)
        self.assertEqual(converter_para_data_brasilia(quase_meia_noite_br), date(2026, 5, 10))

        # 2026-05-11 03:00:00 UTC == 2026-05-11 00:00:00 America/Sao_Paulo (virada exata em Brasília)
        meia_noite_br = datetime(2026, 5, 11, 3, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(converter_para_data_brasilia(meia_noite_br), date(2026, 5, 11))

    def test_03_contratacao_e_vencimentos_usam_data_brasilia_entre_21h_e_meia_noite(self):
        """
        Quando o relógio UTC já virou o dia (01:30 UTC), contratação e vencimento
        devem registrar a data civil brasileira (dia anterior em UTC).
        """
        momento_br_2230 = datetime(2026, 5, 10, 22, 30, 0, tzinfo=get_brasilia_timezone())

        with self.app.app_context():
            with patch("app.utils.datetime_utils.agora_brasilia", return_value=momento_br_2230):
                sucesso, mat, msg = EnrollmentService.contratar_plano_demonstrativo(
                    aluno_id=1,
                    plano_slug="anual",
                    opcao_pagamento_id=5,
                    forma_pagamento="cartao_credito",
                )
                self.assertTrue(sucesso, msg)
                self.assertEqual(mat.data_inicio, date(2026, 5, 10))
                self.assertEqual(mat.data_fim, date(2026, 5, 10) + timedelta(days=365))

                parcelas = PaymentService.listar_pagamentos_por_matricula(mat.id)
                self.assertEqual(len(parcelas), 12)
                self.assertEqual(parcelas[0].vencimento, date(2026, 5, 10))
                self.assertEqual(parcelas[1].vencimento, date(2026, 6, 10))

                # Também valida fallback de data_base_vencimento=None em Pagamento.gerar_parcelas
                parcela_padrao = Pagamento.gerar_parcelas(
                    matricula_id=999,
                    valor_total=Decimal("79.90"),
                    quantidade_parcelas=1,
                    forma_pagamento="pix",
                    data_base_vencimento=None,
                )
                self.assertEqual(parcela_padrao[0].vencimento, date(2026, 5, 10))

    # ------------------------------------------------------------------
    # 2. PLANO ANUAL À VISTA E PARCELADO (APRESENTAÇÃO E REGRAS)
    # ------------------------------------------------------------------

    def test_04_apresentacao_plano_anual_avista_sem_barra_mes_e_parcelado_correto(self):
        """
        Valida GET /contratar/anual:
        - Opção à vista exibe R$ 1.399,90 à vista e NÃO exibe '/mês'.
        - Opção parcelada exibe 12x, R$ 116,66 /parc e total R$ 1.399,90.
        - Plano mensal continua exibindo '/mês'.
        """
        self._login_aluno()

        res_anual = self.client.get("/contratar/anual")
        self.assertEqual(res_anual.status_code, 200)
        html_anual = res_anual.get_data(as_text=True)

        self.assertIn("Pagamento à vista", html_anual)
        self.assertIn("Pagamento único à vista", html_anual)
        self.assertIn("R$ 1.399,90", html_anual)
        self.assertIn(">à vista<", html_anual)
        # Plano anual possui apenas opções única e 12x; nunca deve exibir '/mês' na tela de contratação anual
        self.assertNotIn("/mês", html_anual)

        # Opção parcelada 12x
        self.assertIn("12x sem juros", html_anual)
        self.assertIn("R$ 116,66", html_anual)
        self.assertIn("/parc", html_anual)

        # Plano mensal continua exibindo /mês
        res_mensal = self.client.get("/contratar/essencial")
        self.assertEqual(res_mensal.status_code, 200)
        html_mensal = res_mensal.get_data(as_text=True)
        self.assertIn("R$ 79,90", html_mensal)
        self.assertIn("/mês", html_mensal)

    def test_05_contratacao_anual_avista_e_parcelado_valores_e_exibicao_minha_matricula(self):
        """
        Valida contratação anual à vista (1 cobrança de R$ 1.399,90, tipo_cobranca='unico')
        e exibição em /minha-matricula sem '/mês', além da soma exata do parcelado 12x.
        """
        self._login_aluno()

        with self.app.app_context():
            ok_av, mat_av, msg_av = EnrollmentService.contratar_plano_demonstrativo(
                aluno_id=1,
                plano_slug="anual",
                opcao_pagamento_id=4,
                forma_pagamento="pix",
            )
            self.assertTrue(ok_av, msg_av)
            self.assertEqual(mat_av.status, "ativa")
            self.assertEqual(mat_av.tipo_cobranca, "unico")
            self.assertEqual(mat_av.quantidade_parcelas, 1)
            self.assertEqual(mat_av.valor_total_contratado, Decimal("1399.90"))

            parcelas_av = PaymentService.listar_pagamentos_por_matricula(mat_av.id)
            self.assertEqual(len(parcelas_av), 1)
            self.assertEqual(parcelas_av[0].valor, Decimal("1399.90"))
            self.assertEqual(parcelas_av[0].status, "pendente")

        res_mm = self.client.get("/minha-matricula")
        self.assertEqual(res_mm.status_code, 200)
        html_mm = res_mm.get_data(as_text=True)
        self.assertIn("R$ 1.399,90 à vista", html_mm)
        self.assertNotIn("1.399,90 /mês", html_mm)
        self.assertNotIn("1399,90 /mês", html_mm)

        # Limpa para testar anual parcelado 12x
        EnrollmentRepository._TEST_MATRICULAS.clear()
        PaymentRepository._TEST_PAGAMENTOS.clear()

        with self.app.app_context():
            ok_12, mat_12, msg_12 = EnrollmentService.contratar_plano_demonstrativo(
                aluno_id=1,
                plano_slug="anual",
                opcao_pagamento_id=5,
                forma_pagamento="cartao_credito",
            )
            self.assertTrue(ok_12, msg_12)
            self.assertEqual(mat_12.status, "ativa")
            parcelas_12 = PaymentService.listar_pagamentos_por_matricula(mat_12.id)
            self.assertEqual(len(parcelas_12), 12)
            self.assertEqual(sum(p.valor for p in parcelas_12), Decimal("1399.90"))
            self.assertTrue(all(p.valor == Decimal("116.66") for p in parcelas_12[:11]))
            self.assertEqual(parcelas_12[11].valor, Decimal("116.64"))

    # ------------------------------------------------------------------
    # 3. TRATAMENTO DE data_fim NULA E VIGÊNCIA
    # ------------------------------------------------------------------

    def test_06_data_fim_nula_valida_expirada_e_encerrada_no_modelo_e_repositorio(self):
        """Valida is_ativa() e esta_vigente() para data_fim válida, nula, passada e status encerrada."""
        hoje = date(2026, 6, 15)

        # 1. Matrícula ativa com data_fim válida (>= hoje)
        m_valida = Matricula(id=1, aluno_id=1, plano_id=1, data_inicio=date(2026, 6, 1), data_fim=date(2026, 7, 1), status="ativa")
        self.assertTrue(m_valida.is_ativa(hoje))
        self.assertTrue(m_valida.esta_vigente(hoje))

        # 2. Matrícula ativa com data_fim nula -> não gera erro e continua ativa/vigente
        m_nula_ativa = Matricula(id=2, aluno_id=1, plano_id=1, data_inicio=date(2026, 6, 1), data_fim=None, status="ativa")
        self.assertTrue(m_nula_ativa.is_ativa(hoje))
        self.assertTrue(m_nula_ativa.esta_vigente(hoje))

        # 3. Matrícula pendente com data_fim nula -> não é ativa, mas é vigente
        m_nula_pendente = Matricula(id=3, aluno_id=1, plano_id=1, data_inicio=date(2026, 6, 1), data_fim=None, status="pendente")
        self.assertFalse(m_nula_pendente.is_ativa(hoje))
        self.assertTrue(m_nula_pendente.esta_vigente(hoje))

        # 4. Matrícula encerrada com data_fim nula ou futura -> respeita status real (não ativa/não vigente)
        m_encerrada_nula = Matricula(id=4, aluno_id=1, plano_id=1, data_inicio=date(2026, 1, 1), data_fim=None, status="encerrada")
        m_encerrada_futura = Matricula(id=5, aluno_id=1, plano_id=1, data_inicio=date(2026, 1, 1), data_fim=date(2026, 12, 31), status="encerrada")
        self.assertFalse(m_encerrada_nula.is_ativa(hoje))
        self.assertFalse(m_encerrada_nula.esta_vigente(hoje))
        self.assertFalse(m_encerrada_futura.is_ativa(hoje))
        self.assertFalse(m_encerrada_futura.esta_vigente(hoje))

        # 5. Matrícula ativa com data_fim anterior à data atual -> não ativa / não vigente
        m_vencida = Matricula(id=6, aluno_id=1, plano_id=1, data_inicio=date(2026, 5, 1), data_fim=date(2026, 6, 14), status="ativa")
        self.assertFalse(m_vencida.is_ativa(hoje))
        self.assertFalse(m_vencida.esta_vigente(hoje))

    def test_07_matricula_com_data_fim_nula_em_repositorios_servicos_e_telas(self):
        """
        Garante que matrícula ativa com data_fim=None:
        - É localizada sem TypeError por EnrollmentRepository e EnrollmentService.
        - Impede duplicidade de contratação.
        - Renderiza /aluno/painel e /minha-matricula com HTTP 200 sem erro de strftime.
        """
        hoje = hoje_brasilia()
        mat_sem_fim = Matricula(
            id=55,
            aluno_id=1,
            plano_id=1,
            data_inicio=hoje,
            data_fim=None,
            status="ativa",
            opcao_pagamento_id=1,
            tipo_cobranca="mensal",
            valor_cobranca=Decimal("79.90"),
            valor_total_contratado=Decimal("79.90"),
            quantidade_parcelas=1,
        )
        EnrollmentRepository._TEST_MATRICULAS[55] = mat_sem_fim

        with self.app.app_context():
            ativa = EnrollmentRepository.find_active_by_aluno_id(1)
            atual = EnrollmentRepository.find_current_by_aluno_id(1)
            self.assertIsNotNone(ativa)
            self.assertIsNotNone(atual)
            self.assertEqual(ativa.id, 55)
            self.assertEqual(atual.id, 55)

            # Impede segunda matrícula simultânea sem TypeError
            ok, nova, msg = EnrollmentService.contratar_plano_demonstrativo(
                aluno_id=1,
                plano_slug="premium",
                opcao_pagamento_id=3,
                forma_pagamento="pix",
            )
            self.assertFalse(ok)
            self.assertIsNone(nova)
            self.assertIn("já possui uma matrícula ativa", msg)

        self._login_aluno()
        res_painel = self.client.get("/aluno/painel")
        self.assertEqual(res_painel.status_code, 200)
        self.assertIn("sem data de término definida", res_painel.get_data(as_text=True).lower())

        res_minha = self.client.get("/minha-matricula")
        self.assertEqual(res_minha.status_code, 200)
        self.assertIn("Sem término definido", res_minha.get_data(as_text=True))

        # Rota GET /contratar redireciona para /minha-matricula sem erro ao comparar data_fim=None
        res_contratar = self.client.get("/contratar/premium", follow_redirects=False)
        self.assertEqual(res_contratar.status_code, 302)
        self.assertIn("/minha-matricula", res_contratar.headers["Location"])

    def test_08_sql_enrollment_repository_trata_data_fim_null_e_usa_data_brasilia(self):
        """Valida via mock de cursor que as queries SQL usam (data_fim IS NULL OR data_fim >= %s) com hoje_brasilia()."""
        data_ref = date(2026, 7, 20)
        cursor_mock = MagicMock()
        cursor_mock.fetchone.return_value = None
        conn_mock = MagicMock()
        conn_mock.cursor.return_value.__enter__.return_value = cursor_mock

        with self.app.app_context():
            with patch("app.repositories.enrollment_repository.hoje_brasilia", return_value=data_ref):
                with patch("app.repositories.enrollment_repository.get_db_connection", return_value=conn_mock):
                    EnrollmentRepository.find_active_by_aluno_id(1)
                    EnrollmentRepository.find_current_by_aluno_id(1)
                EnrollmentRepository.lock_student_and_check_existing_matricula(cursor_mock, 1)

        sql_calls = [(c[0][0], c[0][1]) for c in cursor_mock.execute.call_args_list]
        queries_vigencia = [pair for pair in sql_calls if "FROM matriculas" in pair[0]]
        self.assertEqual(len(queries_vigencia), 3)
        for sql, params in queries_vigencia:
            self.assertIn("data_fim IS NULL OR data_fim >= %s", sql)
            self.assertNotIn("CURRENT_DATE", sql)
            self.assertEqual(params, (1, data_ref))

    # ------------------------------------------------------------------
    # 4. VENCIMENTOS E GERAÇÃO DE PARCELAS (CALENDÁRIO CIVIL)
    # ------------------------------------------------------------------

    def test_09_vencimentos_dias_1_28_30_31_bissexto_comum_e_virada_de_ano_sem_deriva(self):
        """Valida cálculo de vencimentos em dias 1, 28, 30, 31, fev comum/bissexto e transição dez->jan sem deriva."""
        # Dia 1
        p_dia1 = Pagamento.gerar_parcelas(1, Decimal("1399.90"), 12, "cartao_credito", date(2025, 1, 1))
        self.assertEqual([p.vencimento for p in p_dia1], [date(2025, m, 1) for m in range(1, 13)])

        # Dia 28
        p_dia28 = Pagamento.gerar_parcelas(2, Decimal("1399.90"), 12, "cartao_credito", date(2025, 1, 28))
        self.assertEqual([p.vencimento for p in p_dia28], [date(2025, m, 28) for m in range(1, 13)])

        # Dia 30 (ano comum 2025: fev=28, retorna ao dia 30 em mar..dez sem deriva)
        p_dia30 = Pagamento.gerar_parcelas(3, Decimal("1399.90"), 12, "cartao_credito", date(2025, 1, 30))
        esperado_30 = [
            date(2025, 1, 30), date(2025, 2, 28), date(2025, 3, 30), date(2025, 4, 30),
            date(2025, 5, 30), date(2025, 6, 30), date(2025, 7, 30), date(2025, 8, 30),
            date(2025, 9, 30), date(2025, 10, 30), date(2025, 11, 30), date(2025, 12, 30),
        ]
        self.assertEqual([p.vencimento for p in p_dia30], esperado_30)

        # Dia 31 (ano comum 2025 vs ano bissexto 2024)
        p_31_comum = Pagamento.gerar_parcelas(4, Decimal("1399.90"), 12, "cartao_credito", date(2025, 1, 31))
        self.assertEqual(p_31_comum[1].vencimento, date(2025, 2, 28))
        self.assertEqual(p_31_comum[2].vencimento, date(2025, 3, 31))
        self.assertEqual(p_31_comum[3].vencimento, date(2025, 4, 30))
        self.assertEqual(p_31_comum[11].vencimento, date(2025, 12, 31))

        p_31_bissexto = Pagamento.gerar_parcelas(5, Decimal("1399.90"), 12, "cartao_credito", date(2024, 1, 31))
        self.assertEqual(p_31_bissexto[1].vencimento, date(2024, 2, 29))
        self.assertEqual(p_31_bissexto[2].vencimento, date(2024, 3, 31))

        # Transição dezembro -> janeiro (31/12/2025 -> 31/01/2026 -> 28/02/2026 -> 31/03/2026)
        p_virada = Pagamento.gerar_parcelas(6, Decimal("1399.90"), 12, "cartao_credito", date(2025, 12, 31))
        self.assertEqual(p_virada[0].vencimento, date(2025, 12, 31))
        self.assertEqual(p_virada[1].vencimento, date(2026, 1, 31))
        self.assertEqual(p_virada[2].vencimento, date(2026, 2, 28))
        self.assertEqual(p_virada[3].vencimento, date(2026, 3, 31))
        self.assertEqual(p_virada[11].vencimento, date(2026, 11, 30))

        # Ausência de parcelas duplicadas
        numeros = [p.numero_parcela for p in p_virada]
        self.assertEqual(numeros, list(range(1, 13)))
        self.assertEqual(len(set(p.vencimento for p in p_virada)), 12)

    # ------------------------------------------------------------------
    # 5. REGRESSÃO DE REGRAS COMERCIAIS E CANCELAMENTO ATUAL
    # ------------------------------------------------------------------

    def test_10_regressao_matricula_ativa_imediata_com_pagamentos_pendentes_e_modalidades_liberadas(self):
        """
        Confirma preservação integral das regras comerciais:
        - Contratação mensal gera 1 cobrança demonstrativa de 30 dias.
        - Matrícula fica imediatamente 'ativa' mesmo com pagamento 'pendente'.
        - Modalidades do plano ficam liberadas imediatamente no painel e em /minha-matricula.
        """
        self._login_aluno()

        with self.app.app_context():
            ok, mat, msg = EnrollmentService.contratar_plano_demonstrativo(
                aluno_id=1,
                plano_slug="premium",
                opcao_pagamento_id=3,
                forma_pagamento="pix",
            )
            self.assertTrue(ok, msg)
            self.assertEqual(mat.status, "ativa")
            self.assertEqual((mat.data_fim - mat.data_inicio).days, 30)
            self.assertEqual(mat.valor_total_contratado, Decimal("139.90"))

            parcelas = PaymentService.listar_pagamentos_por_matricula(mat.id)
            self.assertEqual(len(parcelas), 1)
            self.assertEqual(parcelas[0].status, "pendente")
            self.assertIsNone(parcelas[0].pagamento_data)
            self.assertGreater(len(mat.modalidades), 0)

        res_painel = self.client.get("/aluno/painel")
        self.assertEqual(res_painel.status_code, 200)
        html_painel = res_painel.get_data(as_text=True)
        self.assertIn("Acesso Liberado para Treinos", html_painel)
        self.assertIn("Modalidades Liberadas para Você:", html_painel)

    def test_11_cancelamento_atual_preserva_pagos_estornados_e_executa_rollback_em_falha(self):
        """
        Confirma o comportamento transacional atual do cancelamento:
        - Preserva parcelas pagas, estornadas e já canceladas sem apagar histórico.
        - Executa rollback na transação PostgreSQL quando ocorre falha ao atualizar pagamentos.
        """
        with self.app.app_context():
            ok, mat, _ = EnrollmentService.contratar_plano_demonstrativo(
                aluno_id=1,
                plano_slug="anual",
                opcao_pagamento_id=5,
                forma_pagamento="cartao_credito",
            )
            self.assertTrue(ok)
            parcelas = PaymentService.listar_pagamentos_por_matricula(mat.id)
            parcelas[0].status = "pago"
            parcelas[1].status = "estornado"
            parcelas[2].status = "cancelado"

            ok_canc, _ = EnrollmentService.cancelar_matricula(aluno_id=1, matricula_id=mat.id)
            self.assertTrue(ok_canc)

            parcelas_pos = PaymentService.listar_pagamentos_por_matricula(mat.id)
            self.assertEqual(len(parcelas_pos), 12)  # nenhum registro apagado
            self.assertEqual(parcelas_pos[0].status, "pago")
            self.assertEqual(parcelas_pos[1].status, "estornado")
            self.assertEqual(parcelas_pos[2].status, "cancelado")
            self.assertTrue(all(p.status == "cancelado" for p in parcelas_pos[3:]))

            # Rollback transacional em falha durante cancelamento via PostgreSQL
            cursor_mock = MagicMock()
            conn_mock = MagicMock()
            conn_mock.cursor.return_value.__enter__.return_value = cursor_mock
            mat_ativa_db = Matricula(
                id=77,
                aluno_id=1,
                plano_id=1,
                data_inicio=hoje_brasilia(),
                data_fim=hoje_brasilia() + timedelta(days=30),
                status="ativa",
            )

            with patch("app.services.enrollment_service.EnrollmentRepository.find_by_id", return_value=mat_ativa_db):
                with patch("app.services.enrollment_service.get_db_connection", return_value=conn_mock):
                    with patch(
                        "app.services.enrollment_service.PaymentRepository.cancel_pending_by_matricula_id",
                        side_effect=RuntimeError("Erro simulado ao cancelar parcelas"),
                    ):
                        ok_fail, msg_fail = EnrollmentService.cancelar_matricula(aluno_id=1, matricula_id=77)
                        self.assertFalse(ok_fail)
                        self.assertIn("Erro simulado ao cancelar parcelas", msg_fail)
                        # Context manager `with conn:` recebe a exceção em __exit__ para efetuar ROLLBACK
                        exit_args = conn_mock.__exit__.call_args[0]
                        self.assertIs(exit_args[0], RuntimeError)

    # ------------------------------------------------------------------
    # 6. CANCELAMENTO — REGRA DEFINITIVA (ALTERNATIVA A)
    # ------------------------------------------------------------------

    def test_12_cancelamento_alternativa_a_todos_os_cenarios_de_status_e_vencimento(self):
        """
        Valida todos os 6 cenários de cobranças no cancelamento (Alternativa A):
        - pendente com vencimento futuro (> hoje) -> cancelado
        - pendente com vencimento no próprio dia (== hoje) -> cancelado
        - pendente com vencimento passado (< hoje) -> atrasado
        - atrasado -> preservado
        - pago (alterado manualmente no banco com pagamento_data) -> preservado
        - cancelado -> preservado
        - estornado -> preservado
        Nenhum registro ou histórico financeiro é apagado.
        """
        hoje = date(2026, 8, 15)
        momento_br = datetime(2026, 8, 15, 14, 0, 0, tzinfo=get_brasilia_timezone())
        data_pag_manual = datetime(2026, 6, 15, 10, 30, 0)

        mat = Matricula(
            id=200,
            aluno_id=1,
            plano_id=4,
            data_inicio=date(2026, 5, 15),
            data_fim=date(2027, 5, 15),
            status="ativa",
            opcao_pagamento_id=5,
            tipo_cobranca="mensal",
            valor_cobranca=Decimal("116.66"),
            valor_total_contratado=Decimal("1399.90"),
            quantidade_parcelas=7,
        )
        EnrollmentRepository._TEST_MATRICULAS[200] = mat

        parcelas_iniciais = [
            # 1. Pago manualmente no banco
            Pagamento(id=1, matricula_id=200, numero_parcela=1, valor=Decimal("116.66"), vencimento=date(2026, 5, 15), forma_pagamento="pix", status="pago", pagamento_data=data_pag_manual),
            # 2. Estornado
            Pagamento(id=2, matricula_id=200, numero_parcela=2, valor=Decimal("116.66"), vencimento=date(2026, 6, 15), forma_pagamento="cartao_credito", status="estornado", pagamento_data=None),
            # 3. Já atrasado
            Pagamento(id=3, matricula_id=200, numero_parcela=3, valor=Decimal("116.66"), vencimento=date(2026, 7, 10), forma_pagamento="cartao_credito", status="atrasado", pagamento_data=None),
            # 4. Pendente com vencimento passado (ontem: 2026-08-14) -> deve virar atrasado
            Pagamento(id=4, matricula_id=200, numero_parcela=4, valor=Decimal("116.66"), vencimento=date(2026, 8, 14), forma_pagamento="cartao_credito", status="pendente", pagamento_data=None),
            # 5. Pendente com vencimento NO PRÓPRIO DIA (2026-08-15) -> deve virar cancelado
            Pagamento(id=5, matricula_id=200, numero_parcela=5, valor=Decimal("116.66"), vencimento=hoje, forma_pagamento="cartao_credito", status="pendente", pagamento_data=None),
            # 6. Pendente com vencimento futuro (2026-09-15) -> deve virar cancelado
            Pagamento(id=6, matricula_id=200, numero_parcela=6, valor=Decimal("116.66"), vencimento=date(2026, 9, 15), forma_pagamento="cartao_credito", status="pendente", pagamento_data=None),
            # 7. Já cancelado anteriormente -> deve permanecer cancelado
            Pagamento(id=7, matricula_id=200, numero_parcela=7, valor=Decimal("116.66"), vencimento=date(2026, 10, 15), forma_pagamento="cartao_credito", status="cancelado", pagamento_data=None),
        ]
        for p in parcelas_iniciais:
            PaymentRepository._TEST_PAGAMENTOS[p.id] = p

        with self.app.app_context():
            with patch("app.utils.datetime_utils.agora_brasilia", return_value=momento_br):
                sucesso, msg = EnrollmentService.cancelar_matricula(aluno_id=1, matricula_id=200)
                self.assertTrue(sucesso, msg)

            mat_pos = EnrollmentRepository.find_by_id(200)
            self.assertEqual(mat_pos.status, "cancelada")

            parcelas_pos = {p.numero_parcela: p for p in PaymentService.listar_pagamentos_por_matricula(200)}
            # Nenhum registro apagado
            self.assertEqual(len(parcelas_pos), 7)

            # Preserva pago manualmente no banco + pagamento_data intacta
            self.assertEqual(parcelas_pos[1].status, "pago")
            self.assertEqual(parcelas_pos[1].pagamento_data, data_pag_manual)

            # Preserva estornado
            self.assertEqual(parcelas_pos[2].status, "estornado")

            # Preserva atrasado
            self.assertEqual(parcelas_pos[3].status, "atrasado")

            # Pendente vencido (< hoje_brasilia) -> convertido para atrasado
            self.assertEqual(parcelas_pos[4].status, "atrasado")
            self.assertIsNone(parcelas_pos[4].pagamento_data)

            # Pendente com vencimento no próprio dia (== hoje_brasilia) -> cancelado
            self.assertEqual(parcelas_pos[5].status, "cancelado")

            # Pendente futuro (> hoje_brasilia) -> cancelado
            self.assertEqual(parcelas_pos[6].status, "cancelado")

            # Já cancelado -> preservado cancelado
            self.assertEqual(parcelas_pos[7].status, "cancelado")

    def test_13_cancelamento_usa_hoje_brasilia_perto_da_meia_noite_utc(self):
        """
        Simula 22h30 em Brasília (01h30 UTC do dia seguinte):
        - Parcela com vencimento 10/05 (hoje em Brasília, ontem em UTC) deve ser CANCELADA, não marcada atrasada.
        - Parcela com vencimento 09/05 (ontem em Brasília) deve virar ATRASADA.
        """
        # 2026-05-11 01:30 UTC == 2026-05-10 22:30 BRT
        momento_br_2230 = datetime(2026, 5, 10, 22, 30, 0, tzinfo=get_brasilia_timezone())

        mat = Matricula(
            id=201,
            aluno_id=1,
            plano_id=4,
            data_inicio=date(2026, 4, 10),
            data_fim=date(2027, 4, 10),
            status="ativa",
        )
        EnrollmentRepository._TEST_MATRICULAS[201] = mat

        PaymentRepository._TEST_PAGAMENTOS[10] = Pagamento(
            id=10, matricula_id=201, numero_parcela=1, valor=Decimal("116.66"),
            vencimento=date(2026, 5, 9), forma_pagamento="cartao_credito", status="pendente"
        )
        PaymentRepository._TEST_PAGAMENTOS[11] = Pagamento(
            id=11, matricula_id=201, numero_parcela=2, valor=Decimal("116.66"),
            vencimento=date(2026, 5, 10), forma_pagamento="cartao_credito", status="pendente"
        )

        with self.app.app_context():
            with patch("app.utils.datetime_utils.agora_brasilia", return_value=momento_br_2230):
                sucesso, _ = EnrollmentService.cancelar_matricula(aluno_id=1, matricula_id=201)
                self.assertTrue(sucesso)

            parcelas = {p.numero_parcela: p for p in PaymentService.listar_pagamentos_por_matricula(201)}
            self.assertEqual(parcelas[1].status, "atrasado")   # 09/05 < 10/05 BRT
            self.assertEqual(parcelas[2].status, "cancelado")  # 10/05 == 10/05 BRT

    def test_14_cancelamento_sql_transacional_alternativa_a_mesma_transacao_e_rollback(self):
        """
        Valida via mock de conexão/cursor PostgreSQL:
        1. UPDATE matriculas e UPDATE pagamentos com CASE WHEN vencimento >= %s rodam no mesmo cursor/transação.
        2. Parâmetro de data enviado ao SQL é hoje_brasilia().
        3. Falha na atualização de pagamentos aciona rollback da transação inteira.
        """
        data_ref = date(2026, 9, 20)
        cursor_mock = MagicMock()
        cursor_mock.rowcount = 3
        conn_mock = MagicMock()
        conn_mock.cursor.return_value.__enter__.return_value = cursor_mock

        mat_db = Matricula(
            id=300,
            aluno_id=1,
            plano_id=4,
            data_inicio=date(2026, 8, 20),
            data_fim=date(2027, 8, 20),
            status="ativa",
        )

        with self.app.app_context():
            with patch("app.services.enrollment_service.hoje_brasilia", return_value=data_ref):
                with patch("app.services.enrollment_service.EnrollmentRepository.find_by_id", return_value=mat_db):
                    with patch("app.services.enrollment_service.get_db_connection", return_value=conn_mock):
                        sucesso, msg = EnrollmentService.cancelar_matricula(aluno_id=1, matricula_id=300)
                        self.assertTrue(sucesso, msg)

        self.assertEqual(len(cursor_mock.execute.call_args_list), 2)
        sql_mat, params_mat = cursor_mock.execute.call_args_list[0][0]
        sql_pag, params_pag = cursor_mock.execute.call_args_list[1][0]

        self.assertIn("UPDATE matriculas SET status = %s WHERE id = %s", sql_mat)
        self.assertEqual(params_mat, ("cancelada", 300))

        self.assertIn("UPDATE pagamentos", sql_pag)
        self.assertIn("WHEN vencimento >= %s THEN 'cancelado'", sql_pag)
        self.assertIn("ELSE 'atrasado'", sql_pag)
        self.assertIn("AND status = 'pendente'", sql_pag)
        self.assertEqual(params_pag, (data_ref, 300))

        # Agora simula falha no 2º execute (UPDATE pagamentos) -> rollback transacional
        cursor_fail = MagicMock()
        cursor_fail.execute.side_effect = [None, RuntimeError("Falha simulada no UPDATE pagamentos")]
        conn_fail = MagicMock()
        conn_fail.cursor.return_value.__enter__.return_value = cursor_fail

        with self.app.app_context():
            with patch("app.services.enrollment_service.hoje_brasilia", return_value=data_ref):
                with patch("app.services.enrollment_service.EnrollmentRepository.find_by_id", return_value=mat_db):
                    with patch("app.services.enrollment_service.get_db_connection", return_value=conn_fail):
                        sucesso_fail, msg_fail = EnrollmentService.cancelar_matricula(aluno_id=1, matricula_id=300)
                        self.assertFalse(sucesso_fail)
                        self.assertIn("Falha simulada no UPDATE pagamentos", msg_fail)
                        exit_args = conn_fail.__exit__.call_args[0]
                        self.assertIs(exit_args[0], RuntimeError)


if __name__ == "__main__":
    unittest.main()
