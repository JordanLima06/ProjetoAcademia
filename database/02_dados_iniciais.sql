-- =====================================================
-- FightAcademy - DADOS INICIAIS
-- Execute depois de 01_criar_tabelas.sql.
-- Este script cadastra o catalogo de planos e modalidades.
-- =====================================================

BEGIN;

-- 1. MODALIDADES
INSERT INTO modalidades (slug, nome, descricao)
VALUES
('musculacao', 'Musculação', 'Treinamento de força e desenvolvimento muscular.'),
('boxe', 'Boxe', 'Treinamento de luta, agilidade e resistência física.'),
('jiu-jitsu', 'Jiu-Jitsu', 'Arte marcial com foco em técnica e estratégia.'),
('funcional', 'Funcional', 'Treinamento de força, equilíbrio e condicionamento.'),
('crossfit', 'CrossFit', 'Treinamento de diferentes capacidades físicas.');

-- 2. PLANOS
INSERT INTO planos (slug, nome, descricao, valor, duracao_dias)
VALUES
('essencial', 'Essencial', 'Plano de acesso à musculação.', 79.90, 30),
('perfomance', 'Perfomance', 'Musculação, lutas e treinamento funcional.', 109.90, 30),
('premium', 'Premium', 'Plano completo com acesso a todas as modalidades.', 139.90, 30),
('anual', 'Anual', 'Plano anual com acesso às modalidades disponíveis.', 1399.90, 365);

-- 3. PLANO_MODALIDADES
WITH relacoes (plano_slug, modalidade_slug) AS (
    VALUES
    ('essencial', 'musculacao'),
    ('perfomance', 'musculacao'),
    ('perfomance', 'boxe'),
    ('perfomance', 'jiu-jitsu'),
    ('perfomance', 'funcional'),
    ('premium', 'musculacao'),
    ('premium', 'boxe'),
    ('premium', 'jiu-jitsu'),
    ('premium', 'funcional'),
    ('premium', 'crossfit'),
    ('anual', 'musculacao'),
    ('anual', 'boxe'),
    ('anual', 'jiu-jitsu'),
    ('anual', 'funcional'),
    ('anual', 'crossfit')
)
INSERT INTO plano_modalidades (plano_id, modalidade_id)
SELECT p.id, m.id
FROM relacoes r
JOIN planos p ON p.slug = r.plano_slug
JOIN modalidades m ON m.slug = r.modalidade_slug;

-- 4. BENEFICIOS DOS PLANOS
WITH beneficios (plano_slug, descricao, ordem) AS (
    VALUES
    ('essencial', 'Acesso à musculação', 1),
    ('essencial', 'Treino personalizado', 2),
    ('essencial', 'Avaliação física', 3),
    ('essencial', 'Área de cardio', 4),
    ('perfomance', 'Todos os benefícios do Essencial', 1),
    ('perfomance', 'Aulas de boxe', 2),
    ('perfomance', 'Aulas de jiu-jitsu', 3),
    ('perfomance', 'Aulas de treinamento funcional', 4),
    ('premium', 'Todos os benefícios do Performance', 1),
    ('premium', 'Acompanhamento da evolução', 2),
    ('premium', 'Acesso a todas as modalidades', 3),
    ('anual', 'Todos os benefícios do Premium', 1),
    ('anual', 'Acompanhamento da evolução', 2),
    ('anual', 'Acesso a todas as modalidades', 3)
)
INSERT INTO plano_beneficios (plano_id, descricao, ordem)
SELECT p.id, b.descricao, b.ordem
FROM beneficios b
JOIN planos p ON p.slug = b.plano_slug;

-- 5. OPCOES DE PAGAMENTO

-- Planos mensais
INSERT INTO opcoes_pagamento_planos (
    plano_id, codigo, nome, tipo_cobranca, valor_cobranca,
    valor_total_contratado, quantidade_parcelas, periodicidade
)
SELECT id, slug || '_mensal', 'Pagamento mensal', 'mensal',
       valor, NULL, NULL, 'mensal'
FROM planos
WHERE slug IN ('essencial', 'perfomance', 'premium');

-- Anual a vista
INSERT INTO opcoes_pagamento_planos (
    plano_id, codigo, nome, tipo_cobranca, valor_cobranca,
    valor_total_contratado, quantidade_parcelas, periodicidade
)
SELECT id, 'anual_avista', 'Pagamento à vista', 'unico',
       1399.90, 1399.90, 1, 'unica'
FROM planos
WHERE slug = 'anual';

-- Anual em 12 parcelas sem juros
INSERT INTO opcoes_pagamento_planos (
    plano_id, codigo, nome, tipo_cobranca, valor_cobranca,
    valor_total_contratado, quantidade_parcelas, periodicidade
)
SELECT id, 'anual_12x', '12 parcelas mensais sem juros', 'mensal',
       116.66, 1399.90, 12, 'mensal'
FROM planos
WHERE slug = 'anual';

COMMIT;
