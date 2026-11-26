import logging
from typing import List, Optional, Tuple, Dict, Any
from datetime import date
from decimal import Decimal
from app.models.payment import Pagamento
from app.repositories.payment_repository import PaymentRepository

logger = logging.getLogger(__name__)

class PaymentService:
    """
    Camada de serviço responsável pelas regras de pagamentos demonstrativos/simulados da Fase 3.
    Regras fundamentais:
    - Zero processamento financeiro real ou integração com gateways externos.
    - Pagamentos demonstrativos são gravados individualmente por parcela com status 'pendente'.
    - NUNCA marcar pagamentos demonstrativos com status 'pago'.
    - Preservar rigorosamente as formas de pagamento permitidas pela CHECK constraint do PostgreSQL.
    """

    # Fonte única da verdade para as formas de pagamento oferecidas no sistema demonstrativo
    FORMAS_DEMONSTRATIVAS_OFERTADAS = [
        {"codigo": "pix", "nome": "PIX (Simulação Instantânea)"},
        {"codigo": "cartao_credito", "nome": "Cartão de Crédito (Simulação de Parcelas)"},
        {"codigo": "boleto", "nome": "Boleto Bancário (Simulação)"}
    ]
    CODIGOS_FORMAS_OFERTADAS = tuple(f["codigo"] for f in FORMAS_DEMONSTRATIVAS_OFERTADAS)

    @classmethod
    def listar_formas_demonstrativas(cls) -> List[Dict[str, str]]:
        """Retorna a lista oficial de formas de pagamento oferecidas no sistema demonstrativo."""
        return list(cls.FORMAS_DEMONSTRATIVAS_OFERTADAS)

    @classmethod
    def validar_forma_demonstrativa(cls, forma_pagamento: str) -> bool:
        """Verifica se a forma de pagamento é uma das formas oferecidas na tela demonstrativa."""
        return forma_pagamento in cls.CODIGOS_FORMAS_OFERTADAS

    @classmethod
    def validar_compatibilidade_opcao_forma(cls, opcao: Any, forma_pagamento: str) -> Tuple[bool, str]:
        """
        Valida a compatibilidade entre a condição comercial e a forma de pagamento selecionada:
        - A forma de pagamento deve ser uma das formas demonstrativas oferecidas.
        - Para opções parceladas (quantidade_parcelas > 1), exige Cartão de Crédito.
        """
        if not cls.validar_forma_demonstrativa(forma_pagamento):
            return (
                False,
                f"Forma de pagamento '{forma_pagamento}' não permitida para contratação demonstrativa. "
                f"Opções disponíveis: {', '.join(cls.CODIGOS_FORMAS_OFERTADAS)}"
            )

        qtd_parcelas = getattr(opcao, "quantidade_parcelas", None) or 1
        if qtd_parcelas > 1 and forma_pagamento != "cartao_credito":
            return (
                False,
                "Para opções de pagamento parceladas, a forma de pagamento deve ser Cartão de Crédito."
            )

        return True, ""

    @classmethod
    def validar_forma_pagamento(cls, forma_pagamento: str) -> bool:
        """Verifica se a forma de pagamento é válida segundo as constraints do PostgreSQL."""
        return forma_pagamento in Pagamento.FORMAS_PAGAMENTO_PERMITIDAS

    @classmethod
    def gerar_parcelas_demonstrativas(
        cls,
        matricula_id: int,
        valor_total: Decimal,
        quantidade_parcelas: int,
        forma_pagamento: str,
        data_base_vencimento: Optional[date] = None,
        valor_cobranca: Optional[Decimal] = None
    ) -> List[Pagamento]:
        """
        Gera as parcelas demonstrativas individuais com status 'pendente' e pagamento_data=None.
        Garante a soma exata de R$ 1.399,90 no plano Anual (11x R$ 116,66 e 12ª de R$ 116,64).
        """
        if not cls.validar_forma_pagamento(forma_pagamento):
            raise ValueError(
                f"Forma de pagamento '{forma_pagamento}' não permitida. "
                f"Valores válidos: {Pagamento.FORMAS_PAGAMENTO_PERMITIDAS}"
            )

        return Pagamento.gerar_parcelas(
            matricula_id=matricula_id,
            valor_total=valor_total,
            quantidade_parcelas=quantidade_parcelas,
            forma_pagamento=forma_pagamento,
            data_base_vencimento=data_base_vencimento,
            valor_cobranca=valor_cobranca
        )

    @classmethod
    def salvar_parcelas_transacional(cls, cursor, parcelas: List[Pagamento]) -> List[Pagamento]:
        """Persiste em lote as parcelas de pagamento dentro do mesmo cursor da transação atômica."""
        return PaymentRepository.create_many_transactional(cursor, parcelas)

    @classmethod
    def cancelar_parcelas_pendentes_transacional(
        cls,
        cursor,
        matricula_id: int,
        data_referencia: Optional[date] = None
    ) -> int:
        """
        Processa parcelas pendentes da matrícula no cancelamento dentro do cursor transacional:
        - vencimento >= hoje_brasilia() -> 'cancelado'
        - vencimento < hoje_brasilia() -> 'atrasado'
        Demais status (atrasado, pago, cancelado, estornado) são preservados.
        """
        return PaymentRepository.cancel_pending_by_matricula_id(
            cursor,
            matricula_id,
            data_referencia=data_referencia
        )

    @classmethod
    def listar_pagamentos_por_matricula(cls, matricula_id: int) -> List[Pagamento]:
        """Retorna o histórico de parcelas de pagamentos vinculadas a uma matrícula."""
        return PaymentRepository.list_by_matricula_id(matricula_id)

    @classmethod
    def obter_pagamento_por_id(cls, pagamento_id: int) -> Optional[Pagamento]:
        """Recupera um registro de pagamento por seu identificador numérico."""
        return PaymentRepository.find_by_id(pagamento_id)
