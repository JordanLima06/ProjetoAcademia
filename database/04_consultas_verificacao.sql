-- =====================================================
-- FightAcademy - CONSULTAS DE VERIFICACAO
-- Execute depois da instalacao para conferir o banco.
-- Todos os comandos deste arquivo sao somente leitura.
-- =====================================================

-- 1. Tabelas do schema public
SELECT schemaname, tablename
FROM pg_tables
WHERE schemaname = 'public'
ORDER BY tablename;

-- 2. Quantidade de registros por tabela
SELECT 'usuarios' AS tabela, COUNT(*) AS registros FROM public.usuarios
UNION ALL SELECT 'alunos', COUNT(*) FROM public.alunos
UNION ALL SELECT 'planos', COUNT(*) FROM public.planos
UNION ALL SELECT 'modalidades', COUNT(*) FROM public.modalidades
UNION ALL SELECT 'plano_modalidades', COUNT(*) FROM public.plano_modalidades
UNION ALL SELECT 'matriculas', COUNT(*) FROM public.matriculas
UNION ALL SELECT 'matricula_modalidades', COUNT(*) FROM public.matricula_modalidades
UNION ALL SELECT 'pagamentos', COUNT(*) FROM public.pagamentos
UNION ALL SELECT 'opcoes_pagamento_planos', COUNT(*) FROM public.opcoes_pagamento_planos
UNION ALL SELECT 'plano_beneficios', COUNT(*) FROM public.plano_beneficios
UNION ALL SELECT 'solicitacoes_aula_experimental',
               COUNT(*) FROM public.solicitacoes_aula_experimental;

-- 3. Chaves estrangeiras
SELECT
    tc.table_name AS tabela,
    kcu.column_name AS coluna,
    ccu.table_name AS tabela_referenciada,
    ccu.column_name AS coluna_referenciada,
    tc.constraint_name AS restricao
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
    ON tc.constraint_name = kcu.constraint_name
    AND tc.constraint_schema = kcu.constraint_schema
JOIN information_schema.constraint_column_usage ccu
    ON ccu.constraint_name = tc.constraint_name
    AND ccu.constraint_schema = tc.constraint_schema
WHERE tc.constraint_type = 'FOREIGN KEY'
  AND tc.table_schema = 'public'
ORDER BY tc.table_name, kcu.column_name;

-- 4. Sequencias associadas as colunas
SELECT
    seq.relname AS sequencia,
    tab.relname AS tabela,
    col.attname AS coluna
FROM pg_class seq
JOIN pg_depend dep ON dep.objid = seq.oid
JOIN pg_class tab ON tab.oid = dep.refobjid
JOIN pg_attribute col
    ON col.attrelid = tab.oid
    AND col.attnum = dep.refobjsubid
WHERE seq.relkind = 'S'
  AND tab.relnamespace = 'public'::regnamespace
ORDER BY tab.relname;

-- 5. Alunos e respectivos usuarios
SELECT a.id, u.nome
FROM alunos a
INNER JOIN usuarios u ON a.usuario_id = u.id
ORDER BY u.nome;

-- 6. Pagamentos
SELECT
    id, matricula_id, numero_parcela, valor, vencimento,
    pagamento_data, status, forma_pagamento
FROM pagamentos
ORDER BY matricula_id, numero_parcela;

-- 7. Matriculas, planos e pagamentos
SELECT
    p.id, p.matricula_id, p.numero_parcela, p.valor,
    p.vencimento, p.status, m.status AS status_matricula,
    m.tipo_cobranca, m.quantidade_parcelas, pl.slug AS plano
FROM pagamentos p
JOIN matriculas m ON m.id = p.matricula_id
JOIN planos pl ON pl.id = m.plano_id
ORDER BY p.matricula_id, p.numero_parcela;
