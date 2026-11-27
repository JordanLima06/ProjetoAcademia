# Banco de dados do FightAcademy

Esta pasta contém os scripts SQL para preparar o banco PostgreSQL do FightAcademy, tanto em uma instalação local quanto no Neon.

## Requisitos

- PostgreSQL compatível com os recursos utilizados nos scripts.
- Acesso ao banco com permissão para criar tabelas, funções e triggers.
- pgAdmin (opcional, mas recomendado para executar os scripts graficamente).

## Ordem de execução

Conecte-se ao banco vazio que será usado pelo FightAcademy e execute:

1. `01_criar_tabelas.sql`
2. `02_dados_iniciais.sql`
3. `03_funcoes_triggers.sql`
4. `04_consultas_verificacao.sql` (opcional, somente leitura)

**Não execute `05_testes_manutencao.sql` como parte da instalação.** Ele contém exemplos comentados de alterações e comandos destrutivos para testes/manutenção.

Os scripts de criação e dados iniciais não foram projetados para serem executados repetidamente no mesmo banco. Se as tabelas ou os dados já existirem, a execução poderá gerar erros de objetos duplicados ou restrições únicas.

## Instalação local com pgAdmin

1. Instale o PostgreSQL e abra o pgAdmin.
2. Crie um banco, por exemplo, `academia`.
3. Clique com o botão direito no banco e abra **Query Tool**.
4. Abra e execute os arquivos na ordem indicada acima.
5. Execute `04_consultas_verificacao.sql` para conferir tabelas, relacionamentos e dados iniciais.

## Instalação no Neon

1. Crie uma conta no Neon e um projeto PostgreSQL.
2. Crie ou selecione o banco que será utilizado pela aplicação.
3. No painel do Neon, copie a connection string (string de conexão) correspondente ao banco.
4. Guarde essa string em local seguro. Ela contém credenciais privadas.
5. Conecte-se ao banco pelo pgAdmin ou por outra ferramenta PostgreSQL e execute os scripts na ordem indicada.
6. Configure a variável `DATABASE_URL` no ambiente da aplicação com a connection string do seu próprio projeto Neon.

Não coloque a connection string real em arquivos versionados, prints públicos ou no GitHub.

## Configuração da aplicação Flask

Na raiz do projeto, crie um arquivo `.env` a partir do `.env.example` (se esse arquivo estiver disponível no projeto) e configure a conexão.

Exemplo de conexão local:

```env
DATABASE_URL=postgresql://USUARIO:SENHA@localhost:5432/academia
```

Exemplo de conexão Neon:

```env
DATABASE_URL=postgresql://USUARIO:SENHA@HOST_DO_NEON/NOME_DO_BANCO?sslmode=require
```

Use os valores fornecidos pelo seu próprio banco. Não copie literalmente os valores de exemplo.

No Vercel, cadastre `DATABASE_URL` em **Project Settings > Environment Variables** e faça um novo deploy após alterar variáveis. Use a connection string do Neon, não a conexão local.

O projeto também pode exigir outras variáveis de ambiente (por exemplo, `SECRET_KEY`, configurações de e-mail e recuperação de senha). Consulte o `.env.example` e o README principal do projeto para obter a lista completa. Não compartilhe chaves secretas.

## Regras importantes

- Os scripts criam a estrutura e o catálogo inicial; não criam usuários reais nem matrículas de demonstração.
- O slug `perfomance` foi mantido exatamente como está no banco atual do projeto.
- Os pagamentos são demonstrativos. Não existe integração de gateway de pagamento nesses scripts.
- A função/trigger gera a próxima cobrança quando um pagamento muda para `pago`, desde que a matrícula esteja ativa e não seja do plano anual.
- O arquivo de testes contém comandos `UPDATE` e um `TRUNCATE ... CASCADE` comentados para evitar execução acidental.
- Faça backup antes de executar qualquer comando de manutenção em um banco com dados.

## Arquivos

| Arquivo | Finalidade |
|---|---|
| `01_criar_tabelas.sql` | Criação das 11 tabelas, chaves e restrições |
| `02_dados_iniciais.sql` | Modalidades, planos, benefícios e opções de pagamento |
| `03_funcoes_triggers.sql` | Função e trigger de geração da próxima cobrança |
| `04_consultas_verificacao.sql` | Consultas de conferência, sem alteração de dados |
| `05_testes_manutencao.sql` | Exemplos comentados de testes e manutenção |
