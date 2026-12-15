"""Integração das frentes da auditoria: contratos que as telas presumem.

Custo desconhecido sai null (não 0.00 com bandeira), fiado vencido/sem
vencimento com alocação declarada, vale cancelado nomeado e produto+entrada
da vendedora sem custo inventado.
"""

import uuid
from datetime import timedelta

from sqlalchemy import update
from test_dinheiro_honesto import _cliente, _peca, _venda

from app.core.datas import hoje_na_loja
from app.modules.vendas.models import Sale


async def test_custo_desconhecido_sai_nulo_em_toda_saida(client, auth_admin, auth_vendedor):
    categoria = (await client.post(
        "/categorias", headers=auth_admin, json={"nome": "Integracao Custo"})).json()
    # Rota atômica pela vendedora: sem custo, e o custo NÃO nasce zero.
    r = await client.post("/produtos/com-entrada", headers=auth_vendedor, json={
        "client_uuid": str(uuid.uuid4()), "categoria_id": categoria["id"],
        "nome": "Peca Atomica",
        "variantes": [{"tamanho": "U", "cor": "Unica", "preco_venda": "80.00",
                       "quantidade": 3}]})
    assert r.status_code == 201, r.text
    produto = r.json()["produto"]
    ficha = (await client.get(f"/produtos/{produto['id']}", headers=auth_admin)).json()
    assert ficha["variantes"][0]["preco_custo"] is None
    assert ficha["variantes"][0]["custo_conhecido"] is False
    venda = (await client.post(
        "/vendas", headers=auth_admin,
        json=_venda(ficha["variantes"][0]["id"], "80.00"))).json()
    detalhe = (await client.get(f"/vendas/{venda['id']}", headers=auth_admin)).json()
    assert detalhe["itens"][0]["custo_unitario"] is None
    assert detalhe["lucro_bruto"] is None


async def test_fiado_vencido_sem_vencimento_e_proximo(client, auth_admin, session):
    variante = await _peca(client, auth_admin)
    cliente = await _cliente(client, auth_admin, limite="1000.00")
    hoje = hoje_na_loja()
    # Legado sem data (100), vencida (100) e futura (100); paga 150:
    # abate o legado inteiro e metade da vencida.
    vendas = []
    for vencimento in (hoje + timedelta(days=30), hoje - timedelta(days=5),
                       hoje + timedelta(days=20)):
        r = await client.post("/vendas", headers=auth_admin, json=_venda(
            variante, "100.00", "FIADO", cliente_id=cliente["id"],
            vencimento_fiado=vencimento.isoformat()))
        assert r.status_code == 201, r.text
        vendas.append(r.json())
    await session.execute(
        update(Sale).where(Sale.id == vendas[0]["id"]).values(vencimento_fiado=None))
    await session.commit()
    pagina = (await client.get("/clientes?somente_devendo=true", headers=auth_admin)).json()
    assert pagina["sem_vencimento_total"] == "100.00"
    assert pagina["vencido_total"] == "100.00"
    r = await client.post(f"/clientes/{cliente['id']}/pagamentos", headers=auth_admin,
                          json={"forma": "DINHEIRO", "valor": "150.00",
                                "client_uuid": str(uuid.uuid4())})
    assert r.status_code == 201, r.text
    pagina = (await client.get("/clientes?somente_devendo=true", headers=auth_admin)).json()
    assert pagina["a_receber_total"] == "150.00"
    assert pagina["sem_vencimento_total"] == "0.00"
    assert pagina["vencido_total"] == "50.00"
    assert pagina["items"][0]["proximo_vencimento"] == (
        hoje - timedelta(days=5)).isoformat()


async def test_vale_de_devolucao_estornada_e_cancelado(client, auth_admin):
    variante = await _peca(client, auth_admin)
    cliente = await _cliente(client, auth_admin, limite="500.00")
    venda = (await client.post("/vendas", headers=auth_admin, json=_venda(
        variante, "100.00", "FIADO", cliente_id=cliente["id"],
        vencimento_fiado=(hoje_na_loja() + timedelta(days=30)).isoformat()))).json()
    await client.post(f"/clientes/{cliente['id']}/pagamentos", headers=auth_admin,
                      json={"forma": "DINHEIRO", "valor": "100.00",
                            "client_uuid": str(uuid.uuid4())})
    dev = (await client.post(f"/vendas/{venda['id']}/devolucoes", headers=auth_admin,
                             json={"client_uuid": str(uuid.uuid4()), "motivo": "Troca",
                                   "itens": [{"item_id": venda["itens"][0]["id"],
                                              "quantidade": 1}]})).json()
    codigo = next(p["codigo_vale"] for p in dev["pagamentos"] if p["codigo_vale"])
    r = await client.post(
        f"/vendas/{venda['id']}/devolucoes/{dev['id']}/estorno", headers=auth_admin,
        json={"motivo": "cliente ficou com a peca"})
    assert r.status_code == 201, r.text
    vale = (await client.post("/vendas/vales/consulta", headers=auth_admin,
                              json={"codigo": codigo})).json()
    assert vale["estado"] == "CANCELADO" and vale["saldo"] == "0.00"
    usar = await client.post("/vendas", headers=auth_admin, json={
        "client_uuid": str(uuid.uuid4()),
        "itens": [{"variante_id": variante, "quantidade": 1}],
        "pagamentos": [{"forma": "VALE", "valor": "100.00", "codigo_vale": codigo}]})
    assert usar.status_code == 409
    assert usar.json()["code"] == "VALE_CANCELADO"
