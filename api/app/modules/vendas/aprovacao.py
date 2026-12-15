"""Aprovação de gerente/dono dentro da venda: desconto e fiado acima da régua.

A vendedora não troca de login nem perde o carrinho: quem aprova digita o próprio
e-mail e senha na mesma venda, com motivo obrigatório, e o SERVIDOR decide. A senha
paga a mesma proteção do login (ADR-24) — mesma tabela de tentativas, mesma janela,
mesmos tetos e a mesma fila por e-mail —, senão esta rota viraria o caminho barato
para adivinhar a senha do gerente, com a loja logada do lado de dentro.

A falha é gravada em transação própria: a venda recusada faz rollback, e a tentativa
não pode sumir junto.
"""

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import SessionLocal
from app.core.exceptions import AppError, CredenciaisInvalidas, MuitasTentativas
from app.modules.auth.models import LoginAttempt
from app.modules.configuracao.models import StoreConfig
from app.modules.usuarios.models import Papel, User

#: Os mesmos números do login (`auth/repository.py`, ADR-24). Repetidos aqui porque um
#: módulo não importa o repository de outro; se um mudar, o outro muda junto.
JANELA = timedelta(minutes=15)
MAX_FALHAS_EMAIL = 10
MAX_FALHAS_IP = 30
_ESPACO_TRAVA_LOGIN = 24


class AprovacaoNecessaria(AppError):
    """A venda passa da régua de quem está vendendo. Código próprio para a tela abrir
    a aprovação sem adivinhar pela frase; o `detail` diz o porquê (`motivos`) e, no
    desconto, qual é o teto — nunca número do crediário da cliente."""

    code = "APROVACAO_NECESSARIA"
    http_status = status.HTTP_403_FORBIDDEN
    message = "Esta venda precisa da aprovação de um gerente ou do dono, com motivo."


class AprovacaoInvalida(AppError):
    """A aprovação veio, mas não serve: senha errada, cargo sem poder de aprovar ou
    teto do aprovador menor que o desconto. 422, nunca 401 — 401 derrubaria a sessão
    de quem está vendendo, que não errou a própria senha."""

    code = "APROVACAO_INVALIDA"
    http_status = status.HTTP_422_UNPROCESSABLE_CONTENT
    message = "A aprovação não confere."


def teto_de_desconto(config: StoreConfig, papel: str) -> Decimal | None:
    """% do subtotal que o cargo fecha sozinho. `None` = dono, sem teto operacional."""
    return {
        Papel.VENDEDOR.value: config.desconto_teto_vendedora,
        Papel.SUPERVISORA.value: config.desconto_teto_supervisora,
        Papel.GERENTE.value: config.desconto_teto_gerente,
        Papel.ADMIN.value: None,
    }.get(str(papel), config.desconto_teto_vendedora)


def passa_do_teto(desconto: Decimal, subtotal: Decimal, teto: Decimal | None) -> bool:
    """Comparação exata, sem dividir: arredondar o percentual antes deixaria 5,004%
    passar por 5,00% num teto de 5."""
    if teto is None or desconto <= 0:
        return False
    return desconto * 100 > teto * subtotal


def percentual_do_desconto(desconto: Decimal, subtotal: Decimal) -> Decimal:
    if subtotal <= 0:
        return Decimal("0.00")
    return (desconto / subtotal * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


async def _segundos_de_bloqueio(session: AsyncSession, email: str, ip: str | None) -> int:
    agora = datetime.now(UTC)
    inicio = agora - JANELA

    async def falhas(coluna, valor, teto: int) -> int:
        if valor is None:
            return 0
        linhas = (
            (
                await session.execute(
                    select(LoginAttempt.created_at)
                    .where(
                        coluna == valor,
                        LoginAttempt.sucesso.is_(False),
                        LoginAttempt.created_at >= inicio,
                    )
                    .order_by(LoginAttempt.created_at)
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
        await falhas(LoginAttempt.email, email, MAX_FALHAS_EMAIL),
        await falhas(LoginAttempt.ip, ip, MAX_FALHAS_IP),
    )


async def _registrar_tentativa(email: str, ip: str | None, sucesso: bool) -> None:
    async with SessionLocal() as outra:
        outra.add(LoginAttempt(email=email, ip=ip, sucesso=sucesso))
        await outra.commit()


async def verificar_aprovacao(
    session: AsyncSession,
    aprovacao,
    *,
    config: StoreConfig,
    desconto: Decimal,
    subtotal: Decimal,
    cobrir_desconto: bool,
    ip: str | None,
) -> User:
    """Quem aprovou, conferido: gerente/dono ativo, senha certa e — quando o problema
    é desconto — teto que cubra o desconto pedido (dono cobre tudo)."""
    from app.modules.usuarios.service import UsuarioService

    email = aprovacao.email.strip().lower()
    # A mesma fila do login para este e-mail: contar, conferir e gravar num passo só.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:espaco, hashtext(:email))"),
        {"espaco": _ESPACO_TRAVA_LOGIN, "email": email},
    )
    bloqueio = await _segundos_de_bloqueio(session, email, ip)
    if bloqueio > 0:
        raise MuitasTentativas(bloqueio)
    try:
        aprovador = await UsuarioService(session).autenticar(email, aprovacao.senha)
    except CredenciaisInvalidas:
        await _registrar_tentativa(email, ip, sucesso=False)
        # Mesma frase para e-mail que não existe, senha errada e conta desativada.
        raise AprovacaoInvalida(
            "E-mail ou senha de quem aprova não conferem.", {"motivo": "CREDENCIAIS"}
        ) from None
    await _registrar_tentativa(email, ip, sucesso=True)
    if aprovador.role not in (Papel.GERENTE, Papel.ADMIN):
        raise AprovacaoInvalida(
            "Só gerente ou dono aprova venda acima da régua.", {"motivo": "CARGO"}
        )
    if cobrir_desconto and passa_do_teto(
        desconto, subtotal, teto_de_desconto(config, aprovador.role)
    ):
        raise AprovacaoInvalida(
            "O desconto passa também do teto de quem aprovou; precisa do dono.",
            {
                "motivo": "TETO_DO_APROVADOR",
                "desconto_percentual": str(percentual_do_desconto(desconto, subtotal)),
                "teto_percentual": str(teto_de_desconto(config, aprovador.role)),
            },
        )
    return aprovador
