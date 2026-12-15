from fastapi import APIRouter, Cookie, Request, Response, status
from typing import Annotated

from app.core.config import settings
from app.core.deps import CurrentUser, SessionDep
from app.core.exceptions import TokenInvalido
from app.core.limite import LIMITE_REFRESH, ip_do_cliente
from app.modules.auth.schemas import LoginIn, RefreshIn, TokenOut
from app.modules.auth.service import AuthService
from app.modules.usuarios.schemas import UsuarioOut

router = APIRouter(prefix="/auth", tags=["auth"])

COOKIE_REFRESH = "loja_refresh"


def caminho_do_cookie(request: Request) -> str:
    """Onde o cookie do refresh vale: as rotas de auth DESTA API, com o prefixo dela.

    A loja e a demonstração moram no mesmo domínio (`/` e `/demo`, ADR-46) e o cookie tem o
    mesmo nome nas duas. É o caminho que separa: o da demo vale só sob `/demo/api/v1/auth`,
    então o navegador nunca manda o refresh da loja para a demo, nem o contrário — e sair
    de uma não derruba a outra.
    """
    return f"{request.scope.get('root_path', '')}/api/v1/auth"


def _guardar_refresh(resposta: Response, request: Request, token: str) -> None:
    """Grava o refresh num cookie que o JavaScript não enxerga.

    O app do celular guarda os tokens no cofre do sistema, mas no navegador não existe
    equivalente: refresh em localStorage é lido por qualquer script injetado. Com httpOnly
    o token vai e volta sozinho, sem passar pelo código da página.
    """
    resposta.set_cookie(
        COOKIE_REFRESH,
        token,
        httponly=True,
        # SameSite=strict: o cookie não acompanha requisição vinda de outro site, que é o
        # que impediria um formulário hostil de disparar rotação de sessão.
        samesite="strict",
        secure=settings.ambiente.lower() not in {"dev", "test", "local"},
        max_age=settings.refresh_token_expire_days * 24 * 3600,
        path=caminho_do_cookie(request),
    )


def apagar_refresh(resposta: Response, request: Request) -> None:
    """Tira o cookie do refresh do navegador — no MESMO caminho em que foi gravado, senão o
    navegador o trata como outro cookie e o original fica."""
    resposta.delete_cookie(COOKIE_REFRESH, path=caminho_do_cookie(request))


def _e_navegador(request: Request) -> bool:
    """O cliente guarda o refresh no cookie, e não precisa dele no JSON?

    Contrato por cliente, sem quebrar o app instalado: quem se declara em
    `X-Loja-Cliente` manda (`navegador` ou `app`); sem declaração, `Sec-Fetch-Site` —
    que todo navegador atual põe num fetch e o app nativo não põe — diz que é navegador.
    O app de hoje, sem cabeçalho nenhum, continua recebendo o refresh no JSON.
    """
    declarado = request.headers.get("x-loja-cliente", "").strip().lower()
    if declarado in {"navegador", "app"}:
        return declarado == "navegador"
    return "sec-fetch-site" in request.headers


def _sem_refresh_no_json(tokens: TokenOut) -> TokenOut:
    return tokens.model_copy(update={"refresh_token": None})

@router.post("/login", response_model=TokenOut, response_model_exclude_none=True, summary="Entrar")
async def login(
    session: SessionDep, request: Request, resposta: Response, dados: LoginIn
) -> TokenOut:
    tokens = await AuthService(session).login(dados.email, dados.senha, ip_do_cliente(request))
    assert tokens.refresh_token is not None
    _guardar_refresh(resposta, request, tokens.refresh_token)
    return _sem_refresh_no_json(tokens) if _e_navegador(request) else tokens


@router.post("/refresh", response_model=TokenOut, response_model_exclude_none=True,
             summary="Renovar sessão (rotaciona o refresh)")
async def refresh(
    session: SessionDep,
    request: Request,
    resposta: Response,
    dados: RefreshIn | None = None,
    loja_refresh: Annotated[str | None, Cookie()] = None,
) -> TokenOut:
    """Aceita o token no corpo (app do celular) ou no cookie (navegador).

    E responde pelo mesmo caminho: veio no cookie, volta só no cookie.
    """
    LIMITE_REFRESH.conferir(ip_do_cliente(request) or "sem-ip")
    do_corpo = dados.refresh_token if dados else None
    token = do_corpo or loja_refresh
    if not token:
        raise TokenInvalido("Sessão não encontrada.")
    tokens = await AuthService(session).refresh(token)
    assert tokens.refresh_token is not None
    _guardar_refresh(resposta, request, tokens.refresh_token)
    return tokens if do_corpo else _sem_refresh_no_json(tokens)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Sair")
async def logout(
    session: SessionDep,
    request: Request,
    resposta: Response,
    _: CurrentUser,
    dados: RefreshIn | None = None,
    loja_refresh: Annotated[str | None, Cookie()] = None,
) -> None:
    token = (dados.refresh_token if dados else None) or loja_refresh
    if token:
        await AuthService(session).logout(token)
    apagar_refresh(resposta, request)


@router.get("/me", response_model=UsuarioOut, summary="Usuário da sessão atual")
async def me(user: CurrentUser) -> UsuarioOut:
    return UsuarioOut.model_validate(user)
