from datetime import date, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

TIMEZONE_BRASILIA_NAME = "America/Sao_Paulo"
_BRASILIA_FIXED_OFFSET = timezone(timedelta(hours=-3), name=TIMEZONE_BRASILIA_NAME)


def get_brasilia_timezone() -> tzinfo:
    """
    Retorna o fuso horário oficial de Brasília (America/Sao_Paulo).
    Utiliza a base IANA via zoneinfo quando disponível (Linux/Vercel) e aplica
    fallback seguro UTC-03:00 quando o sistema não possui o pacote tzdata (Windows).
    """
    try:
        return ZoneInfo(TIMEZONE_BRASILIA_NAME)
    except (ZoneInfoNotFoundError, ModuleNotFoundError):
        return _BRASILIA_FIXED_OFFSET


def agora_brasilia() -> datetime:
    """Retorna o datetime atual com timezone America/Sao_Paulo a partir do relógio UTC."""
    return datetime.now(timezone.utc).astimezone(get_brasilia_timezone())


def agora_brasilia_naive() -> datetime:
    """
    Retorna o datetime local de Brasília sem tzinfo (naive),
    compatível com colunas TIMESTAMP WITHOUT TIME ZONE do PostgreSQL.
    """
    return agora_brasilia().replace(tzinfo=None)


def hoje_brasilia() -> date:
    """
    Retorna a data civil atual no horário de Brasília (America/Sao_Paulo),
    compatível com colunas DATE do PostgreSQL.
    """
    return agora_brasilia().date()


def converter_para_data_brasilia(momento: datetime) -> date:
    """
    Converte um datetime (preferencialmente aware/UTC) para a data civil local de Brasília.
    Se receber um datetime naive, assume UTC antes de converter para America/Sao_Paulo.
    """
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(get_brasilia_timezone()).date()
