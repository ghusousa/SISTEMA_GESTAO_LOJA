"""Vale-troca: código que não se adivinha e consulta que não se varre.

O código antigo era sequencial (`V000001`, `V000002`…): quem visse um papel sabia o
vizinho, e a rota de consulta listava o crédito da loja para qualquer login. O novo
são 16 caracteres sorteados de um alfabeto de 32 (80 bits), em grupos de quatro para
ditar por telefone sem errar — sem `I`, `L`, `O` nem `U`, que são os que se confundem
com 1, 1, 0 e V na leitura em voz alta.

O legado continua válido (papel entregue não se invalida), então a segunda tranca é o
teto de tentativas: falhas recentes por usuário e por origem, em tabela própria
(`voucher_lookup_attempts`), porque contagem em memória zera a cada reinício e não
enxerga a outra instância. O código digitado nunca é gravado nem vai a log.
"""

import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import SessionLocal
from app.core.exceptions import AppError, MuitasTentativas
from app.modules.vendas.models import Voucher, VoucherLookupAttempt


class ValeVencido(AppError):
    code = "VALE_VENCIDO"
    http_status = status.HTTP_409_CONFLICT
    message = "Este vale está vencido."


class ValeCancelado(AppError):
    code = "VALE_CANCELADO"
    http_status = status.HTTP_409_CONFLICT
    message = "Este vale foi cancelado com a devolução que o gerou."


class ValeSemSaldo(AppError):
    code = "VALE_SEM_SALDO"
    http_status = status.HTTP_409_CONFLICT
    message = "Este vale não cobre esse valor ou já foi usado."


#: Crockford sem as letras que se confundem: 32 símbolos, 5 bits cada.
ALFABETO = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
TAMANHO = 16  #: 16 × 5 = 80 bits

JANELA = timedelta(minutes=15)
MAX_FALHAS_USUARIO = 10
MAX_FALHAS_IP = 20
#: Espaço da trava consultiva desta contagem (o login usa 24; aqui é outra fila).
_ESPACO_TRAVA = 1412


def gerar_codigo_de_vale() -> str:
    """`XXXX-XXXX-XXXX-XXXX`, sorteado com `secrets` — nunca sequencial, nunca `random`."""
    cru = "".join(secrets.choice(ALFABETO) for _ in range(TAMANHO))
    return "-".join(cru[i : i + 4] for i in range(0, TAMANHO, 4))


def normalizar_codigo(codigo: str) -> str:
    """O que a pessoa digitou → o que está gravado.

    Minúscula, espaço e hífen esquecido são o mesmo papel; o legado (`V000001`) passa
    como está, só em maiúsculas.
    """
    compacto = "".join(c for c in codigo.strip().upper() if c not in "- \t")
    if len(compacto) == TAMANHO and all(c in ALFABETO for c in compacto):
        return "-".join(compacto[i : i + 4] for i in range(0, TAMANHO, 4))
    return compacto


def estado_do_vale(vale: Voucher, agora: datetime | None = None) -> str:
    """`DISPONIVEL`, `ESGOTADO`, `VENCIDO` ou `CANCELADO` — estado visível, calculado, nunca coluna
    que alguém esquece de atualizar. Esgotado ganha de vencido: não sobrou nada para
    vencer."""
    agora = agora or datetime.now(UTC)
    if vale.cancelled_at is not None:
        return "CANCELADO"
    if vale.value - vale.used_value <= Decimal("0.00"):
        return "ESGOTADO"
    if vale.expires_at is not None and vale.expires_at <= agora:
        return "VENCIDO"
    return "DISPONIVEL"


async def _segundos_de_bloqueio(session: AsyncSession, user_id: int, ip: str | None) -> int:
    agora = datetime.now(UTC)
    inicio = agora - JANELA

    async def falhas(coluna, valor, teto: int) -> int:
        if valor is None:
            return 0
        linhas = (
            (
                await session.execute(
                    select(VoucherLookupAttempt.created_at)
                    .where(
                        coluna == valor,
                        VoucherLookupAttempt.sucesso.is_(False),
                        VoucherLookupAttempt.created_at >= inicio,
                    )
                    .order_by(VoucherLookupAttempt.created_at)
                )
            )
            .scalars()
            .all()
        )
        if len(linhas) < teto:
            return 0
        libera_em = linhas[len(linhas) - teto] + JANELA
        return max(0, int((libera_em - agora).total_seconds()) + 1)

    return max(
        await falhas(VoucherLookupAttempt.user_id, user_id, MAX_FALHAS_USUARIO),
        await falhas(VoucherLookupAttempt.ip, ip, MAX_FALHAS_IP),
    )


async def conferir_tentativas(session: AsyncSession, user_id: int, ip: str | None) -> None:
    """Fila por origem e por usuário, depois a contagem — como no login (ADR-24).

    Sem a fila, uma rajada simultânea passava inteira pela contagem antes de a
    primeira falha ser gravada. A ordem das travas é sempre origem → usuário, para
    duas requisições nunca se esperarem em cruz.
    """
    for chave in (f"ip:{ip}" if ip else None, f"usuario:{user_id}"):
        if chave is not None:
            await session.execute(
                text("SELECT pg_advisory_xact_lock(:espaco, hashtext(:chave))"),
                {"espaco": _ESPACO_TRAVA, "chave": chave},
            )
    bloqueio = await _segundos_de_bloqueio(session, user_id, ip)
    if bloqueio > 0:
        raise MuitasTentativas(bloqueio)


async def registrar_tentativa(user_id: int, ip: str | None, sucesso: bool) -> None:
    """Grava a tentativa em transação PRÓPRIA.

    A consulta que falha termina em erro, e a venda que tropeça no vale faz rollback
    da venda inteira: se a tentativa morasse naquela transação, ela sumiria junto —
    e o teto nunca seria alcançado justamente por quem mais erra.
    """
    async with SessionLocal() as outra:
        outra.add(VoucherLookupAttempt(user_id=user_id, ip=ip, sucesso=sucesso))
        await outra.commit()
