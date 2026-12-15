"""Quem chamou, e quantas vezes: IP confiável e teto das rotas sensíveis.

O login já tem a trava dele no banco (ADR-24). Faltava o resto do que confere segredo ou
código curto — renovar sessão, trocar/excluir com a senha atual, aceitar o código de 6
caracteres do leitor, mexer no backup com a senha —, onde uma rajada só custava banda.

O teto é em memória, por processo: na loja é um processo só, que é onde a trava precisa
valer; na Vercel vale por instância da função (limite nomeado, não selo). Janela deslizante
simples, sem tabela nova para o que o banco já guarda do login.
"""

import ipaddress
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import settings
from app.core.exceptions import MuitasTentativas


def ip_do_cliente(request: Request) -> str | None:
    """O IP de quem chamou, só aceitando X-Forwarded-For de proxy confiável.

    Confiável é: a pilha do compose (só o Caddy alcança a API, e ele reescreve o
    cabeçalho), a plataforma da Vercel, ou uma rede listada em PROXIES_CONFIAVEIS de onde a
    conexão veio. Fora disso o cabeçalho é texto que o cliente escreveu — aceitá-lo deixava
    a força bruta trocar de "IP" a cada tentativa e furar o teto por IP da ADR-24.
    """
    direto = request.client.host if request.client else None
    encaminhado = request.headers.get("x-forwarded-for")
    if not encaminhado:
        return direto
    try:
        cadeia = [ipaddress.ip_address(p.strip()) for p in encaminhado.split(",") if p.strip()]
    except ValueError:
        return direto  # cabeçalho ilegível não vira IP de ninguém
    if not cadeia:
        return direto
    if settings.confiar_no_proxy_da_pilha or settings.vercel:
        # O Caddy da pilha REESCREVE o cabeçalho (um IP só, o de quem conectou nele) e a
        # Vercel o põe ela mesma: o primeiro é o cliente.
        return str(cadeia[0])
    if not direto:
        return direto

    def confiavel(endereco: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
        try:
            return any(
                endereco in ipaddress.ip_network(rede, strict=False)
                for rede in settings.proxies_confiaveis
            )
        except ValueError:
            return False

    try:
        if not confiavel(ipaddress.ip_address(direto)):
            return direto
    except ValueError:
        return direto
    # Proxy que ACRESCENTA (o comum fora da pilha): o cliente pode ter escrito o começo
    # da lista. Vale o primeiro NÃO confiável vindo da direita — o que o proxy confiável
    # mais próximo viu conectar —, nunca o primeiro da lista.
    for endereco in reversed(cadeia):
        if not confiavel(endereco):
            return str(endereco)
    return str(cadeia[0])


class Limite:
    """No máximo `maximo` chamadas por chave em `janela` segundos; depois, 429."""

    _todos: list["Limite"] = []

    def __init__(self, maximo: int, janela: int) -> None:
        self.maximo = maximo
        self.janela = janela
        self._chamadas: dict[str, deque[float]] = defaultdict(deque)
        Limite._todos.append(self)

    def conferir(self, chave: str) -> None:
        agora = time.monotonic()
        fila = self._chamadas[chave]
        while fila and agora - fila[0] >= self.janela:
            fila.popleft()
        if len(fila) >= self.maximo:
            raise MuitasTentativas(max(1, int(self.janela - (agora - fila[0]))))
        fila.append(agora)
        # Chave que esfriou não fica para sempre na memória de um processo que não reinicia.
        if len(self._chamadas) > 10_000:
            vivas = {k: v for k, v in self._chamadas.items()
                     if v and agora - v[-1] < self.janela}
            self._chamadas = defaultdict(deque, vivas)

    @classmethod
    def limpar_todos(cls) -> None:
        for limite in cls._todos:
            limite._chamadas.clear()


#: Renovar sessão: a loja inteira atrás de um IP só renova de meia em meia hora por aparelho.
LIMITE_REFRESH = Limite(120, 60)
#: Conferir a senha de quem já entrou (trocar, excluir, backup): bcrypt não é oráculo grátis.
LIMITE_SENHA = Limite(15, 15 * 60)
#: Código de 6 caracteres do leitor: chutar tem de custar tempo.
LIMITE_CODIGO = Limite(20, 15 * 60)
