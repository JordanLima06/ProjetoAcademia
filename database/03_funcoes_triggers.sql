-- =====================================================
-- FightAcademy - FUNCAO E TRIGGER DE PROXIMA COBRANCA
-- Execute depois de 01_criar_tabelas.sql.
-- =====================================================

CREATE OR REPLACE FUNCTION gerar_proxima_cobranca_mensal()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_status_matricula VARCHAR(20);
    v_tipo_cobranca VARCHAR(15);
    v_valor NUMERIC(10,2);
    v_slug_plano VARCHAR(50);
BEGIN
    SELECT
        m.status,
        m.tipo_cobranca,
        m.valor_cobranca,
        p.slug
    INTO
        v_status_matricula,
        v_tipo_cobranca,
        v_valor,
        v_slug_plano
    FROM matriculas m
    JOIN planos p ON p.id = m.plano_id
    WHERE m.id = NEW.matricula_id;

    -- Somente matriculas ativas
    IF v_status_matricula <> 'ativa' THEN
        RETURN NEW;
    END IF;

    -- Somente planos mensais recorrentes; o plano anual e excluido
    IF v_tipo_cobranca <> 'mensal'
       OR v_slug_plano = 'anual' THEN
        RETURN NEW;
    END IF;

    INSERT INTO pagamentos (
        matricula_id, numero_parcela, valor, vencimento, status
    )
    VALUES (
        NEW.matricula_id,
        NEW.numero_parcela + 1,
        v_valor,
        (NEW.vencimento + INTERVAL '1 month')::date,
        'pendente'
    )
    ON CONFLICT (matricula_id, numero_parcela)
    DO NOTHING;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_gerar_proxima_cobranca
AFTER UPDATE OF status ON pagamentos
FOR EACH ROW
WHEN (
    OLD.status IS DISTINCT FROM NEW.status
    AND NEW.status = 'pago'
)
EXECUTE FUNCTION gerar_proxima_cobranca_mensal();
