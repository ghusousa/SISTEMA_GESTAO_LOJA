"""Fase 5, segunda metade: estornos, contagem cega e corridas.

Cada teste junta o caso que falhava e o caminho válido ao lado: estornado sai de
toda soma mas fica no histórico, e a mesma chave ao mesmo tempo grava uma vez só.
"""

import asyncio
import uuid
from datetime import timedelta
from decimal import Decimal

from test_controle_completo import _categoria, _hoje, _peca, _saldo, _vender


async def _dinheiro_do_dia(client, auth):
    dia = (await client.get("/caixa/dia", headers=auth)).json()
    return next(l for l in dia["linhas"] if l["forma"] == "DINHEIRO")


async def _cliente_com_fiado(client, auth, variante, nome="Maria"):
    chave = str(uuid.uuid4())
    corpo = {"nome": nome, "client_uuid": chave}
    c1 = await client.post("/clientes", headers=auth, json=corpo)
    c2 = await client.post("/clientes", headers=auth, json=corpo)
    assert (c1.status_code, c2.status_code) == (201, 200), c2.text
    assert c1.json()["id"] == c2.json()["id"]
    cliente = c1.json()["id"]
    r = await client.post("/vendas", headers=auth, json={
        "client_uuid": str(uuid.uuid4()), "cliente_id": cliente,
        "itens": [{"variante_id": variante, "quantidade": 1}],
        "pagamentos": [{"forma": "FIADO", "valor": "90.00"}],
        "vencimento_fiado": (_hoje() + timedelta(days=30)).isoformat(),
    })
    assert r.status_code == 201, r.text
    return cliente, r.json()


async def test_estorno_de_recebimento_volta_a_divida_sem_apagar(client, auth_admin):
    variante = await _peca(client, auth_admin)
    cliente, _venda = await _cliente_com_fiado(client, auth_admin, variante)
    pagamento = (await client.post(
        f"/clientes/{cliente}/pagamentos", headers=auth_admin, json={
            "forma": "DINHEIRO", "valor": "90.00", "client_uuid": str(uuid.uuid4())}
    )).json()
    assert (await _dinheiro_do_dia(client, auth_admin))["recebimentos_de_fiado"] == "90.00"

    chave = str(uuid.uuid4())
    corpo = {"motivo": "recebi da cliente errada", "client_uuid": chave}
    r = await client.post(
        f"/clientes/{cliente}/pagamentos/{pagamento['id']}/estorno",
        headers=auth_admin, json=corpo)
    assert r.status_code == 201, r.text
    assert r.json()["estornado_em"] and r.json()["motivo_estorno"] == corpo["motivo"]
    replay = await client.post(
        f"/clientes/{cliente}/pagamentos/{pagamento['id']}/estorno",
        headers=auth_admin, json=corpo)
    assert replay.status_code == 200
    de_novo = await client.post(
        f"/clientes/{cliente}/pagamentos/{pagamento['id']}/estorno",
        headers=auth_admin, json={"motivo": "outra vez"})
    assert de_novo.status_code == 409

    extrato = (await client.get(f"/clientes/{cliente}/extrato", headers=auth_admin)).json()
    assert extrato["deve"] == "90.00" and Decimal(extrato["total_pago"]) == 0
    assert extrato["pagamentos"]["total"] == 1  # o original continua visível
    assert extrato["pagamentos"]["items"][0]["estornado_em"]
    assert (await _dinheiro_do_dia(client, auth_admin))["recebimentos_de_fiado"] == "0.00"
    # E receber de verdade depois funciona.
    ok = await client.post(f"/clientes/{cliente}/pagamentos", headers=auth_admin, json={
        "forma": "PIX", "valor": "90.00", "client_uuid": str(uuid.uuid4())})
    assert ok.status_code == 201, ok.text


async def test_estorno_de_devolucao_dinheiro_e_vale(client, auth_admin):
    variante = await _peca(client, auth_admin)
    venda = await _vender(client, auth_admin, variante, qtd=2, valor="180.00")
    dev = (await client.post(f"/vendas/{venda['id']}/devolucoes", headers=auth_admin, json={
        "client_uuid": str(uuid.uuid4()), "motivo": "Não serviu",
        "itens": [{"item_id": venda["itens"][0]["id"], "quantidade": 1}]})).json()
    assert await _saldo(client, auth_admin, variante) == 9
    assert (await _dinheiro_do_dia(client, auth_admin))["devolucoes"] == "90.00"

    chave = str(uuid.uuid4())
    r = await client.post(
        f"/vendas/{venda['id']}/devolucoes/{dev['id']}/estorno", headers=auth_admin,
        json={"motivo": "peça era de outra venda", "client_uuid": chave})
    assert r.status_code == 201, r.text
    assert r.json()["estornada_em"]
    assert await _saldo(client, auth_admin, variante) == 8
    assert (await _dinheiro_do_dia(client, auth_admin))["devolucoes"] == "0.00"
    detalhe = (await client.get(f"/vendas/{venda['id']}", headers=auth_admin)).json()
    assert detalhe["itens"][0]["quantidade_devolvida"] == 0
    historico = (await client.get(
        f"/vendas/{venda['id']}/devolucoes", headers=auth_admin)).json()
    assert len(historico) == 1 and historico[0]["estornada_em"]
    tipos = [m["tipo"] for m in (await client.get(
        "/estoque/movimentacoes", headers=auth_admin, params={"size": 100})).json()["items"]]
    assert "DEVOLUCAO" in tipos and "ESTORNO_DEVOLUCAO" in tipos
    replay = await client.post(
        f"/vendas/{venda['id']}/devolucoes/{dev['id']}/estorno", headers=auth_admin,
        json={"motivo": "peça era de outra venda", "client_uuid": chave})
    assert replay.status_code == 200

    # Vale: fiado pago e depois devolvido vira vale; estornar cancela o vale.
    cliente, venda2 = await _cliente_com_fiado(client, auth_admin, variante, nome="Ana")
    await client.post(f"/clientes/{cliente}/pagamentos", headers=auth_admin, json={
        "forma": "DINHEIRO", "valor": "90.00", "client_uuid": str(uuid.uuid4())})
    dev2 = (await client.post(f"/vendas/{venda2['id']}/devolucoes", headers=auth_admin, json={
        "client_uuid": str(uuid.uuid4()), "motivo": "Troca",
        "itens": [{"item_id": venda2["itens"][0]["id"], "quantidade": 1}]})).json()
    codigo = next(p["codigo_vale"] for p in dev2["pagamentos"] if p["codigo_vale"])
    r = await client.post(
        f"/vendas/{venda2['id']}/devolucoes/{dev2['id']}/estorno", headers=auth_admin,
        json={"motivo": "cliente ficou com a peça"})
    assert r.status_code == 201, r.text
    vale = (await client.get(f"/vendas/vales/{codigo}", headers=auth_admin)).json()
    assert vale["saldo"] == "0.00" and vale["cancelado_em"]
    usar = await client.post("/vendas", headers=auth_admin, json={
        "client_uuid": str(uuid.uuid4()),
        "itens": [{"variante_id": variante, "quantidade": 1}],
        "pagamentos": [{"forma": "VALE", "valor": "90.00", "codigo_vale": codigo}]})
    assert usar.status_code == 409


async def test_contagem_cega_nao_entrega_esperado(client, auth_admin):
    variante = await _peca(client, auth_admin)
    await client.post("/caixa/turnos", headers=auth_admin, json={"fundo": "100.00"})
    await _vender(client, auth_admin, variante)
    r = await client.get("/caixa/contagem", headers=auth_admin)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["formas"] == ["DINHEIRO", "PIX", "DEBITO", "CREDITO"]
    assert corpo["estado_abertura"] == "TURNO_ABERTO" and corpo["turno_id"]
    texto = r.text.lower()
    for proibido in ("esperado", "190", "fundo", "vendas", "contado"):
        assert proibido not in texto, corpo


async def test_corridas_mesma_chave_e_refechamento(client, auth_admin):
    variante = await _peca(client, auth_admin)
    ajuste = {"client_uuid": str(uuid.uuid4()), "variante_id": variante,
              "quantidade": -2, "motivo": "quebra"}
    a, b = await asyncio.gather(
        client.post("/estoque/ajustes", headers=auth_admin, json=ajuste),
        client.post("/estoque/ajustes", headers=auth_admin, json=ajuste),
    )
    assert sorted([a.status_code, b.status_code]) == [200, 201], (a.text, b.text)
    assert await _saldo(client, auth_admin, variante) == 8

    turno = {"fundo": "50.00", "client_uuid": str(uuid.uuid4())}
    a, b = await asyncio.gather(
        client.post("/caixa/turnos", headers=auth_admin, json=turno),
        client.post("/caixa/turnos", headers=auth_admin, json=turno),
    )
    assert sorted([a.status_code, b.status_code]) == [200, 201], (a.text, b.text)
    assert a.json()["id"] == b.json()["id"]

    def fechar(valor):
        return client.post("/caixa/fechamentos", headers=auth_admin, json={
            "data": _hoje().isoformat(), "observacao": "conferido em corrida",
            "contagens": [{"forma": "DINHEIRO", "valor_contado": valor}]})

    primeiro = await fechar("50.00")
    assert primeiro.status_code == 201, primeiro.text
    a, b = await asyncio.gather(fechar("49.00"), fechar("48.00"))
    assert [a.status_code, b.status_code] == [201, 201], (a.text, b.text)
    assert sorted([a.json()["revisao"], b.json()["revisao"]]) == [2, 3]
    revisoes = (await client.get(
        f"/caixa/fechamentos/{primeiro.json()['id']}/revisoes",
        headers=auth_admin)).json()
    assert revisoes["total"] == 3


async def test_produto_com_entrada_vendedora_e_corrida(client, auth_admin, auth_vendedor):
    categoria = (await _categoria(client, auth_admin)).json()["id"]
    pedido = {
        "client_uuid": str(uuid.uuid4()), "categoria_id": categoria, "nome": "Saia",
        "variantes": [{"tamanho": "M", "cor": "Verde", "preco_venda": "80.00",
                       "quantidade": 4}],
    }
    # Quem vê dinheiro não cadastra sem custo; a vendedora cadastra sem mandá-lo.
    sem_custo = await client.post("/produtos/com-entrada", headers=auth_admin, json=pedido)
    assert sem_custo.status_code == 422, sem_custo.text
    a, b = await asyncio.gather(
        client.post("/produtos/com-entrada", headers=auth_vendedor, json=pedido),
        client.post("/produtos/com-entrada", headers=auth_vendedor, json=pedido),
    )
    assert sorted([a.status_code, b.status_code]) == [200, 201], (a.text, b.text)
    assert a.json()["entrada_id"] == b.json()["entrada_id"]
    assert a.json()["produto"]["saldo_total"] == 4
    assert "preco_custo" not in a.json()["produto"]["variantes"][0]


async def test_fila_fiscal_estado_invalido_e_auditoria_do_limite(client, auth_admin):
    r = await client.get("/fiscal/fila", headers=auth_admin, params={"estado": "QUALQUER"})
    assert r.status_code == 422
    cliente = (await client.post("/clientes", headers=auth_admin, json={
        "nome": "Lia", "limite": "100.00"})).json()
    await client.patch(f"/clientes/{cliente['id']}", headers=auth_admin,
                       json={"limite": "250.00", "telefone": "11999998888"})
    diario = (await client.get("/auditoria", headers=auth_admin,
                               params={"acao": "CLIENTE_EDITADO"})).json()
    alteracoes = diario["items"][0]["alteracoes"]
    assert alteracoes == {"credit_limit": {"antes": "100.00", "depois": "250.00"}}
    assert "11999998888" not in str(diario)
