import re
import subprocess
import unittest
from datetime import date
from unittest.mock import MagicMock, patch
from werkzeug.security import check_password_hash, generate_password_hash

from app import create_app
from app.config import TestingConfig
from app.models.academy import Modalidade
from app.models.user import Aluno, User
from app.repositories.modality_repository import ModalityRepository
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService


class PlanModalitiesAndPasswordToggleTestCase(unittest.TestCase):
    """
    Suíte de testes automatizados para:
    1. Modalidades dinâmicas conforme o plano no cadastro (API JSON, SSR, validação backend contra manipulação,
       plano sem modalidades e modalidades inativas).
    2. Visualização de senha acessível na alteração de senha (/aluno/perfil) e preservação do envio do formulário.
    """

    def setUp(self):
        self.app = create_app(TestingConfig)
        self.client = self.app.test_client()

        UserRepository._TEST_USERS.clear()
        UserRepository._TEST_ALUNOS.clear()
        UserRepository._TEST_ID_SEQ = 1

        self.senha_inicial = "SenhaSegura123"
        self.user_aluno = User(
            id=1,
            nome="Beatriz Lima",
            email="beatriz.lima@teste.com",
            senha=generate_password_hash(self.senha_inicial),
            tipo="aluno",
            ativo=True,
        )
        UserRepository._TEST_USERS[1] = self.user_aluno

        self.aluno = Aluno(
            id=1,
            usuario_id=1,
            data_nascimento=date(1997, 4, 22),
            telefone="(11) 98765-4321",
            data_cadastro=date.today(),
            objetivo="Condicionamento físico",
            usuario=self.user_aluno,
        )
        UserRepository._TEST_ALUNOS[1] = self.aluno

    @staticmethod
    def _extract_csrf(html: str) -> str:
        m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
        assert m is not None, "Token CSRF não encontrado no HTML renderizado"
        return m.group(1)

    def _find_user_by_email(self, email: str):
        with self.app.app_context():
            return UserRepository.find_by_email(email)

    def _login_aluno(self):
        with self.client.session_transaction() as sess:
            sess["user_id"] = self.user_aluno.id
            sess["user_nome"] = self.user_aluno.nome
            sess["user_email"] = self.user_aluno.email
            sess["user_tipo"] = self.user_aluno.tipo
            with self.app.app_context():
                sess["auth_fingerprint"] = AuthService.get_password_fingerprint(self.user_aluno.senha)

    # ------------------------------------------------------------------
    # 1. API JSON E CARREGAMENTO DINÂMICO DE MODALIDADES POR PLANO
    # ------------------------------------------------------------------

    def test_01_api_retorna_modalidades_corretas_para_cada_plano_e_404_para_invalido(self):
        """Valida GET /api/planos/<slug>/modalidades para Essencial, Perfomance, Premium, Anual e inválido."""
        esperado = {
            "essencial": ["musculacao"],
            "perfomance": ["musculacao", "boxe", "jiu-jitsu", "funcional"],
            "premium": ["musculacao", "boxe", "jiu-jitsu", "funcional", "crossfit"],
            "anual": ["musculacao", "boxe", "jiu-jitsu", "funcional", "crossfit"],
        }

        for slug, mods_esperadas in esperado.items():
            res = self.client.get(f"/api/planos/{slug}/modalidades")
            self.assertEqual(res.status_code, 200, f"Falha para plano {slug}")
            data = res.get_json()
            self.assertEqual(data["plano"]["slug"], slug)
            slugs_retornados = [m["slug"] for m in data["modalidades"]]
            self.assertEqual(slugs_retornados, mods_esperadas)

        # Plano inexistente -> 404
        res_404 = self.client.get("/api/planos/plano-inexistente/modalidades")
        self.assertEqual(res_404.status_code, 404)
        self.assertEqual(res_404.get_json()["modalidades"], [])

    def test_02_get_cadastro_carrega_modalidades_conforme_plano_na_url_e_desmarca_incompativel(self):
        """
        Valida GET /cadastro:
        - Sem plano -> select desabilitado pedindo para escolher um plano.
        - ?plano=essencial -> exibe somente Musculação (sem Boxe/CrossFit).
        - ?plano=essencial&modalidade=crossfit -> desmarca crossfit automaticamente.
        - ?plano=perfomance&modalidade=boxe -> preserva boxe selecionado e não inclui CrossFit.
        """
        # Sem plano selecionado
        res_vazio = self.client.get("/cadastro")
        self.assertEqual(res_vazio.status_code, 200)
        html_vazio = res_vazio.get_data(as_text=True)
        self.assertIn("Selecione primeiro um plano", html_vazio)
        self.assertIn('data-modalidades-url-template="/api/planos/__PLANO__/modalidades"', html_vazio)

        # Com plano Essencial e modalidade incompatível na URL
        res_ess = self.client.get("/cadastro?plano=essencial&modalidade=crossfit")
        self.assertEqual(res_ess.status_code, 200)
        html_ess = res_ess.get_data(as_text=True)
        self.assertIn('value="essencial" selected', html_ess)
        self.assertIn('value="musculacao"', html_ess)
        self.assertNotIn('value="crossfit"', html_ess)
        self.assertNotIn('value="boxe"', html_ess)
        self.assertIn('data-initial-value=""', html_ess)
        self.assertIn('data-server-rendered="true"', html_ess)
        self.assertIn('data-rendered-plan="essencial"', html_ess)

        # Com plano Perfomance e modalidade compatível (boxe)
        res_perf = self.client.get("/cadastro?plano=perfomance&modalidade=boxe")
        self.assertEqual(res_perf.status_code, 200)
        html_perf = res_perf.get_data(as_text=True)
        self.assertIn('value="perfomance" selected', html_perf)
        self.assertIn('value="boxe" selected', html_perf)
        self.assertNotIn('value="crossfit"', html_perf)

    def test_03_post_cadastro_rejeita_modalidade_incompativel_via_requisicao_manipulada(self):
        """
        Valida que o backend bloqueia HTTP 400 quando uma requisição manipulada envia
        modalidade que não pertence ao plano (ex.: CrossFit ou Boxe no plano Essencial,
        ou CrossFit no plano Perfomance, ou lista manipulada).
        """
        res_get = self.client.get("/cadastro?plano=essencial")
        csrf_token = self._extract_csrf(res_get.get_data(as_text=True))

        # 1. CrossFit no plano Essencial -> 400, usuário não criado, seleção desmarcada
        res_bad = self.client.post(
            "/cadastro",
            data={
                "csrf_token": csrf_token,
                "nome": "Carlos Manipulador",
                "email": "carlos.manip@teste.com",
                "telefone": "(11) 99999-1234",
                "data_nascimento": "1995-05-10",
                "plano": "essencial",
                "modalidade": "crossfit",
                "senha": "SenhaValida123",
                "confirmar": "SenhaValida123",
            },
        )
        self.assertEqual(res_bad.status_code, 400)
        html_bad = res_bad.get_data(as_text=True)
        self.assertIn("não está disponível para o plano Essencial", html_bad)
        self.assertIn('value="musculacao"', html_bad)
        self.assertNotIn('value="crossfit"', html_bad)
        self.assertIsNone(self._find_user_by_email("carlos.manip@teste.com"))

        # 2. CrossFit no plano Perfomance -> 400
        csrf_2 = self._extract_csrf(html_bad)
        res_bad_perf = self.client.post(
            "/cadastro",
            data={
                "csrf_token": csrf_2,
                "nome": "Carlos Manipulador",
                "email": "carlos.perf@teste.com",
                "telefone": "(11) 99999-1234",
                "data_nascimento": "1995-05-10",
                "plano": "perfomance",
                "modalidade": "crossfit",
                "senha": "SenhaValida123",
                "confirmar": "SenhaValida123",
            },
        )
        self.assertEqual(res_bad_perf.status_code, 400)
        self.assertIn("não está disponível para o plano Perfomance", res_bad_perf.get_data(as_text=True))
        self.assertIsNone(self._find_user_by_email("carlos.perf@teste.com"))

        # 3. Payload multi-valor manipulado (uma válida + uma inválida) -> 400
        csrf_3 = self._extract_csrf(res_bad_perf.get_data(as_text=True))
        res_multi = self.client.post(
            "/cadastro",
            data={
                "csrf_token": csrf_3,
                "nome": "Carlos Manipulador",
                "email": "carlos.multi@teste.com",
                "telefone": "(11) 99999-1234",
                "data_nascimento": "1995-05-10",
                "plano": "essencial",
                "modalidade": ["musculacao", "boxe"],
                "senha": "SenhaValida123",
                "confirmar": "SenhaValida123",
            },
        )
        self.assertEqual(res_multi.status_code, 400)
        self.assertIsNone(self._find_user_by_email("carlos.multi@teste.com"))

    def test_04_plano_sem_modalidades_disponiveis_exibe_mensagem_e_rejeita_forjada(self):
        """Valida comportamento quando um plano não possui nenhuma modalidade vinculada ativa."""
        with patch.object(ModalityRepository, "get_by_plan_id", return_value=[]):
            res_api = self.client.get("/api/planos/essencial/modalidades")
            self.assertEqual(res_api.status_code, 200)
            self.assertEqual(res_api.get_json()["modalidades"], [])

            res_get = self.client.get("/cadastro?plano=essencial")
            self.assertEqual(res_get.status_code, 200)
            html_get = res_get.get_data(as_text=True)
            self.assertIn("Este plano não possui modalidades disponíveis no momento.", html_get)
            self.assertIn("Nenhuma modalidade disponível para este plano", html_get)

            # Envio manipulando modalidade quando plano não tem nenhuma -> 400
            csrf_1 = self._extract_csrf(html_get)
            res_forjada = self.client.post(
                "/cadastro",
                data={
                    "csrf_token": csrf_1,
                    "nome": "Sem Mod",
                    "email": "semmod.forjada@teste.com",
                    "telefone": "(11) 99999-1234",
                    "data_nascimento": "1995-05-10",
                    "plano": "essencial",
                    "modalidade": "musculacao",
                    "senha": "SenhaValida123",
                    "confirmar": "SenhaValida123",
                },
            )
            self.assertEqual(res_forjada.status_code, 400)
            self.assertIn("não possui modalidades disponíveis", res_forjada.get_data(as_text=True))

            # Envio legítimo sem modalidade quando plano não possui nenhuma -> aceito (302)
            csrf_2 = self._extract_csrf(res_forjada.get_data(as_text=True))
            res_ok = self.client.post(
                "/cadastro",
                data={
                    "csrf_token": csrf_2,
                    "nome": "Sem Mod Valido",
                    "email": "semmod.ok@teste.com",
                    "telefone": "(11) 99999-1234",
                    "data_nascimento": "1995-05-10",
                    "plano": "essencial",
                    "modalidade": "",
                    "senha": "SenhaValida123",
                    "confirmar": "SenhaValida123",
                },
                follow_redirects=False,
            )
            self.assertEqual(res_ok.status_code, 302)
            self.assertIsNotNone(self._find_user_by_email("semmod.ok@teste.com"))

    def test_05_modalidades_inativas_sao_filtradas_na_api_sql_e_rejeitadas_no_cadastro(self):
        """
        Garante que modalidades com ativo=False não aparecem na API nem no formulário,
        que o SQL utiliza consulta parametrizada com m.ativo = TRUE e que envio manipulado é bloqueado.
        """
        dados_com_inativa = [
            Modalidade(id=1, slug="musculacao", nome="Musculação", descricao="", tag="Força", ativo=True),
            Modalidade(id=2, slug="boxe", nome="Boxe", descricao="", tag="Agilidade", ativo=False),  # INATIVA
            Modalidade(id=3, slug="jiu-jitsu", nome="Jiu-Jitsu", descricao="", tag="Controle", ativo=True),
            Modalidade(id=4, slug="funcional", nome="Funcional", descricao="", tag="Mobilidade", ativo=True),
            Modalidade(id=5, slug="crossfit", nome="CrossFit", descricao="", tag="Resistência", ativo=True),
        ]

        with patch.object(ModalityRepository, "_DATA", dados_com_inativa):
            res_api = self.client.get("/api/planos/premium/modalidades")
            self.assertEqual(res_api.status_code, 200)
            slugs = [m["slug"] for m in res_api.get_json()["modalidades"]]
            self.assertNotIn("boxe", slugs)
            self.assertIn("musculacao", slugs)

            res_get = self.client.get("/cadastro?plano=premium")
            csrf_tok = self._extract_csrf(res_get.get_data(as_text=True))
            self.assertNotIn('value="boxe"', res_get.get_data(as_text=True))

            res_post = self.client.post(
                "/cadastro",
                data={
                    "csrf_token": csrf_tok,
                    "nome": "Teste Inativa",
                    "email": "inativa.mod@teste.com",
                    "telefone": "(11) 99999-1234",
                    "data_nascimento": "1995-05-10",
                    "plano": "premium",
                    "modalidade": "boxe",  # inativa -> deve ser bloqueada!
                    "senha": "SenhaValida123",
                    "confirmar": "SenhaValida123",
                },
            )
            self.assertEqual(res_post.status_code, 400)
            self.assertIsNone(self._find_user_by_email("inativa.mod@teste.com"))

        # Valida consulta SQL parametrizada em ModalityRepository.get_by_plan_id
        cursor_mock = MagicMock()
        cursor_mock.fetchall.return_value = []
        conn_mock = MagicMock()
        conn_mock.cursor.return_value.__enter__.return_value = cursor_mock

        with self.app.app_context():
            with patch("app.repositories.modality_repository.get_db_connection", return_value=conn_mock):
                ModalityRepository.get_by_plan_id(2, only_active=True)

        sql, params = cursor_mock.execute.call_args[0]
        self.assertIn("INNER JOIN plano_modalidades pm ON pm.modalidade_id = m.id", sql)
        self.assertIn("WHERE pm.plano_id = %s AND m.ativo = TRUE", sql)
        self.assertEqual(params, (2,))

    def test_06_preserva_modalidades_do_plano_apos_erro_validacao_no_post_cadastro(self):
        """Após erro de validação (ex.: senha curta), re-renderiza apenas as modalidades do plano selecionado."""
        res_get = self.client.get("/cadastro?plano=essencial")
        csrf_tok = self._extract_csrf(res_get.get_data(as_text=True))

        res_err = self.client.post(
            "/cadastro",
            data={
                "csrf_token": csrf_tok,
                "nome": "Aluno Erro Senha",
                "email": "errosenha@teste.com",
                "telefone": "(11) 99999-1234",
                "data_nascimento": "1995-05-10",
                "plano": "essencial",
                "modalidade": "musculacao",
                "senha": "123",
                "confirmar": "123",
            },
        )
        self.assertEqual(res_err.status_code, 400)
        html_err = res_err.get_data(as_text=True)
        self.assertIn('value="essencial" selected', html_err)
        self.assertIn('value="musculacao" selected', html_err)
        self.assertNotIn('value="crossfit"', html_err)

    # ------------------------------------------------------------------
    # 2. VISUALIZAÇÃO DE SENHA NA ALTERAÇÃO DE SENHA (/aluno/perfil)
    # ------------------------------------------------------------------

    def test_07_alteracao_senha_possui_botoes_acessiveis_individuais_para_todos_os_campos(self):
        """
        Valida que /aluno/perfil renderiza botões individuais de mostrar/ocultar senha
        para senha_atual, nova_senha e confirmar_senha, acessíveis por teclado e leitores de tela,
        preservando atributos/validações e carregando password_toggle.js.
        """
        self._login_aluno()
        res = self.client.get("/aluno/perfil")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Todos os 3 campos mantêm type="password" e validações originais
        self.assertIn('type="password" class="form-control" id="senha_atual" name="senha_atual"', html)
        self.assertIn('type="password" class="form-control" id="nova_senha" name="nova_senha" minlength="8"', html)
        self.assertIn('type="password" class="form-control" id="confirmar_senha" name="confirmar_senha" minlength="8"', html)

        # Botões acessíveis independentes vinculados via aria-controls
        for field_id, label_show, label_hide in [
            ("senha_atual", "Mostrar senha atual", "Ocultar senha atual"),
            ("nova_senha", "Mostrar nova senha", "Ocultar nova senha"),
            ("confirmar_senha", "Mostrar confirmação da nova senha", "Ocultar confirmação da nova senha"),
        ]:
            self.assertIn(f'aria-controls="{field_id}"', html)
            self.assertIn(f'aria-label="{label_show}"', html)
            self.assertIn(f'data-label-show="{label_show}"', html)
            self.assertIn(f'data-label-hide="{label_hide}"', html)

        self.assertEqual(html.count("data-toggle-senha"), 3)
        self.assertEqual(html.count('aria-pressed="false"'), 3)
        self.assertIn('min-width: 44px;', html)
        self.assertIn('min-height: 44px;', html)
        self.assertIn("js/password_toggle.js", html)

        # Script estático existe e responde HTTP 200
        res_js = self.client.get("/static/js/password_toggle.js")
        self.assertEqual(res_js.status_code, 200)
        js_body = res_js.get_data(as_text=True)
        self.assertIn('campo.type = visivel ? "text" : "password"', js_body)
        self.assertIn("aria-pressed", js_body)
        self.assertIn("aria-label", js_body)

    def test_08_envio_formulario_alteracao_senha_continua_funcionando_com_csrf(self):
        """Valida que os controles visuais de senha não interferem no CSRF nem na persistência da alteração."""
        self._login_aluno()
        res_perfil = self.client.get("/aluno/perfil")
        csrf_token = self._extract_csrf(res_perfil.get_data(as_text=True))

        res_post = self.client.post(
            "/aluno/alterar-senha",
            data={
                "csrf_token": csrf_token,
                "senha_atual": self.senha_inicial,
                "nova_senha": "NovaSenhaVisivel123",
                "confirmar_senha": "NovaSenhaVisivel123",
            },
            follow_redirects=True,
        )
        self.assertEqual(res_post.status_code, 200)
        self.assertIn("Senha alterada com sucesso!", res_post.get_data(as_text=True))
        self.assertTrue(check_password_hash(self.user_aluno.senha, "NovaSenhaVisivel123"))
        self.assertFalse(check_password_hash(self.user_aluno.senha, self.senha_inicial))

    # ------------------------------------------------------------------
    # 3. AJUSTES FINAIS: MODALIDADE VAZIA/AUSENTE E COMPORTAMENTO JS SSR
    # ------------------------------------------------------------------

    def test_09_post_cadastro_rejeita_modalidade_vazia_ou_ausente_quando_plano_possui_modalidades(self):
        """
        Valida no backend que, para plano com modalidades ativas (ex.: Essencial):
        - POST com modalidade vazia ('') retorna 400 e não cria usuário.
        - POST com modalidade somente espaços ('   ') retorna 400 e não cria usuário.
        - POST omitindo completamente o campo 'modalidade' retorna 400 e não cria usuário.
        - POST com lista contendo valor vazio (['musculacao', '']) retorna 400 e não cria usuário.
        """
        res_get = self.client.get("/cadastro?plano=essencial")
        csrf_tok = self._extract_csrf(res_get.get_data(as_text=True))

        casos = [
            ("vazia@teste.com", {"modalidade": ""}),
            ("espacos@teste.com", {"modalidade": "   "}),
            ("ausente@teste.com", {}),
            ("mista.vazia@teste.com", {"modalidade": ["musculacao", ""]}),
        ]

        for email_caso, extra_mod in casos:
            payload = {
                "csrf_token": csrf_tok,
                "nome": "Aluno Sem Modalidade",
                "email": email_caso,
                "telefone": "(11) 99999-1234",
                "data_nascimento": "1995-05-10",
                "plano": "essencial",
                "senha": "SenhaValida123",
                "confirmar": "SenhaValida123",
            }
            payload.update(extra_mod)

            res = self.client.post("/cadastro", data=payload)
            self.assertEqual(res.status_code, 400, f"Deveria rejeitar caso {email_caso}")
            html = res.get_data(as_text=True)
            self.assertIn("Selecione uma modalidade válida disponível para o plano Essencial", html)
            self.assertIsNone(self._find_user_by_email(email_caso))
            csrf_tok = self._extract_csrf(html)

    def test_10_js_cadastro_evita_fetch_redundante_no_ssr_evita_aviso_url_e_avisa_na_troca_real(self):
        """
        Executa app/static/js/cadastro.js em DOM simulado (Node.js — não substitui navegador real) para validar:
        1. Carregamento inicial com SSR (plano=essencial&modalidade=crossfit descartado pelo servidor):
           - 0 chamadas fetch redundantes.
           - Opções SSR preservadas mesmo que fetch falhe.
           - Nenhum aviso indevido em #modalidade-info.
        2. Troca real de plano (essencial -> perfomance -> seleciona boxe -> essencial):
           - Chama a API dinamicamente em cada troca.
           - Desmarca boxe e exibe aviso correto em #modalidade-info.
        """
        node_script = r"""
const fs = require('fs');
const vm = require('vm');

function criarAmbiente({ search, planoValor, serverRendered, renderedPlan, initialValue, opcoesIniciais, apiMap, falharFetch = false }) {
  let fetchCalls = 0;
  function mkEl(id, tag) {
    const listeners = {};
    const attrs = {};
    const children = [];
    return {
      id, tagName: tag, value: '', disabled: false, required: true, textContent: '', dataset: {},
      set innerHTML(v) { if (v === '') children.length = 0; },
      children,
      appendChild: (c) => children.push(c),
      getAttribute: (k) => attrs[k] ?? null,
      setAttribute: (k, v) => { attrs[k] = String(v); },
      removeAttribute: (k) => { delete attrs[k]; },
      querySelector: () => null,
      addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
      dispatch: (ev) => (listeners[ev] || []).forEach(fn => fn({ target: this })),
      focus: () => {},
    };
  }
  const els = {
    'cadastro-form': mkEl('cadastro-form', 'FORM'),
    plano: mkEl('plano', 'SELECT'),
    modalidade: mkEl('modalidade', 'SELECT'),
    'modalidade-info': mkEl('modalidade-info', 'P'),
    'modalidade-erro': mkEl('modalidade-erro', 'P'),
    'cadastro-status': mkEl('cadastro-status', 'P'),
  };
  els.plano.value = planoValor;
  els.modalidade.value = initialValue;
  els.modalidade.dataset.modalidadesUrlTemplate = '/api/planos/__PLANO__/modalidades';
  els.modalidade.dataset.serverRendered = serverRendered ? 'true' : 'false';
  els.modalidade.dataset.renderedPlan = renderedPlan;
  els.modalidade.dataset.initialValue = initialValue;
  opcoesIniciais.forEach(o => els.modalidade.appendChild(o));

  const doc = {
    addEventListener: (ev, fn) => { if (ev === 'DOMContentLoaded') fn(); },
    getElementById: (id) => els[id] || null,
    querySelectorAll: () => [],
    createElement: (t) => ({ tagName: t.toUpperCase(), value: '', textContent: '', disabled: false, selected: false }),
  };
  const fakeFetch = async (url) => {
    fetchCalls += 1;
    if (falharFetch) throw new Error('Rede indisponivel');
    const slug = url.split('/')[3];
    const body = apiMap[slug];
    return { ok: Boolean(body), status: body ? 200 : 404, json: async () => body };
  };
  vm.runInNewContext(fs.readFileSync('app/static/js/cadastro.js', 'utf8'), {
    document: doc,
    window: { location: { search } },
    URLSearchParams,
    CSS: { escape: (s) => s },
    AbortController,
    fetch: fakeFetch,
  });
  return { els, getFetchCalls: () => fetchCalls };
}

(async () => {
  const apiMap = {
    essencial: { plano: { slug: 'essencial' }, modalidades: [{ slug: 'musculacao', nome: 'Musculação', tag: 'Força' }] },
    perfomance: { plano: { slug: 'perfomance' }, modalidades: [{ slug: 'musculacao', nome: 'Musculação', tag: 'Força' }, { slug: 'boxe', nome: 'Boxe', tag: 'Agilidade' }] },
  };

  // Cenário A: GET /cadastro?plano=essencial&modalidade=crossfit (SSR já validou e descartou crossfit)
  const envA = criarAmbiente({
    search: '?plano=essencial&modalidade=crossfit',
    planoValor: 'essencial',
    serverRendered: true,
    renderedPlan: 'essencial',
    initialValue: '',
    opcoesIniciais: [{ value: '', textContent: 'Selecione uma modalidade' }, { value: 'musculacao', textContent: 'Musculação' }],
    apiMap,
    falharFetch: true, // mesmo com rede fora, não pode perder opções SSR!
  });
  await new Promise(r => setTimeout(r, 20));
  if (envA.getFetchCalls() !== 0) throw new Error('Esperava 0 chamadas fetch no carregamento inicial SSR');
  if (envA.els.modalidade.children.length !== 2) throw new Error('Perdeu opcoes SSR');
  if (envA.els['modalidade-info'].textContent.trim() !== '') throw new Error('Aviso indevido exibido na carga inicial via URL');

  // Cenário B: Troca real de plano essencial -> perfomance -> seleciona boxe -> essencial
  const envB = criarAmbiente({
    search: '?plano=essencial',
    planoValor: 'essencial',
    serverRendered: true,
    renderedPlan: 'essencial',
    initialValue: '',
    opcoesIniciais: [{ value: '', textContent: 'Selecione uma modalidade' }, { value: 'musculacao', textContent: 'Musculação' }],
    apiMap,
  });
  await new Promise(r => setTimeout(r, 20));
  if (envB.getFetchCalls() !== 0) throw new Error('Fetch redundante no cenario B');

  envB.els.plano.value = 'perfomance';
  envB.els.plano.dispatch('change');
  await new Promise(r => setTimeout(r, 20));
  if (envB.getFetchCalls() !== 1) throw new Error('Deveria chamar API ao trocar para perfomance');
  if (envB.els.modalidade.children.length !== 3) throw new Error('Deveria listar 2 modalidades + placeholder');

  // Seleciona boxe e volta para essencial -> deve desmarcar e exibir aviso!
  envB.els.modalidade.value = 'boxe';
  envB.els.plano.value = 'essencial';
  envB.els.plano.dispatch('change');
  await new Promise(r => setTimeout(r, 20));
  if (envB.getFetchCalls() !== 2) throw new Error('Deveria chamar API ao voltar para essencial');
  if (envB.els.modalidade.value !== '') throw new Error('Deveria desmarcar boxe ao trocar para essencial');
  if (!envB.els['modalidade-info'].textContent.includes('foi desmarcada')) {
    throw new Error('Deveria exibir aviso de desmarcacao na troca real de plano');
  }
  console.log('JS_AJUSTES_OK');
})();
"""
        proc = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Falha no teste JS simulado: {proc.stderr}\n{proc.stdout}")
        self.assertIn("JS_AJUSTES_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
