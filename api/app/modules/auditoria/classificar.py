"""Traduz uma requisição HTTP no que a loja entende: 'Cancelou a venda #87'.

Isto é o que faz o diário ser legível para o dono em vez de uma tabela de rotas. O mapa é
explícito de propósito: cada ação que merece registro está listada com a frase que o dono
vê. O que não estiver no mapa não é perdido — vira um registro genérico, para nada passar
despercebido, e é sinal de que uma rota nova precisa de uma linha aqui.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Ato:
    acao: str
    descricao: str
    entidade: str | None = None
    entidade_id: int | None = None


#: (método, regex do caminho SEM o /api/v1, código, molde da frase, entidade).
#: `{id}` no molde é o primeiro grupo capturado da regex.
_REGRAS: list[tuple[str, re.Pattern[str], str, str, str | None]] = [
    # vendas
    ("POST", re.compile(r"^/vendas$"), "VENDA_CRIADA", "Registrou uma venda", "venda"),
    ("POST", re.compile(r"^/vendas/(\d+)/cancelamento$"), "VENDA_CANCELADA", "Cancelou a venda #{id}", "venda"),
    ("POST", re.compile(r"^/vendas/(\d+)/devolucoes$"), "DEVOLUCAO", "Registrou uma devolução na venda #{id}", "venda"),
    ("POST", re.compile(r"^/vendas/(\d+)/devolucoes/\d+/estorno$"), "DEVOLUCAO_ESTORNADA", "Estornou uma devolução da venda #{id}", "venda"),
    ("POST", re.compile(r"^/vendas/(\d+)/nfce$"), "NFCE_EMITIDA", "Pediu a NFC-e da venda #{id}", "venda"),
    # estoque
    ("POST", re.compile(r"^/estoque/entradas$"), "ENTRADA", "Deu entrada de mercadoria", "estoque"),
    ("POST", re.compile(r"^/estoque/ajustes$"), "AJUSTE", "Ajustou o estoque à mão", "estoque"),
    ("POST", re.compile(r"^/estoque/inventarios$"), "INVENTARIO", "Registrou um inventário", "estoque"),
    ("POST", re.compile(r"^/estoque/entradas/(\d+)/estorno$"), "ENTRADA_ESTORNADA", "Estornou a entrada #{id}", "estoque"),
    # catálogo
    ("POST", re.compile(r"^/produtos$"), "PRODUTO_CRIADO", "Cadastrou uma peça nova", "produto"),
    ("POST", re.compile(r"^/produtos/com-entrada$"), "PRODUTO_COM_ENTRADA", "Cadastrou peça nova já com a entrada inicial", "produto"),
    ("PATCH", re.compile(r"^/produtos/(\d+)$"), "PRODUTO_EDITADO", "Editou o produto #{id}", "produto"),
    ("DELETE", re.compile(r"^/produtos/(\d+)$"), "PRODUTO_EXCLUIDO", "Excluiu o produto #{id}", "produto"),
    ("PUT", re.compile(r"^/produtos/(\d+)/foto$"), "FOTO", "Trocou a foto do produto #{id}", "produto"),
    ("POST", re.compile(r"^/produtos/(\d+)/variantes$"), "PECA_ADICIONADA", "Adicionou uma peça ao produto #{id}", "produto"),
    ("PATCH", re.compile(r"^/variantes/(\d+)$"), "PECA_EDITADA", "Editou a peça #{id} (preço, custo ou código)", "variante"),
    ("DELETE", re.compile(r"^/variantes/(\d+)$"), "PECA_EXCLUIDA", "Excluiu a peça #{id}", "variante"),
    ("POST", re.compile(r"^/categorias$"), "CATEGORIA_CRIADA", "Criou uma categoria", "categoria"),
    ("PATCH", re.compile(r"^/categorias/(\d+)$"), "CATEGORIA_EDITADA", "Renomeou a categoria #{id}", "categoria"),
    ("DELETE", re.compile(r"^/categorias/(\d+)$"), "CATEGORIA_EXCLUIDA", "Excluiu a categoria #{id}", "categoria"),
    # crediário
    ("POST", re.compile(r"^/clientes$"), "CLIENTE_CRIADO", "Cadastrou um cliente no crediário", "cliente"),
    ("POST", re.compile(r"^/clientes/balcao$"), "CLIENTE_CRIADO_BALCAO", "Cadastrou um cliente no balcão", "cliente"),
    ("PATCH", re.compile(r"^/clientes/(\d+)$"), "CLIENTE_EDITADO", "Editou o cliente #{id}", "cliente"),
    ("DELETE", re.compile(r"^/clientes/(\d+)$"), "CLIENTE_EXCLUIDO", "Excluiu o cliente #{id}", "cliente"),
    ("POST", re.compile(r"^/clientes/(\d+)/pagamentos$"), "FIADO_RECEBIDO", "Recebeu um pagamento de fiado do cliente #{id}", "cliente"),
    ("POST", re.compile(r"^/clientes/(\d+)/pagamentos/\d+/estorno$"), "FIADO_RECEBIMENTO_ESTORNADO", "Estornou um recebimento de fiado do cliente #{id}", "cliente"),
    # despesas
    ("POST", re.compile(r"^/despesas$"), "DESPESA_CRIADA", "Lançou uma despesa", "despesa"),
    ("PATCH", re.compile(r"^/despesas/(\d+)$"), "DESPESA_EDITADA", "Editou a despesa #{id}", "despesa"),
    ("DELETE", re.compile(r"^/despesas/(\d+)$"), "DESPESA_EXCLUIDA", "Excluiu a despesa #{id}", "despesa"),
    ("POST", re.compile(r"^/despesas/replicar-recorrentes$"), "DESPESAS_REPLICADAS", "Trouxe as contas fixas do mês", "despesa"),
    ("POST", re.compile(r"^/despesas/categorias$"), "CATEGORIA_DESPESA", "Criou uma categoria de despesa", "despesa"),
    ("PATCH", re.compile(r"^/despesas/categorias/(\d+)$"), "CATEGORIA_DESPESA_EDITADA", "Renomeou a categoria de despesa #{id}", "despesa"),
    ("DELETE", re.compile(r"^/despesas/categorias/(\d+)$"), "CATEGORIA_DESPESA_EXCLUIDA", "Excluiu uma categoria de despesa", "despesa"),
    # caixa
    ("POST", re.compile(r"^/caixa/fechamentos$"), "CAIXA_FECHADO", "Fechou o caixa do dia", "caixa"),
    ("POST", re.compile(r"^/caixa/turnos$"), "CAIXA_TURNO_ABERTO", "Abriu o turno da gaveta", "caixa"),
    ("POST", re.compile(r"^/caixa/turnos/(\d+)/movimentos$"), "CAIXA_MOVIMENTO", "Sangria ou suprimento no turno #{id}", "caixa"),
    # condicional — a peça que foi para a casa da cliente provar
    ("POST", re.compile(r"^/condicionais$"), "CONDICIONAL_ABERTA", "Abriu uma condicional (peças saíram para a cliente provar)", "condicional"),
    ("POST", re.compile(r"^/condicionais/(\d+)/fechamento$"), "CONDICIONAL_FECHADA", "Fechou a condicional #{id}", "condicional"),
    # contas a pagar do fornecedor
    ("POST", re.compile(r"^/contas-pagar$"), "CONTA_PAGAR_LANCADA", "Lançou uma conta a pagar de fornecedor", "conta_pagar"),
    ("PATCH", re.compile(r"^/contas-pagar/(\d+)$"), "CONTA_PAGAR_EDITADA", "Corrigiu a conta a pagar #{id}", "conta_pagar"),
    ("DELETE", re.compile(r"^/contas-pagar/(\d+)$"), "CONTA_PAGAR_EXCLUIDA", "Excluiu a conta a pagar #{id}", "conta_pagar"),
    ("POST", re.compile(r"^/contas-pagar/(\d+)/pagamento$"), "CONTA_PAGA", "Marcou como paga a conta #{id}", "conta_pagar"),
    ("DELETE", re.compile(r"^/contas-pagar/(\d+)/pagamento$"), "CONTA_PAGAMENTO_DESFEITO", "Desfez o pagamento da conta #{id}", "conta_pagar"),
    # usuários — os mais sensíveis: mexer em quem entra no sistema
    ("POST", re.compile(r"^/usuarios$"), "USUARIO_CRIADO", "Criou um usuário", "usuario"),
    ("PATCH", re.compile(r"^/usuarios/(\d+)/senha$"), "SENHA_REDEFINIDA", "Redefiniu a senha do usuário #{id}", "usuario"),
    ("PATCH", re.compile(r"^/usuarios/me/senha$"), "SENHA_PROPRIA", "Trocou a própria senha", "usuario"),
    ("DELETE", re.compile(r"^/usuarios/me$"), "USUARIO_EXCLUIU_PROPRIA_CONTA", "Excluiu a própria conta", "usuario"),
    ("PATCH", re.compile(r"^/usuarios/(\d+)$"), "USUARIO_EDITADO", "Editou o usuário #{id} (papel, acesso, comissão ou meta)", "usuario"),
    ("DELETE", re.compile(r"^/usuarios/(\d+)$"), "USUARIO_EXCLUIDO", "Excluiu o usuário #{id}", "usuario"),
    # identidade da loja
    ("PATCH", re.compile(r"^/configuracao$"), "LOJA_CONFIGURADA", "Mudou os dados da loja (nome, ramo, contato ou fiscais)", "loja"),
    ("PUT", re.compile(r"^/backup$"), "BACKUP_CONFIGURADO", "Mexeu na configuração do backup", "backup"),
    # taxa da maquininha — muda o resultado de toda venda no cartão dali em diante
    ("POST", re.compile(r"^/taxas-cartao$"), "TAXA_CRIADA", "Cadastrou uma taxa da maquininha", "taxa"),
    ("PATCH", re.compile(r"^/taxas-cartao/(\d+)$"), "TAXA_EDITADA", "Mudou a taxa da maquininha #{id}", "taxa"),
    ("DELETE", re.compile(r"^/taxas-cartao/(\d+)$"), "TAXA_EXCLUIDA", "Excluiu a taxa da maquininha #{id}", "taxa"),
    # celular como leitor do computador (ADR-43): ligar e desligar. Os bipes não entram
    # (ver `_IGNORAR`); o que entra é a venda, a entrada ou a devolução que vem depois.
    ("POST", re.compile(r"^/leitor/pareamentos/aceitar$"), "LEITOR_PAREADO", "Ligou o celular como leitor de código de barras de um computador", "leitor"),
    # O chamado do computador (ADR-47): ligar é atender, como aceitar o código é ligar.
    ("POST", re.compile(r"^/leitor/chamados/(\d+)/atender$"), "LEITOR_PAREADO", "Ligou o celular como leitor do computador pelo chamado #{id}", "leitor"),
    ("DELETE", re.compile(r"^/leitor/pareamentos/(\d+)$"), "LEITOR_DESLIGADO", "Desligou o celular-leitor #{id}", "leitor"),
    # sessão
    ("POST", re.compile(r"^/auth/logout$"), "LOGOUT", "Saiu do sistema", None),
]

#: Rotas que mudam algo mas não merecem uma linha no diário — puro ruído.
_IGNORAR = [
    ("POST", re.compile(r"^/auth/login$")),  # login tem tratamento próprio (sucesso/falha)
    ("POST", re.compile(r"^/auth/refresh$")),  # renovar sessão acontece toda hora, sozinho
    # Só reserva o próximo número de etiqueta (a sequência anda, nada mais muda). O ato é o
    # cadastro que vem depois, e esse já tem frase; aqui seria um "OUTRO" a cada peça nova.
    ("POST", re.compile(r"^/variantes/gerar-codigo-interno$")),
    # Leitor pelo celular (ADR-43). Gerar o código só mostra um código na tela — o ato é o
    # aceite, que tem frase. Cada bipe é uma tecla do leitor: o ato é a venda depois, e uma
    # linha por bipe afogaria o diário. E a tela do computador retira a fila de 2 em 2 s.
    ("POST", re.compile(r"^/leitor/pareamentos$")),
    ("POST", re.compile(r"^/leitor/bipes$")),
    ("POST", re.compile(r"^/leitor/pareamentos/\d+/retirar$")),
    # Chamar o celular (ADR-47) é como gerar o código: só um pedido na tela, e o ato é o
    # atender. O registro do aparelho para as notificações é manutenção do app (a cada
    # sessão), e o DELETE dele nem tem sessão — nenhum dos dois é ato da loja.
    ("POST", re.compile(r"^/leitor/chamados$")),
    ("PUT", re.compile(r"^/notificacoes/aparelho$")),
    ("DELETE", re.compile(r"^/notificacoes/aparelho$")),
    # Consulta de vale e POST so para o codigo nao viajar na URL; nao muda nada
    # (tentativas tem tabela propria) e o codigo nunca entra no diario.
    ("POST", re.compile(r"^/vendas/vales/consulta$")),
]


def classificar(metodo: str, caminho: str) -> Ato | None:
    """Devolve o Ato de uma requisição, ou None se ela não deve entrar no diário.

    `caminho` é o path já sem o prefixo /api/v1 e sem query string.
    """
    metodo = metodo.upper()
    caminho = caminho.rstrip("/") or "/"

    for m, regex in _IGNORAR:
        if m == metodo and regex.match(caminho):
            return None

    for m, regex, acao, molde, entidade in _REGRAS:
        if m != metodo:
            continue
        achou = regex.match(caminho)
        if achou:
            ent_id = int(achou.group(1)) if achou.groups() else None
            descricao = molde.format(id=ent_id) if ent_id is not None else molde
            return Ato(acao=acao, descricao=descricao, entidade=entidade, entidade_id=ent_id)

    # Mutação que o mapa não conhece: registra genérico em vez de perder. Se aparecer no
    # diário, é sinal de que uma rota nova precisa de uma linha em `_REGRAS`.
    if metodo in {"POST", "PUT", "PATCH", "DELETE"}:
        return Ato(acao="OUTRO", descricao=f"{metodo} {caminho}", entidade=None, entidade_id=None)
    return None
