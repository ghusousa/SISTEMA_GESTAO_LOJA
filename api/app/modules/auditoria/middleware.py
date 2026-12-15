"""A borda que registra tudo: um middleware que, depois de cada mutação bem-sucedida,
escreve uma linha no diário — sem cada rota precisar lembrar de fazê-lo.

**Por que na borda e não em cada serviço:** registrar em cada endpoint é a garantia de que
um dia alguém esquece, e o buraco no diário é exatamente onde importa. Aqui é um lugar só,
e o mapa de `classificar.py` decide o que vira frase.

**Por que numa sessão própria:** o Starlette roda o endpoint numa task separada, então a
sessão do request já foi fechada quando o middleware retoma. Abrimos uma sessão nova, curta,
só para o INSERT — e se ela falhar, o diário perde uma linha, mas a operação do usuário NÃO
é afetada (o `try/except` é largo de propósito: auditoria nunca derruba a venda).

Login (sucesso e falha) e refresh NÃO passam por aqui — `classificar` os ignora. Login tem
tratamento próprio no `AuthService`, que conhece o e-mail digitado mesmo quando a conta não
existe; refresh é ruído automático.
"""

import ipaddress
import logging
import os
import re
from datetime import date, datetime
from decimal import Decimal

from starlette.middleware.base import BaseHTTPMiddleware
from sqlalchemy import text
from starlette.requests import Request

from app.core.db import SessionLocal
from app.core.security import decodificar_token
from app.modules.auditoria.classificar import classificar
from app.modules.auditoria.repository import AuditoriaRepository
from app.modules.usuarios.models import User

log = logging.getLogger("auditoria")

_PREFIXO = "/api/v1"
_MUTACOES = {"POST", "PUT", "PATCH", "DELETE"}


def _caminho_na_api(request: Request) -> str:
    """O caminho como a API o enxerga, sem o prefixo em que ela foi montada.

    A demonstração em `/demo` (ADR-46) recebe `/demo/api/v1/vendas`, com "/demo" no
    `root_path`. Lido cru, nada começava com `/api/v1` e TODA mutação da demo saía do
    diário, calada; e o caminho gravado tem de ser o mesmo nas duas, que o mapa de
    `classificar.py` é um só.
    """
    caminho = request.url.path
    raiz = request.scope.get("root_path", "")
    if raiz and caminho.startswith(raiz):
        caminho = caminho[len(raiz):] or "/"
    return caminho


def _ip(request: Request) -> str | None:
    """X-Forwarded-For só quando o par direto é proxy confiável configurado.

    `PROXIES_CONFIAVEIS` é lista de IPs/CIDRs separados por vírgula. Sem ela,
    cabeçalho nenhum muda o IP: quem chama direto não escolhe o próprio rastro.
    """
    direto = request.client.host if request.client else None
    if not direto:
        return None
    try:
        endereco = ipaddress.ip_address(direto)
    except ValueError:
        return direto
    confiaveis = []
    for parte in os.environ.get("PROXIES_CONFIAVEIS", "").split(","):
        parte = parte.strip()
        if parte:
            try:
                confiaveis.append(ipaddress.ip_network(parte, strict=False))
            except ValueError:
                continue
    if any(endereco in rede for rede in confiaveis):
        encaminhado = request.headers.get("x-forwarded-for", "")
        primeiro = encaminhado.split(",")[0].strip()
        if primeiro:
            try:
                return str(ipaddress.ip_address(primeiro))[:64]
            except ValueError:
                pass
    return direto


#: Antes/depois só destes campos. Lista branca de propósito: senha, token, e-mail
#: e qualquer coluna nova ficam fora até alguém decidir, nomeado, que entram.
_SNAPSHOTS = [
    (re.compile(r"^/variantes/(\d+)$"), "product_variants",
     ["size", "color", "barcode", "cost_price", "sale_price", "min_stock"]),
    (re.compile(r"^/produtos/(\d+)$"), "products",
     ["category_id", "name", "description", "ncm", "cest", "origem", "cfop"]),
    (re.compile(r"^/despesas/(\d+)$"), "expenses",
     ["category_id", "description", "amount", "expense_date", "is_recurring",
      "note", "paid_in_cash"]),
    (re.compile(r"^/despesas/categorias/(\d+)$"), "expense_categories", ["name"]),
    (re.compile(r"^/categorias/(\d+)$"), "categories", ["name"]),
    (re.compile(r"^/usuarios/(\d+)$"), "users",
     ["name", "role", "is_active", "comissao_percentual", "meta_diaria"]),
    (re.compile(r"^/taxas-cartao/(\d+)$"), "card_fees",
     ["forma", "parcelas_de", "parcelas_ate", "percentual", "prazo_dias"]),
    # Cliente: so o limite de credito. Nome, telefone, documento e nascimento sao
    # dado pessoal e nao entram no diario (a exclusao LGPD nao alcancaria a copia).
    (re.compile(r"^/clientes/(\d+)$"), "customers", ["credit_limit"]),
    (re.compile(r"^/contas-pagar/(\d+)$"), "payables",
     ["supplier", "description", "amount", "due_date", "invoice_number"]),
]

#: Tentativa barrada que o dono precisa ver (403/409). 422 de formulário é ruído.
_BARRADAS_IMPORTANTES = {
    "VENDA_CANCELADA", "DEVOLUCAO", "AJUSTE", "INVENTARIO", "ENTRADA_ESTORNADA",
    "CAIXA_FECHADO", "NFCE_EMITIDA", "BACKUP_CONFIGURADO", "USUARIO_CRIADO",
    "USUARIO_EDITADO", "USUARIO_EXCLUIDO", "SENHA_REDEFINIDA", "DESPESA_EXCLUIDA",
    "DEVOLUCAO_ESTORNADA", "FIADO_RECEBIMENTO_ESTORNADO", "CAIXA_MOVIMENTO",
}


def _serializar(valor):
    if isinstance(valor, (Decimal, date, datetime)):
        return str(valor)
    return valor


async def _snapshot(sessao, metodo: str, caminho: str):
    if metodo != "PATCH":
        return None
    for regex, tabela, campos in _SNAPSHOTS:
        achou = regex.match(caminho.rstrip("/") or "/")
        if achou:
            linha = (
                await sessao.execute(
                    text(f"SELECT {', '.join(campos)} FROM {tabela} WHERE id = :id"),
                    {"id": int(achou.group(1))},
                )
            ).mappings().first()
            return (
                {campo: _serializar(linha[campo]) for campo in campos}
                if linha is not None else None
            )
    return None


def fora_do_diario(request: Request) -> None:
    """A rota avisa a borda: esta resposta 2xx não foi um ato, não vira linha no diário.

    Só para o caminho idempotente que não mudou nada — desligar o que já tinha terminado, o
    reenvio de um aceite (ADR-43). Sem isto o diário mostraria atos que não aconteceram, no
    nome de quem só estava saindo do sistema. Esquecer de chamar deixa uma linha a mais;
    nunca esconde um ato, que é o que o registro na borda protege.
    """
    request.state.fora_do_diario = True


def congelar_autor(request: Request, usuario: User) -> None:
    """A rota avisa a borda: a conta de quem age vai deixar de existir NESTE ato.

    É o "Excluir minha conta" (ADR-45). A linha do diário é gravada depois do commit, e aí
    a conta já saiu: buscá-la pelo id não acha nada, e o `user_id` dela quebraria o FK — a
    linha inteira se perderia no `try/except`. Com isto, ela sai sem o vínculo e com o nome
    e o papel de ANTES, congelados como em todo ato (ADR-23). Chamar antes do service: depois
    do commit o objeto já não tem o que ler.
    """
    request.state.autor_congelado = (usuario.name, usuario.role)


def _quem(request: Request) -> tuple[int, str] | None:
    """(user_id, papel) do token da requisição, ou None se não houver token válido."""
    cabecalho = request.headers.get("authorization", "")
    if not cabecalho.lower().startswith("bearer "):
        return None
    try:
        payload = decodificar_token(cabecalho[7:], "access")
        return int(payload["sub"]), str(payload.get("role", ""))
    except Exception:
        return None


class AuditoriaMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        antes = None
        try:
            caminho_inicial = _caminho_na_api(request)
            if caminho_inicial.startswith(_PREFIXO) and _quem(request) is not None:
                async with SessionLocal() as sessao:
                    antes = await _snapshot(
                        sessao, request.method, caminho_inicial[len(_PREFIXO):]
                    )
        except Exception:  # noqa: BLE001 — auditoria nunca derruba a requisição
            log.exception("Falha ao fotografar o antes da auditoria")
        resposta = await call_next(request)

        try:
            if request.method not in _MUTACOES:
                return resposta
            caminho_na_api = _caminho_na_api(request)
            if not caminho_na_api.startswith(_PREFIXO):
                return resposta
            barrada = resposta.status_code in (403, 409)
            if resposta.status_code >= 400 and not barrada:
                return resposta
            # A rota disse que nada mudou (`fora_do_diario`): um 204 sem efeito não é ato.
            if getattr(request.state, "fora_do_diario", False):
                return resposta

            caminho = caminho_na_api[len(_PREFIXO):]
            ato = classificar(request.method, caminho)
            if ato is None or (barrada and ato.acao not in _BARRADAS_IMPORTANTES):
                return resposta

            identidade = _quem(request)
            if identidade is None:
                return resposta  # mutação sem token válido: não há a quem atribuir
            user_id, papel = identidade

            async with SessionLocal() as sessao:
                congelado = getattr(request.state, "autor_congelado", None)
                if congelado is not None:
                    # Excluiu a própria conta: nome e papel de antes de sair, sem vínculo.
                    vinculo, (nome, papel_do_autor) = None, congelado
                else:
                    usuario = await sessao.get(User, user_id)
                    # Conta que não existe mais vai sem vínculo: o FK derrubaria a linha.
                    vinculo = usuario.id if usuario else None
                    nome = usuario.name if usuario else f"usuário #{user_id}"
                    # O papel do BANCO, não o do token: o claim é de quando o token saiu (até
                    # 30 min atrás) e a autorização já usa o do banco. Rebaixada de gerente a
                    # vendedora, o ato seguinte dela não pode entrar no diário como GERENTE.
                    # O claim só serve se a conta nem existir mais.
                    papel_do_autor = usuario.role if usuario else (papel or None)
                alteracoes = None
                if antes is not None and not barrada:
                    depois = await _snapshot(sessao, request.method, caminho)
                    if depois is not None:
                        alteracoes = {
                            campo: {"antes": antes[campo], "depois": depois[campo]}
                            for campo in antes
                            if antes[campo] != depois[campo]
                        } or None
                AuditoriaRepository(sessao).registrar(
                    user_id=vinculo,
                    user_nome=nome,
                    user_papel=papel_do_autor,
                    acao=f"{ato.acao}_BARRADA" if barrada else ato.acao,
                    descricao=(
                        f"Tentativa barrada ({resposta.status_code}): {ato.descricao}"
                        if barrada else ato.descricao
                    ),
                    metodo=request.method,
                    caminho=caminho,
                    entidade=ato.entidade,
                    entidade_id=ato.entidade_id,
                    ip=_ip(request),
                    status_http=resposta.status_code,
                    alteracoes=alteracoes,
                )
                await sessao.commit()
        except Exception:  # noqa: BLE001 — auditoria nunca pode derrubar a requisição
            log.exception("Falha ao registrar auditoria (a requisição seguiu normalmente)")

        return resposta
