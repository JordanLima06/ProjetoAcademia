# Guia de Configuração e Execução — FightAcademy

Instruções para configurar variáveis de ambiente, executar o projeto localmente, configurar o deploy em produção (Vercel + Neon) e rodar a suíte de testes automatizados.

---

## 1. Pré-requisitos

* **Python 3.10+** (desenvolvido e testado em Python 3.14)
* **PostgreSQL** (local para desenvolvimento ou gerenciado, como **Neon**, em produção)
* Conta na **Brevo** com chave de API e remetente verificado *(opcional em desenvolvimento local; necessário para o envio real de e-mails de recuperação de senha)*

---

## 2. Instalação de Dependências

Crie e ative o ambiente virtual:

```bash
python -m venv .venv

# Windows (PowerShell):
.venv\Scripts\Activate.ps1

# Linux / macOS:
source .venv/bin/activate
```

Instale todas as dependências oficiais (já inclui `Flask`, `Flask-WTF`, `psycopg2-binary`, `python-dotenv` e `pytest`):

```bash
pip install -r requirements.txt
```

---

## 3. Variáveis de Ambiente

Copie o arquivo de exemplo `.env.example` para `.env`:

```bash
cp .env.example .env
```

### Variáveis para desenvolvimento local (`.env`)

| Variável | Exemplo (Local) | Descrição |
| :--- | :--- | :--- |
| `FLASK_ENV` | `development` | Define o modo de execução (`development`, `production` ou `testing`). |
| `SECRET_KEY` | `sua-chave-secreta-local` | Chave usada para assinar sessões, tokens CSRF e tokens de recuperação de senha. |
| `APP_BASE_URL` | `http://127.0.0.1:5000` | URL base canônica usada na geração de links de recuperação de senha. |
| `DATABASE_URL` | `postgresql://postgres:postgres@localhost:5432/academia` | String completa de conexão PostgreSQL (priorizada sobre os parâmetros individuais). |
| `DB_HOST` / `DB_PORT` / `DB_NAME` / `DB_USER` / `DB_PASSWORD` | `localhost` / `5432` / `academia` / `postgres` / `...` | Parâmetros individuais de conexão local (usados se `DATABASE_URL` não estiver definida). |
| `Email_Recuperacao` | `xkeysib-...` | Chave da API transacional da **Brevo** (`POST https://api.brevo.com/v3/smtp/email`). |
| `BREVO_SENDER_EMAIL` | `seu-email-verificado@gmail.com` | Endereço remetente previamente verificado na conta Brevo. |
| `BREVO_SENDER_NAME` | `FightAcademy` | Nome de exibição do remetente nos e-mails (padrão: `FightAcademy`). |

> **Observação:** Em ambiente local, caso `Email_Recuperacao` ou `BREVO_SENDER_EMAIL` não estejam configuradas, a aplicação continua funcionando normalmente e informa na rota `/recuperar-senha` que o serviço de e-mail não está configurado neste servidor, sem realizar chamadas externas.

---

## 4. Executando a Aplicação Localmente

Com o ambiente virtual ativado e o PostgreSQL em execução:

```bash
python main.py
```

Acesse no navegador: `http://127.0.0.1:5000`

---

## 5. Configuração de Produção (Vercel + Neon + Brevo)

A aplicação entra automaticamente em `ProductionConfig` quando `VERCEL=1`, `APP_ENV=production` ou `FLASK_ENV=production`.

### Variáveis obrigatórias e recomendadas na Vercel

Configure em **Project Settings → Environment Variables** (ambiente **Production**):

| Variável | Obrigatória | Valor / Exemplo | Observações |
| :--- | :---: | :--- | :--- |
| `DATABASE_URL` | Sim | `postgresql://...` (Neon) | Obrigatória em produção; fallback para `localhost` é bloqueado explicitamente. |
| `SECRET_KEY` | Sim | String aleatória forte (≥ 32 caracteres) | Obrigatória em produção; chaves curtas ou padrões de desenvolvimento impedem a inicialização. |
| `APP_BASE_URL` | Recomendada | `https://fightacademy.vercel.app` | Padrão em produção já é `https://fightacademy.vercel.app`. Deve ser obrigatoriamente `https://`. Usada para gerar links canônicos de recuperação e derivar `TRUSTED_HOSTS`. |
| `Email_Recuperacao` | Sim | `xkeysib-...` | Chave da API transacional da Brevo. |
| `BREVO_SENDER_EMAIL` | Sim | `remetente-verificado@gmail.com` | Remetente verificado na conta Brevo. |
| `BREVO_SENDER_NAME` | Opcional | `FightAcademy` | Nome exibido no remetente. |
| `TRUSTED_HOSTS` | Opcional | *(vazio por padrão)* | Só definir se houver domínios adicionais autorizados (separados por vírgula). Por padrão aceita apenas o host de `APP_BASE_URL`. |

### Notas importantes de produção
* **HTTPS e CSRF:** `SESSION_COOKIE_SECURE = True`, `PREFERRED_URL_SCHEME = "https"` e `WTF_CSRF_SSL_STRICT = True` permanecem ativos em produção. A página `/redefinir-senha/<token>` envia `Referrer-Policy: same-origin` para evitar vazamento do token para origens externas preservando a validação de `Referer` do Flask-WTF em HTTPS.
* **Rate limiting na Vercel:** A rota `POST /recuperar-senha` possui um limitador em janela deslizante em memória (`app/utils/rate_limit.py`) como proteção **best-effort por instância**. Por se tratar de ambiente serverless, recomenda-se configurar regras complementares no **Vercel Firewall (WAF)** para rate limiting distribuído globalmente.

---

## 6. Executando os Testes Automatizados

Execute toda a suíte de testes com:

```bash
pytest -v
```

Ou no Windows apontando diretamente para o ambiente virtual:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

* Os testes rodam em modo `TestingConfig`, utilizando repositórios em memória e simulação (mock) das chamadas HTTP à Brevo.
* **Nenhum e-mail real é enviado** e o banco de produção nunca é alterado durante a execução dos testes.
* Para executar apenas os testes de segurança da recuperação de senha com Brevo:

```bash
pytest tests/test_brevo_password_recovery.py -v
```
