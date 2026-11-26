from typing import List, Optional, Tuple
from app.models.academy import Plano, Modalidade, OpcaoPagamento
from app.repositories.plan_repository import PlanRepository
from app.repositories.modality_repository import ModalityRepository

class AcademyService:
    """Regras de negócio para consulta e organização de planos e modalidades."""

    @classmethod
    def list_plans(cls, only_active: bool = True) -> List[Plano]:
        """Retorna todos os planos ativos."""
        return PlanRepository.get_all(only_active=only_active)

    @classmethod
    def get_plan(cls, slug: str) -> Optional[Plano]:
        """Busca um plano pelo slug textual."""
        return PlanRepository.get_by_slug(slug)

    @classmethod
    def get_plan_by_id(cls, plan_id: int) -> Optional[Plano]:
        """Busca um plano pelo identificador numérico."""
        return PlanRepository.get_by_id(plan_id)

    @classmethod
    def list_modalities(cls, only_active: bool = True) -> List[Modalidade]:
        """Retorna todas as modalidades ativas."""
        return ModalityRepository.get_all(only_active=only_active)

    @classmethod
    def get_modality(cls, slug: str) -> Optional[Modalidade]:
        """Busca uma modalidade pelo slug único."""
        return ModalityRepository.get_by_slug(slug)

    @classmethod
    def get_modality_by_id(cls, modality_id: int) -> Optional[Modalidade]:
        """Busca uma modalidade por seu ID."""
        return ModalityRepository.get_by_id(modality_id)

    @classmethod
    def list_modalities_by_plan(cls, plan_id: int, only_active: bool = True) -> List[Modalidade]:
        """Retorna as modalidades associadas a um plano específico."""
        return ModalityRepository.get_by_plan_id(plan_id, only_active=only_active)

    @classmethod
    def list_active_modalities_by_plan_slug(cls, plano_slug: str) -> Tuple[Optional[Plano], List[Modalidade]]:
        """
        Busca um plano ativo pelo slug e retorna suas modalidades ativas vinculadas
        na tabela relacional plano_modalidades.
        """
        slug_limpo = (plano_slug or "").strip()
        if not slug_limpo:
            return None, []

        plano = cls.get_plan(slug_limpo)
        if not plano or not plano.ativo:
            return None, []

        modalidades = cls.list_modalities_by_plan(plano.id, only_active=True)
        return plano, modalidades

    @classmethod
    def validate_modalities_for_plan(
        cls,
        plano_slug: str,
        modality_slugs: List[str]
    ) -> Tuple[bool, str, List[Modalidade]]:
        """
        Valida no backend se todas as modalidades enviadas estão ativas e
        efetivamente vinculadas ao plano selecionado (tabela plano_modalidades).
        Retorna: (valido, mensagem_erro, modalidades_disponiveis_do_plano)
        """
        plano, modalidades_permitidas = cls.list_active_modalities_by_plan_slug(plano_slug)
        if not plano:
            return False, "Plano selecionado não encontrado ou indisponível.", []

        raw_enviados = list(modality_slugs or [])
        slugs_enviados = [s.strip() for s in raw_enviados if isinstance(s, str) and s.strip()]
        slugs_permitidos = {m.slug for m in modalidades_permitidas}

        if not modalidades_permitidas:
            if slugs_enviados:
                return (
                    False,
                    f"O plano {plano.nome} não possui modalidades disponíveis para seleção.",
                    [],
                )
            return True, "", []

        if not slugs_enviados or len(slugs_enviados) != len(raw_enviados):
            return (
                False,
                f"Selecione uma modalidade válida disponível para o plano {plano.nome}.",
                modalidades_permitidas,
            )

        for mod_slug in slugs_enviados:
            if mod_slug not in slugs_permitidos:
                return (
                    False,
                    f"A modalidade selecionada não está disponível para o plano {plano.nome}. "
                    "Escolha uma modalidade incluída no plano.",
                    modalidades_permitidas,
                )

        return True, "", modalidades_permitidas

    @classmethod
    def get_payment_options(cls, plan_id: int) -> List[OpcaoPagamento]:
        """Retorna as opções de pagamento cadastradas para um plano."""
        plano = cls.get_plan_by_id(plan_id)
        if plano and plano.opcoes_pagamento:
            return plano.opcoes_pagamento
        return []

    @classmethod
    def get_payment_option_by_id(cls, option_id: int) -> Optional[OpcaoPagamento]:
        """Busca uma opção de pagamento por seu ID."""
        return PlanRepository.get_payment_option_by_id(option_id)
