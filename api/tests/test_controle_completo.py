"""Fase 5: o caso que falhava e o caminho válido, lado a lado."""

import uuid
from datetime import UTC, datetime

from conftest import criar_produto

from app.core.config import settings


def _hoje():
    return datetime.now(UTC).astimezone(settings.tz_loja).date()


async def _categoria(client, auth, nome="Roupas", **extra):
    r = await client.post("/categorias", headers=auth, json={"nome": nome, **extra})
    assert r.status_code in (200, 201), r.text
    return r


async def _peca(client, auth, estoque=10, preco="90.00", nome="Camiseta"):
    categoria = (await _categoria(client, auth, f"Cat {nome}")).json()["id"]
    produto = await criar_produto(client, auth, {
        "categoria_id": categoria, "nome": nome,
        "variantes": [{"tamanho": "M", "cor": "Preta", "preco_custo": "30.00",
                       "preco_venda": preco, "estoque_inicial": estoque}],
    })
    return produto["variantes"][0]["id"]


async def _saldo(client, auth, variante):
    resp = await client.get("/estoque/saldos", headers=auth, params={"size": 100})
    itens = resp.json()["items"]
    return next(i["saldo"] for i in itens if i["variante_id"] == variante)


async def _vender(client, auth, variante, qtd=1, valor="90.00"):
    r = await client.post("/vendas", headers=auth, json={
        "client_uuid": str(uuid.uuid4()),
        "itens": [{"variante_id": variante, "quantidade": qtd}],
        "pagamentos": [{"forma": "DINHEIRO", "valor": valor}],
    })
    assert r.status_code == 201, r.text
    return r.json()


async def test_inventario_com_saldo_mudado_recusa_nomeado_sem_ressuscitar(client, auth_admin):
    variante = await _peca(client, auth_admin)
    await _vender(client, auth_admin, variante)  # a tela viu 10; agora são 9
    r = await client.post("/estoque/inventarios", headers=auth_admin, json={
        "contagens": [{"variante_id": variante, "quantidade_contada": 10,
                       "saldo_esperado": 10}]})
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "CONFLITO_INVENTARIO"
    assert r.json()["detail"]["conflitos"] == [{
        "variante_id": variante, "saldo_esperado": 10,
        "saldo_atual": 9, "quantidade_contada": 10}]
    assert await _saldo(client, auth_admin, variante) == 9
    ok = await client.post("/estoque/inventarios", headers=auth_admin, json={
        "contagens": [{"variante_id": variante, "quantidade_contada": 8,
                       "saldo_esperado": 9}]})
    assert ok.status_code == 201, ok.text
    assert await _saldo(client, auth_admin, variante) == 8
    # App velho, sem saldo_esperado, continua funcionando.
    velho = await client.post("/estoque/inventarios", headers=auth_admin, json={
        "contagens": [{"variante_id": variante, "quantidade_contada": 8}]})
    assert velho.status_code == 201


async def test_idempotencia_ajuste_categoria_produto_e_despesa(client, auth_admin):
    variante = await _peca(client, auth_admin)
    corpo = {"client_uuid": str(uuid.uuid4()), "variante_id": variante,
             "quantidade": -2, "motivo": "peça com defeito"}
    a = await client.post("/estoque/ajustes", headers=auth_admin, json=corpo)
    b = await client.post("/estoque/ajustes", headers=auth_admin, json=corpo)
    assert (a.status_code, b.status_code) == (201, 200)
    assert a.json()["id"] == b.json()["id"]
    assert await _saldo(client, auth_admin, variante) == 8
    conflito = await client.post("/estoque/ajustes", headers=auth_admin,
                                 json={**corpo, "quantidade": -1})
    assert conflito.status_code == 409

    chave = str(uuid.uuid4())
    c1 = await _categoria(client, auth_admin, "Calçados", client_uuid=chave)
    c2 = await _categoria(client, auth_admin, "Calçados", client_uuid=chave)
    assert (c1.status_code, c2.status_code) == (201, 200)
    assert c1.json()["id"] == c2.json()["id"]

    pedido = {"client_uuid": str(uuid.uuid4()), "categoria_id": c1.json()["id"],
              "nome": "Tênis", "variantes": [{"tamanho": "40", "cor": "Branco",
              "preco_custo": "80.00", "preco_venda": "199.90"}]}
    p1 = await client.post("/produtos", headers=auth_admin, json=pedido)
    p2 = await client.post("/produtos", headers=auth_admin, json=pedido)
    assert (p1.status_code, p2.status_code) == (201, 200), p2.text
    assert p1.json()["id"] == p2.json()["id"]

    cat = (await client.post("/despesas/categorias", headers=auth_admin,
                             json={"nome": "Loja", "client_uuid": str(uuid.uuid4())})).json()
    despesa = {"client_uuid": str(uuid.uuid4()), "categoria_id": cat["id"],
               "descricao": "Material de limpeza", "valor": "25.00",
               "data": _hoje().isoformat(), "pago_em_dinheiro": False}
    d1 = await client.post("/despesas", headers=auth_admin, json=despesa)
    d2 = await client.post("/despesas", headers=auth_admin, json=despesa)
    assert (d1.status_code, d2.status_code) == (201, 200)
    assert d1.json()["id"] == d2.json()["id"]
    assert (await client.get("/despesas", headers=auth_admin)).json()["total"] == 1


async def test_produto_com_entrada_atomico_e_replay(client, auth_admin):
    categoria = (await _categoria(client, auth_admin)).json()["id"]
    pedido = {
        "client_uuid": str(uuid.uuid4()), "categoria_id": categoria, "nome": "Vestido",
        "fornecedor": "Confecção X", "custo_unitario": "40.00",
        "variantes": [
            {"tamanho": "P", "cor": "Azul", "preco_venda": "120.00", "quantidade": 3},
            {"tamanho": "M", "cor": "Azul", "preco_venda": "120.00", "quantidade": 2},
        ],
    }
    r = await client.post("/produtos/com-entrada", headers=auth_admin, json=pedido)
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert corpo["total_pecas"] == 5
    assert corpo["produto"]["saldo_total"] == 5
    assert [v["preco_custo"] for v in corpo["produto"]["variantes"]] == ["40.00", "40.00"]
    replay = await client.post("/produtos/com-entrada", headers=auth_admin, json=pedido)
    assert replay.status_code == 200, replay.text
    assert replay.json()["entrada_id"] == corpo["entrada_id"]
    assert replay.json()["produto"]["saldo_total"] == 5

    codigo = corpo["produto"]["variantes"][0]["codigo_barras"]
    falho = await client.post("/produtos/com-entrada", headers=auth_admin, json={
        **pedido, "client_uuid": str(uuid.uuid4()), "nome": "Não nasce",
        "variantes": [{"tamanho": "P", "cor": "Azul", "codigo_barras": codigo,
                       "preco_venda": "10.00", "quantidade": 1}]})
    assert falho.status_code == 409
    busca = (await client.get("/produtos", headers=auth_admin,
                              params={"q": "Não nasce"})).json()
    assert busca["total"] == 0, "falha na entrada/grade não deixa produto pela metade"


async def test_caixa_por_turno_despesa_diferenca_e_revisao(client, auth_admin):
    variante = await _peca(client, auth_admin)
    turno = await client.post("/caixa/turnos", headers=auth_admin, json={
        "fundo": "100.00", "client_uuid": str(uuid.uuid4())})
    assert turno.status_code == 201, turno.text
    turno_id = turno.json()["id"]
    outro = await client.post("/caixa/turnos", headers=auth_admin, json={"fundo": "1.00"})
    assert outro.status_code == 409
    await _vender(client, auth_admin, variante)
    for tipo, valor in (("SANGRIA", "30.00"), ("SUPRIMENTO", "10.00")):
        r = await client.post(f"/caixa/turnos/{turno_id}/movimentos", headers=auth_admin,
                              json={"tipo": tipo, "valor": valor, "motivo": "movimento do dia",
                                    "client_uuid": str(uuid.uuid4())})
        assert r.status_code == 201, r.text
    cat = (await client.post("/despesas/categorias", headers=auth_admin,
                             json={"nome": "Gaveta"})).json()
    await client.post("/despesas", headers=auth_admin, json={
        "categoria_id": cat["id"], "descricao": "Táxi", "valor": "5.00",
        "data": _hoje().isoformat(), "pago_em_dinheiro": True})
    lido = (await client.get(f"/caixa/turnos/{turno_id}", headers=auth_admin)).json()
    assert lido["esperado_dinheiro"] == "165.00"  # 100+90-30+10-5
    dia = (await client.get("/caixa/dia", headers=auth_admin)).json()
    assert dia["estado_abertura"] == "TURNO_ABERTO"
    dinheiro = next(l for l in dia["linhas"] if l["forma"] == "DINHEIRO")
    assert dinheiro["esperado"] == "165.00"
    assert dinheiro["despesas_em_dinheiro"] == "5.00"

    sem_obs = await client.post("/caixa/fechamentos", headers=auth_admin, json={
        "data": _hoje().isoformat(),
        "contagens": [{"forma": "DINHEIRO", "valor_contado": "160.00"}]})
    assert sem_obs.status_code == 422
    primeiro = await client.post("/caixa/fechamentos", headers=auth_admin, json={
        "data": _hoje().isoformat(), "observacao": "faltaram cinco",
        "contagens": [{"forma": "DINHEIRO", "valor_contado": "160.00"}]})
    assert primeiro.status_code == 201, primeiro.text
    segundo = await client.post("/caixa/fechamentos", headers=auth_admin, json={
        "data": _hoje().isoformat(),
        "contagens": [{"forma": "DINHEIRO", "valor_contado": "165.00"}]})
    assert segundo.status_code == 201, segundo.text
    assert segundo.json()["revisao"] == 2
    revisoes = (await client.get(
        f"/caixa/fechamentos/{segundo.json()['id']}/revisoes", headers=auth_admin)).json()
    assert revisoes["total"] == 2
    assert revisoes["items"][0]["total_contado"] == "160.00"
    assert revisoes["items"][0]["observacao"] == "faltaram cinco"
    assert revisoes["items"][1]["total_contado"] == "165.00"


async def test_loja_sem_abertura_nao_trava_e_diz_o_estado(client, auth_admin):
    dia = (await client.get("/caixa/dia", headers=auth_admin)).json()
    assert dia["estado_abertura"] == "SEM_ABERTURA" and dia["turno_id"] is None
    r = await client.post("/caixa/fechamentos", headers=auth_admin, json={
        "data": _hoje().isoformat(),
        "contagens": [{"forma": "DINHEIRO", "valor_contado": "0.00"}]})
    assert r.status_code == 201, r.text


async def test_estorno_de_entrada_recusa_negativo_e_preserva_original(client, auth_admin):
    variante = await _peca(client, auth_admin, estoque=0)
    entrada = (await client.post("/estoque/entradas", headers=auth_admin, json={
        "client_uuid": str(uuid.uuid4()), "fornecedor": "X",
        "itens": [{"variante_id": variante, "quantidade": 5}]})).json()
    await _vender(client, auth_admin, variante)
    recusado = await client.post(f"/estoque/entradas/{entrada['id']}/estorno",
                                 headers=auth_admin, json={"motivo": "nota errada"})
    assert recusado.status_code == 409, recusado.text
    assert recusado.json()["detail"]["itens"][0]["saldo_atual"] == 4
    assert await _saldo(client, auth_admin, variante) == 4
    await client.post("/estoque/ajustes", headers=auth_admin, json={
        "variante_id": variante, "quantidade": 1, "motivo": "peça achada"})
    chave = str(uuid.uuid4())
    ok = await client.post(f"/estoque/entradas/{entrada['id']}/estorno", headers=auth_admin,
                           json={"motivo": "nota errada", "client_uuid": chave})
    assert ok.status_code == 201, ok.text
    assert ok.json()["total_pecas"] == 5
    assert ok.json()["itens"][0]["tipo"] == "ESTORNO_ENTRADA"
    replay = await client.post(f"/estoque/entradas/{entrada['id']}/estorno",
                               headers=auth_admin,
                               json={"motivo": "nota errada", "client_uuid": chave})
    assert replay.status_code == 200
    tipos = [m["tipo"] for m in (await client.get(
        "/estoque/movimentacoes", headers=auth_admin, params={"size": 100})).json()["items"]]
    assert "ENTRADA" in tipos and "ESTORNO_ENTRADA" in tipos


async def test_fiscal_venda_devolvida_vira_pendencia_e_fila_persiste(client, auth_admin):
    variante = await _peca(client, auth_admin)
    venda = await _vender(client, auth_admin, variante, qtd=2, valor="180.00")
    dev = await client.post(f"/vendas/{venda['id']}/devolucoes", headers=auth_admin, json={
        "client_uuid": str(uuid.uuid4()), "motivo": "Não serviu",
        "itens": [{"item_id": venda["itens"][0]["id"], "quantidade": 1}]})
    assert dev.status_code == 201, dev.text
    r = await client.post(f"/vendas/{venda['id']}/nfce", headers=auth_admin)
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "VENDA_COM_DEVOLUCAO"
    situacao = (await client.get(f"/vendas/{venda['id']}/nfce", headers=auth_admin)).json()
    assert situacao["nota"] is None
    assert situacao["fila"][0]["tipo"] == "DEVOLUCAO"
    assert situacao["fila"][0]["estado"] == "PENDENCIA"
    assert "PENDENCIA_FISCAL_DEVOLUCAO" in situacao["fila"][0]["erro_original"]

    normal = await _vender(client, auth_admin, variante)
    desligado = await client.post(f"/vendas/{normal['id']}/nfce", headers=auth_admin)
    assert desligado.status_code == 409  # emissor desligado no teste
    fila = (await client.get("/fiscal/fila", headers=auth_admin)).json()
    linha = next(l for l in fila["items"] if l["venda_id"] == normal["id"])
    assert linha["estado"] == "PENDENTE" and linha["tentativas"] == 1
    assert linha["erro_original"]


async def test_auditoria_antes_depois_sem_segredo(client, auth_admin):
    variante = await _peca(client, auth_admin)
    r = await client.patch(f"/variantes/{variante}", headers=auth_admin,
                           json={"preco_venda": "99.00"})
    assert r.status_code == 200, r.text
    diario = (await client.get("/auditoria", headers=auth_admin,
                               params={"acao": "PECA_EDITADA"})).json()
    alteracoes = diario["items"][0]["alteracoes"]
    assert alteracoes == {"sale_price": {"antes": "90.00", "depois": "99.00"}}
    assert "password" not in str(diario) and "token" not in str(alteracoes)


def test_xff_so_de_proxy_confiavel(monkeypatch):
    from starlette.requests import Request

    from app.modules.auditoria.middleware import _ip

    def pedido(par):
        return Request({"type": "http", "client": (par, 1234),
                        "headers": [(b"x-forwarded-for", b"203.0.113.9, 10.0.0.1")]})

    # Integração: a régua é app/core/limite.py, lida das settings (não do env cru).
    from app.core import limite as modulo_limite

    monkeypatch.setattr(modulo_limite.settings, "confiar_no_proxy_da_pilha", False)
    monkeypatch.setattr(modulo_limite.settings, "proxies_confiaveis", [])
    assert _ip(pedido("198.51.100.2")) == "198.51.100.2"
    monkeypatch.setattr(modulo_limite.settings, "proxies_confiaveis", ["10.0.0.0/8"])
    assert _ip(pedido("198.51.100.2")) == "198.51.100.2"
    assert _ip(pedido("10.0.0.5")) == "203.0.113.9"
