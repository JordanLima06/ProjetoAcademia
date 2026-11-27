# Arquitetura do FightAcademy

Este documento descreve a arquitetura modular em camadas, os componentes principais e os mecanismos de segurança adotados pelo **FightAcademy**.

---

## 1. Visão Geral

A aplicação utiliza **Flask 3** com o padrão **Application Factory** (`create_app()` em `app/__init__.py`) e separação explícita de responsabilidades entre camadas:

```text
[ Cliente / Browser ]
        │
        ▼
[ App Factory & Middlewares (app/__init__.py) ]
  • ProxyFix (Vercel / HTTPS)
  • CSRFProtect global (Flask-WTF + WTF_CSRF_SSL_STRICT)
  • TRUSTED_HOSTS (produção)
  • Cabeçalhos anti-cache e Referrer-Policy
        │
        ▼
[ Routes / Blueprints (app/routes/) ]
        │
        ▼
[ Services / Regras de Negócio (app/services/) ]
   ├──▶ [ Utils (app/utils/) ]
   ├──▶ [ Models (app/models/) ]
   ├──▶ [ Integrações Externas (Brevo API v3) ]
   └──▶ [ Repositories / SQL (app/repositories/) ]
              │
              ▼
       [ PostgreSQL (app/db.py) ]
```

---

## 2. Responsabilidades por Camada

### `app/__init__.py` (Application Factory e Segurança Global)
* **Responsabilidade**: Inicialização da aplicação Flask, seleção de configuração por ambiente (`DevelopmentConfig`, `ProductionConfig`, `TestingConfig`), registro de blueprints, ciclo de vida do banco e proteções transversais.
* **Mecanismos globais**:
  * **Proteção CSRF global (`Flask-WTF`)**: ativa em todas as rotas `POST`, mantendo `WTF_CSRF_SSL_STRICT = True` em produção (HTTPS) e handler amigável (`handle_csrf_error`, HTTP `400`) que mascara tokens em `/redefinir-senha/<token>` para `/redefinir-senha/[REDACTED]` nos logs.
  * **Proxy reverso e hosts confiáveis**: aplica `ProxyFix` em produção (`VERCEL=1`, `APP_ENV=production` ou `FLASK_ENV=production`), força `PREFERRED_URL_SCHEME = "https"` e deriva `TRUSTED_HOSTS` a partir da URL canônica `APP_BASE_URL`.
  * **Cabeçalhos de segurança e cache**: desativa cache (`Cache-Control: no-cache, no-store, must-revalidate, private`, `Pragma: no-cache`, `Expires: 0`) em páginas autenticadas, formulários com CSRF e respostas de erro `400`; aplica `Referrer-Policy: same-origin` em `/redefinir-senha/<token>` para impedir vazamento de tokens a origens externas sem quebrar a validação de `Referer` em HTTPS.

### `app/routes/` (Blueprints HTTP)
* **Responsabilidade**: Receber requisições HTTP, validar parâmetros de entrada básicos, aplicar decoradores de autenticação/autorização, delegar regras de negócio aos serviços e renderizar templates ou redirecionar.
* **Componentes**:
  * `main.py`: Rotas institucionais e catálogo (`/`, `/planos`, `/modalidades`, `/modalidades/<slug>`, `/sobre`, `/design`, `/aula-experimental`) e endpoint JSON `GET /api/planos/<plano_slug>/modalidades` para carregamento dinâmico das modalidades vinculadas a cada plano.
  * `auth.py`: Autenticação e contas (`/login`, `/cadastro`, `POST /logout`, `POST /recuperar-senha`, `/redefinir-senha/<token>`), incluindo validação de modalidades compatíveis com o plano no cadastro, proteção anti-enumeração na recuperação de senha, construção de links via `APP_BASE_URL` e rate limiting best-effort em `POST /recuperar-senha`.
  * `enrollment.py`: Fluxo de contratação e gestão de matrícula (`/contratar/<plano_slug>`, `/minha-matricula`, `POST /minha-matricula/cancelar`).
  * `student.py`: Área restrita do aluno sob prefixo `/aluno` (`/aluno/painel`, `/aluno/perfil`, `/aluno/alterar-senha`).
* **Regra**: As rotas **não** devem conter consultas SQL nem duplicar regras de negócio dos serviços.

### `app/services/` (Regras de Negócio e Integrações)
* **Responsabilidade**: Orquestrar validações, transações de negócio, cálculos financeiros/datas e integrações externas.
* **Componentes**:
  * `auth_service.py`: Cadastro de alunos, hashing seguro de senhas (`werkzeug.security`), autenticação, revogação de sessões via fingerprint HMAC-SHA256 e geração/validação de tokens temporários assinados (`URLSafeTimedSerializer`, validade de 30 minutos e uso único) para redefinição de senha.
  * `academy_service.py`: Consulta de planos, modalidades ativas por plano (`plano_modalidades`) e validação de compatibilidade entre plano e modalidades.
  * `enrollment_service.py`: Regras de contratação de planos, vigência de matrículas (`data_fim` nula em planos recorrentes mensais e vigência fechada em plano anual) e cancelamento preservando histórico financeiro.
  * `payment_service.py`: Criação e atualização de cobranças (`pendente`, `atrasado`, `pago`, `cancelado`, `estornado`) utilizando o fuso oficial `America/Sao_Paulo`, sem baixa automática para `pago`.
  * `student_service.py`: Dados do painel do aluno, resumo financeiro (vencidas, próxima cobrança, valor em aberto e situação financeira), atualização de perfil e alteração de senha.
  * `trial_service.py`: Regras de agendamento de aula experimental.
  * `email_service.py`: Envio real de e-mails transacionais de recuperação de senha via API oficial da **Brevo v3** (`POST https://api.brevo.com/v3/smtp/email`) usando apenas biblioteca padrão (`urllib.request`), com validação estrita de e-mail, classificação segura de erros HTTP (`400`, `401`, `402`, `403`, `429`, `5xx`), leitura de corpo de erro limitada a `4096` bytes e logs livres de segredos.
* **Regra**: Não executa SQL diretamente; toda persistência ocorre via `app/repositories/`.

### `app/repositories/` (Acesso a Dados / SQL)
* **Responsabilidade**: Isolamento total das consultas SQL parametrizadas em PostgreSQL e suporte a repositórios em memória quando em modo `TestingConfig`.
* **Componentes**:
  * `user_repository.py`: Operações nas tabelas `usuarios` e `alunos` (incluindo criação transacional e atualização de senha/perfil).
  * `plan_repository.py`: Consultas à tabela `planos`.
  * `modality_repository.py`: Consultas às tabelas `modalidades` e `plano_modalidades`.
  * `enrollment_repository.py`: Persistência e consultas de `matriculas`.
  * `payment_repository.py`: Persistência, histórico e atualização de status em `pagamentos`.
  * `trial_repository.py`: Registro de solicitações de aula experimental.
* **Regra**: Toda instrução SQL (`SELECT`, `INSERT`, `UPDATE`, `DELETE`) reside exclusivamente nesta camada e deve usar consultas parametrizadas.

### `app/models/` (Entidades de Domínio)
* **Responsabilidade**: Representação estruturada das entidades da aplicação.
* **Componentes**:
  * `user.py`: `User` e `Aluno`.
  * `academy.py`: `Plano` e `Modalidade`.
  * `enrollment.py`: `Matricula`.
  * `payment.py`: `Pagamento`.
  * `trial_class.py`: `AulaExperimental`.

### `app/utils/` (Utilitários Transversais)
* `auth_decorators.py`: Decoradores `login_required` e `role_required`, que validam sessão ativa, usuário ativo e `auth_fingerprint` (revogando imediatamente sessões antigas após alteração ou redefinição de senha).
* `datetime_utils.py`: Referência temporal oficial de Brasília (`America/Sao_Paulo`, função `hoje_brasilia()`), garantindo consistência de vencimentos e datas em servidores UTC (como a Vercel).
* `rate_limit.py`: Limitador de taxa em janela deslizante em memória (`InMemorySlidingWindowLimiter`, thread-safe, apenas stdlib) aplicado em `POST /recuperar-senha`. Em ambiente serverless (Vercel), atua em regime **best-effort por instância** (não distribuído).

### `app/db.py` e `app/config.py`
* `app/db.py`: Conexão com PostgreSQL (`DATABASE_URL` / `POSTGRES_URL` ou parâmetros locais), gerenciamento de cursores e encerramento automático via `teardown_appcontext`.
* `app/config.py`: Configurações por ambiente (`DevelopmentConfig`, `ProductionConfig`, `TestingConfig`), validação obrigatória de `SECRET_KEY` (mínimo 32 caracteres, proibindo chaves padrão de desenvolvimento) e `DATABASE_URL` em produção, normalização de `APP_BASE_URL` (exigindo HTTPS em produção) e derivação de `TRUSTED_HOSTS`.

### `app/templates/` e `app/static/`
* **Templates (`Jinja2` + `Bootstrap 5`)**:
  * Layout base e parciais: `index.html`, `_partials/navbar.html`, `_partials/footer.html`, `_partials/btn_voltar.html`.
  * Páginas públicas e acesso: `home.html`, `planos.html`, `modalidades.html`, `detalhes.html`, `sobre.html`, `aula_experimental.html`, `login.html`, `cadastro.html`, `redefinir_senha.html`.
  * Área do aluno e matrículas: `aluno/painel.html`, `aluno/perfil.html`, `contratar.html`, `minha_matricula.html`.
* **Static**: Folhas de estilo seguindo o Design System oficial (`static/css/`), scripts de interação e acessibilidade (`static/js/`, incluindo `cadastro.js`, `login.js`, `redefinir_senha.js`, `password_toggle.js`, `aula-experimental.js`, `voltar.js`) e imagens (`static/assets/`).

---

## 3. Testes Automatizados (`tests/`)

A suíte automatizada em `tests/` (executada via `pytest` em modo `TestingConfig`) cobre autenticação, gestão de senhas, integração e hardening da recuperação via Brevo, CSRF e segurança de sessões, catálogo, modalidades dinâmicas por plano, contratação/cancelamento de matrículas, regras financeiras, painel do aluno e aula experimental, utilizando repositórios em memória e mocks HTTP (sem envio real de e-mails).
