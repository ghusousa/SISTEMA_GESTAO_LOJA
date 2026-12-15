"""Exceções de domínio e o handler que as traduz em resposta HTTP.

Regra do projeto: o service lança AppError; só o router conhece HTTP.
"""

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError


class AppError(Exception):
    code = "ERRO"
    http_status = status.HTTP_400_BAD_REQUEST
    message = "Erro na operação."

    def __init__(self, message: str | None = None, detail: dict[str, Any] | None = None):
        self.message = message or self.message
        self.detail = detail or {}
        super().__init__(self.message)


class CredenciaisInvalidas(AppError):
    code = "CREDENCIAIS_INVALIDAS"
    http_status = status.HTTP_401_UNAUTHORIZED
    message = "E-mail ou senha incorretos."


class TokenInvalido(AppError):
    code = "TOKEN_INVALIDO"
    http_status = status.HTTP_401_UNAUTHORIZED
    message = "Sessão inválida ou expirada. Faça login novamente."


class SemPermissao(AppError):
    code = "SEM_PERMISSAO"
    http_status = status.HTTP_403_FORBIDDEN
    message = "Você não tem permissão para esta operação."


class NaoEncontrado(AppError):
    code = "NAO_ENCONTRADO"
    http_status = status.HTTP_404_NOT_FOUND
    message = "Registro não encontrado."


class Duplicado(AppError):
    code = "DUPLICADO"
    http_status = status.HTTP_409_CONFLICT
    message = "Já existe um registro com esses dados."


class EstoqueInsuficiente(AppError):
    code = "ESTOQUE_INSUFICIENTE"
    http_status = status.HTTP_409_CONFLICT
    message = "Estoque insuficiente."


class OperacaoInvalida(AppError):
    code = "OPERACAO_INVALIDA"
    http_status = status.HTTP_409_CONFLICT
    message = "Operação não permitida no estado atual."


class ConflitoDeInventario(OperacaoInvalida):
    code = "CONFLITO_INVENTARIO"
    message = "O saldo mudou durante a contagem. Confira as peças em conflito."


class ContaDeDemonstracao(OperacaoInvalida):
    """A conta do dono da demonstração (DEMO_ADMIN_EMAIL, na Vercel ou na demo que sobe com
    a loja em `/demo`) não sai nem muda de acesso: é com ela que o próximo revisor da App
    Store entra (ADR-45, ADR-46)."""

    code = "CONTA_DE_DEMONSTRACAO"
    message = (
        "Esta é a conta da demonstração, que fica no ar para a próxima pessoa que for testar: "
        "ela não pode ser excluída, perder o papel de dono, ser desativada nem trocar de senha. "
        "Para testar a exclusão de conta, crie uma conta de funcionário em Usuários e exclua-a."
    )


class PagamentoDivergente(AppError):
    code = "PAGAMENTO_DIVERGENTE"
    http_status = status.HTTP_422_UNPROCESSABLE_CONTENT
    message = "A soma dos pagamentos não confere com o total da venda."


class Validacao(AppError):
    code = "VALIDACAO"
    http_status = status.HTTP_422_UNPROCESSABLE_CONTENT
    message = "Dados inválidos."


class SenhaIncorreta(AppError):
    """A senha que confirma um ato de quem JÁ está logado (excluir a própria conta) não
    confere.

    É 422, nunca 401: o cliente lê 401 como "sessão vencida", tenta renovar e, recusada a
    renovação, desloga — errar a senha na confirmação derrubaria a sessão que ela devia só
    confirmar. É o mesmo cuidado do `senha_atual` do backup (ADR-28).
    """

    code = "SENHA_INCORRETA"
    http_status = status.HTTP_422_UNPROCESSABLE_CONTENT
    message = "Senha incorreta. A conta continua como estava."


class MuitasTentativas(AppError):
    """Bloqueio de força bruta: erros de senha demais no mesmo e-mail ou IP.

    Carrega os segundos até liberar, que viram o cabeçalho `Retry-After` no handler.
    """

    code = "MUITAS_TENTATIVAS"
    http_status = status.HTTP_429_TOO_MANY_REQUESTS
    message = "Tentativas de mais. Espere um pouco antes de tentar de novo."

    def __init__(self, segundos: int):
        super().__init__(detail={"retry_after": segundos})
        self.segundos = segundos


#: A resposta ao número do pedido que não cabe na coluna (ver `numero_que_nao_cabe_no_banco`).
NUMERO_FORA_DO_BANCO = (
    "Um número do pedido passa do maior que o banco guarda: não existe registro com ele."
)


def numero_que_nao_cabe_no_banco(exc: BaseException) -> bool:
    """O banco recusou um NÚMERO do pedido antes mesmo de rodar o comando?

    Um id 99999999999 numa rota `/{id}` (a coluna é INTEGER), um `?page=` gigante (o OFFSET
    estoura o BIGINT), um `substitui_id` enorme no corpo: o asyncpg não consegue codificar o
    valor e desiste ANTES de mandar o comando — a origem é um `OverflowError` na cadeia do
    erro. Isso é pedido inválido (422), não defeito do servidor (500 com traceback no log), e
    vale para toda rota com número, de uma vez: validar cada `/{id}` da API um por um deixaria
    a próxima rota de fora. Nenhum valor chegou ao banco, e nada mudou nele.
    """
    vistos: set[int] = set()
    atual: BaseException | None = exc
    while atual is not None and id(atual) not in vistos:
        if isinstance(atual, OverflowError):
            return True
        vistos.add(id(atual))
        atual = atual.__cause__ or atual.__context__
    return False


def registrar_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        # Retry-After é o cabeçalho padrão do 429: diz ao cliente (e a um humano) quantos
        # segundos esperar. O front lê daqui para mostrar "tente de novo em X". Vale para todo
        # 429 que saiba o prazo (a força bruta, o chamado do leitor rápido demais), e não só
        # para um `code`: o próximo 429 ganharia o corpo sem o cabeçalho, calado.
        cabecalhos = (
            {"Retry-After": str(exc.detail["retry_after"])}
            if exc.http_status == status.HTTP_429_TOO_MANY_REQUESTS
            and "retry_after" in exc.detail
            else None
        )
        return JSONResponse(
            status_code=exc.http_status,
            content={"code": exc.code, "message": exc.message, "detail": exc.detail},
            headers=cabecalhos,
        )

    @app.exception_handler(DBAPIError)
    async def _numero_fora_do_banco(_: Request, exc: DBAPIError) -> JSONResponse:
        if not numero_que_nao_cabe_no_banco(exc):
            # Qualquer outro erro do banco segue como era: 500, com o traceback no log.
            raise exc
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"code": "VALIDACAO", "message": NUMERO_FORA_DO_BANCO, "detail": {}},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        campos = [
            {
                "campo": ".".join(str(p) for p in err["loc"][1:]) or str(err["loc"][0]),
                "erro": err["msg"],
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "code": "VALIDACAO",
                "message": "Dados inválidos.",
                "detail": {"campos": campos},
            },
        )
