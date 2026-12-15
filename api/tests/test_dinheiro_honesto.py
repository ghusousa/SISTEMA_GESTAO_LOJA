"""Dinheiro interno e número honesto (auditoria de 14/12/2026, frente API-1).

Os defeitos que estes testes guardam: vendedora dando quase 100% de desconto, vale
sequencial enumerável, limite de fiado que só pintava aviso, crediário somando a
página, resultado sem comissão/perdas e custo/taxa desconhecidos virando zero.
Cada trava vem com o caminho válido ao lado.
"""

import asyncio
import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from conftest import criar_produto
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.core.datas import hoje_na_loja
from app.main import app
from app.modules.usuarios.models import User
from app.modules.vendas.models import Voucher

SENHA = "senha1234"
GERENTE = {"email": "carla@loja.com", "senha": SENHA, "motivo": "cliente antiga, combinado"}
DONO = {"email": "admin@loja.com", "senha": SENHA, "motivo": "decisão do dono"}


async def _peca(client, auth, preco="100.00", custo="40.00", estoque=30, nome=None):
    nome = nome or f"Peca {uuid.uuid4().hex[:8]}"
    categoria = (
        await client.post("/categorias", headers=auth, json={"nome": f"Cat {nome}"})
    ).json()
    variante = {
        "tamanho": "U",
        "cor": "Unica",
        "preco_venda": preco,
        "estoque_inicial": estoque,
    }
    if custo is not None:
        variante["preco_custo"] = custo
    produto = await criar_produto(
        client,
        auth,
        {"categoria_id": categoria["id"], "nome": nome, "variantes": [variante]},
    )
    return produto["variantes"][0]["id"]


async def _cliente(client, auth, nome=None, limite=None):
    dados = {"nome": nome or f"Cliente {uuid.uuid4().hex[:8]}"}
    if limite is not None:
        dados["limite"] = limite
    resposta = await client.post("/clientes", headers=auth, json=dados)
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def _venda(variante, valor, forma="DINHEIRO", quantidade=1, **mais):
    return {
        "client_uuid": str(uuid.uuid4()),
        "itens": [{"variante_id": variante, "quantidade": quantidade}],
        "pagamentos": [{"forma": forma, "valor": valor}],
        **mais,
    }


def _periodo():
    hoje = hoje_na_loja().isoformat()
    return f"inicio={hoje}&fim={hoje}"


async def _um_vale(client, auth_admin, valor="100.00"):
    cliente = await _cliente(client, auth_admin)
    variante = await _peca(client, auth_admin, preco=valor)
    venda = (
        await client.post(
            "/vendas",
            headers=auth_admin,
            json=_venda(
                variante, valor, "FIADO",
                cliente_id=cliente["id"], vencimento_fiado="2027-01-31",
            ),
        )
    ).json()
    await client.post(
        f"/clientes/{cliente['id']}/pagamentos",
        headers=auth_admin,
        json={"forma": "DINHEIRO", "valor": valor, "client_uuid": str(uuid.uuid4())},
    )
    devolucao = (
        await client.post(
            f"/vendas/{venda['id']}/devolucoes",
            headers=auth_admin,
            json={
                "client_uuid": str(uuid.uuid4()),
                "itens": [{"item_id": venda["itens"][0]["id"], "quantidade": 1}],
            },
        )
    ).json()
    codigo = next(p["codigo_vale"] for p in devolucao["pagamentos"] if p.get("codigo_vale"))
    return codigo, cliente


# ---------------------------------------------------------------- configuração


async def test_tetos_e_validade_so_para_logado_e_editaveis_pelo_dono(
    client, auth_admin, auth_vendedor
):
    publica = (await client.get("/configuracao")).json()
    assert "desconto_teto_vendedora" not in publica
    assert "vale_validade_dias" not in publica

    logada = (await client.get("/configuracao/completa", headers=auth_vendedor)).json()
    assert logada["desconto_teto_vendedora"] == "5.00"
    assert logada["desconto_teto_supervisora"] == "10.00"
    assert logada["desconto_teto_gerente"] == "20.00"
    assert logada["vale_validade_dias"] == 90

    mudada = await client.patch(
        "/configuracao",
        headers=auth_admin,
        json={"desconto_teto_vendedora": "7.50", "vale_validade_dias": 30},
    )
    assert mudada.status_code == 200, mudada.text
    assert mudada.json()["desconto_teto_vendedora"] == "7.50"
    assert mudada.json()["vale_validade_dias"] == 30
    assert (
        await client.patch(
            "/configuracao", headers=auth_vendedor, json={"vale_validade_dias": 1}
        )
    ).status_code == 403
    assert (
        await client.patch(
            "/configuracao", headers=auth_admin, json={"desconto_teto_gerente": "101"}
        )
    ).status_code == 422


# ------------------------------------------------------------------- desconto


async def test_desconto_no_teto_passa_e_acima_exige_aprovacao(
    client, auth_admin, auth_vendedor, auth_gerente
):
    variante = await _peca(client, auth_admin)

    no_teto = await client.post(
        "/vendas", headers=auth_vendedor,
        json=_venda(variante, "95.00", desconto="5.00"),
    )
    assert no_teto.status_code == 201, no_teto.text

    # Contorno direto na API: quase 100% sem aprovação não passa.
    contorno = await client.post(
        "/vendas", headers=auth_vendedor,
        json=_venda(variante, "1.00", desconto="99.00"),
    )
    assert contorno.status_code == 403, contorno.text
    assert contorno.json()["code"] == "APROVACAO_NECESSARIA"
    assert contorno.json()["detail"]["motivos"] == ["DESCONTO"]
    assert contorno.json()["detail"]["teto_percentual"] == "5.00"

    pedido = _venda(variante, "85.00", desconto="15.00", aprovacao=GERENTE)
    aprovada = await client.post("/vendas", headers=auth_vendedor, json=pedido)
    assert aprovada.status_code == 201, aprovada.text

    detalhe = (
        await client.get(f"/vendas/{aprovada.json()['id']}", headers=auth_admin)
    ).json()
    assert detalhe["motivo_desconto"] == GERENTE["motivo"]
    assert detalhe["aprovado_por"] == "Carla Gerente"
    assert detalhe["aprovado_por_id"]

    # Reenvio da mesma venda não pede senha de novo.
    reenvio = dict(pedido)
    del reenvio["aprovacao"]
    de_novo = await client.post("/vendas", headers=auth_vendedor, json=reenvio)
    assert de_novo.status_code == 200, de_novo.text
    assert de_novo.json()["id"] == aprovada.json()["id"]

    # Gerente não cobre 30% (teto 20); o dono cobre.
    acima = await client.post(
        "/vendas", headers=auth_vendedor,
        json=_venda(variante, "70.00", desconto="30.00", aprovacao=GERENTE),
    )
    assert acima.status_code == 422
    assert acima.json()["code"] == "APROVACAO_INVALIDA"
    com_dono = await client.post(
        "/vendas", headers=auth_vendedor,
        json=_venda(variante, "70.00", desconto="30.00", aprovacao=DONO),
    )
    assert com_dono.status_code == 201, com_dono.text

    # Dono vendendo não tem teto operacional.
    do_dono = await client.post(
        "/vendas", headers=auth_admin, json=_venda(variante, "10.00", desconto="90.00")
    )
    assert do_dono.status_code == 201, do_dono.text


async def test_senha_da_aprovacao_tem_a_trava_do_login(
    client, auth_admin, auth_vendedor, auth_gerente
):
    variante = await _peca(client, auth_admin)
    errada = {"email": "carla@loja.com", "senha": "errada-errada", "motivo": "tentativa"}
    for _ in range(10):
        resposta = await client.post(
            "/vendas", headers=auth_vendedor,
            json=_venda(variante, "85.00", desconto="15.00", aprovacao=errada),
        )
        assert resposta.status_code == 422, resposta.text
    travada = await client.post(
        "/vendas", headers=auth_vendedor,
        json=_venda(variante, "85.00", desconto="15.00", aprovacao=GERENTE),
    )
    assert travada.status_code == 429, travada.text


async def test_relatorio_de_descontos(client, auth_admin, auth_vendedor, auth_gerente):
    variante = await _peca(client, auth_admin)
    await client.post(
        "/vendas", headers=auth_vendedor,
        json=_venda(variante, "85.00", desconto="15.00", aprovacao=GERENTE),
    )
    await client.post(
        "/vendas", headers=auth_vendedor, json=_venda(variante, "95.00", desconto="5.00")
    )
    assert (
        await client.get(f"/relatorios/descontos?{_periodo()}", headers=auth_vendedor)
    ).status_code == 403
    relatorio = (
        await client.get(f"/relatorios/descontos?{_periodo()}&size=1", headers=auth_admin)
    ).json()
    assert relatorio["total"] == 2
    assert relatorio["desconto_total"] == "20.00"
    assert relatorio["por_vendedora"][0]["vendedora"] == "Ana Vendedora"
    assert relatorio["por_vendedora"][0]["desconto_total"] == "20.00"
    todas = (
        await client.get(f"/relatorios/descontos?{_periodo()}", headers=auth_admin)
    ).json()
    aprovada = next(l for l in todas["items"] if l["desconto"] == "15.00")
    assert aprovada["desconto_percentual"] == "15.00"
    assert aprovada["motivo"] == GERENTE["motivo"]
    assert aprovada["aprovado_por"] == "Carla Gerente"


# ----------------------------------------------------------------------- vale


async def test_vale_novo_aleatorio_com_validade_e_dono(client, auth_admin, auth_vendedor):
    codigo, cliente = await _um_vale(client, auth_admin)
    outro, _ = await _um_vale(client, auth_admin)
    assert re.fullmatch(r"[0-9A-Z]{4}(-[0-9A-Z]{4}){3}", codigo), codigo
    assert not re.fullmatch(r"V\d{6}", codigo)
    assert codigo != outro

    consulta = await client.post(
        "/vendas/vales/consulta", headers=auth_vendedor, json={"codigo": codigo.lower()}
    )
    assert consulta.status_code == 200, consulta.text
    vale = consulta.json()
    assert vale["legado"] is False
    assert vale["estado"] == "DISPONIVEL"
    assert vale["cliente_id"] == cliente["id"]
    vence = datetime.fromisoformat(vale["vence_em"])
    assert timedelta(days=89) < vence - datetime.now(UTC) <= timedelta(days=90)


async def test_vale_legado_vale_vencido_e_reuso(client, auth_admin, session):
    variante = await _peca(client, auth_admin)
    session.add(Voucher(code="V000123", value=Decimal("100.00"), legado=True))
    session.add(
        Voucher(
            code="V000124", value=Decimal("100.00"), legado=True,
            expires_at=datetime.now(UTC) - timedelta(days=1),
        )
    )
    await session.commit()

    legado = (
        await client.post(
            "/vendas/vales/consulta", headers=auth_admin, json={"codigo": "V000123"}
        )
    ).json()
    assert legado["legado"] is True and legado["estado"] == "DISPONIVEL"

    vencido = await client.post(
        "/vendas",
        headers=auth_admin,
        json=_venda(
            variante, "100.00", "VALE",
            pagamentos=[{"forma": "VALE", "valor": "100.00", "codigo_vale": "V000124"}],
        ),
    )
    assert vencido.status_code == 409 and vencido.json()["code"] == "VALE_VENCIDO"

    pedido = _venda(variante, "100.00")
    pedido["pagamentos"] = [{"forma": "VALE", "valor": "100.00", "codigo_vale": "V000123"}]
    assert (await client.post("/vendas", headers=auth_admin, json=pedido)).status_code == 201
    reuso_pedido = _venda(variante, "100.00")
    reuso_pedido["pagamentos"] = [
        {"forma": "VALE", "valor": "100.00", "codigo_vale": "V000123"}
    ]
    reuso = await client.post("/vendas", headers=auth_admin, json=reuso_pedido)
    assert reuso.status_code == 409 and reuso.json()["code"] == "VALE_SEM_SALDO"


async def test_consulta_de_vale_tem_teto_de_tentativas(client, auth_vendedor):
    for i in range(10):
        resposta = await client.post(
            "/vendas/vales/consulta", headers=auth_vendedor,
            json={"codigo": f"V{i:06d}"},
        )
        assert resposta.status_code == 404, resposta.text
    travada = await client.post(
        "/vendas/vales/consulta", headers=auth_vendedor, json={"codigo": "V000999"}
    )
    assert travada.status_code == 429, travada.text
    # A rota antiga tem a mesma tranca.
    antiga = await client.get("/vendas/vales/V000999", headers=auth_vendedor)
    assert antiga.status_code == 429


# ---------------------------------------------------------------------- fiado


async def test_fiado_da_vendedora_dentro_e_fora_da_regua(
    client, auth_admin, auth_vendedor, auth_gerente
):
    variante = await _peca(client, auth_admin, preco="80.00")
    cliente = await _cliente(client, auth_admin, limite="100.00")

    sem_vencimento = await client.post(
        "/vendas", headers=auth_vendedor,
        json=_venda(variante, "80.00", "FIADO", cliente_id=cliente["id"]),
    )
    assert sem_vencimento.status_code == 422

    dentro = await client.post(
        "/vendas", headers=auth_vendedor,
        json=_venda(
            variante, "80.00", "FIADO",
            cliente_id=cliente["id"], vencimento_fiado="2027-01-31",
        ),
    )
    assert dentro.status_code == 201, dentro.text
    assert dentro.json()["vencimento_fiado"] == "2027-01-31"

    fora = await client.post(
        "/vendas", headers=auth_vendedor,
        json=_venda(
            variante, "80.00", "FIADO",
            cliente_id=cliente["id"], vencimento_fiado="2027-01-31",
        ),
    )
    assert fora.status_code == 403, fora.text
    assert fora.json()["code"] == "APROVACAO_NECESSARIA"
    assert fora.json()["detail"]["motivos"] == ["FIADO"]
    # Saldo e limite da cliente não vazam para quem não gere o crediário.
    texto = fora.text
    assert "100.00" not in texto and "80.00" not in texto

    aprovada = await client.post(
        "/vendas", headers=auth_vendedor,
        json=_venda(
            variante, "80.00", "FIADO",
            cliente_id=cliente["id"], vencimento_fiado="2027-01-31", aprovacao=GERENTE,
        ),
    )
    assert aprovada.status_code == 201, aprovada.text
    detalhe = (
        await client.get(f"/vendas/{aprovada.json()['id']}", headers=auth_admin)
    ).json()
    assert detalhe["fiado_aprovado_por"] == "Carla Gerente"
    assert detalhe["motivo_fiado"] == GERENTE["motivo"]


async def test_duas_vendas_simultaneas_nao_furam_o_limite(
    client, auth_admin, auth_vendedor
):
    variante = await _peca(client, auth_admin, preco="80.00")
    cliente = await _cliente(client, auth_admin, limite="100.00")

    async def vender() -> int:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test/api/v1"
        ) as c:
            resp = await c.post(
                "/vendas", headers=auth_vendedor,
                json=_venda(
                    variante, "80.00", "FIADO",
                    cliente_id=cliente["id"], vencimento_fiado="2027-01-31",
                ),
            )
            return resp.status_code

    assert sorted(await asyncio.gather(vender(), vender())) == [201, 403]
    ficha = (await client.get(f"/clientes/{cliente['id']}", headers=auth_admin)).json()
    assert ficha["deve"] == "80.00"


async def test_fiado_antigo_sem_vencimento_e_pendencia(client, auth_admin, session):
    variante = await _peca(client, auth_admin)
    cliente = await _cliente(client, auth_admin, limite="500.00")
    venda = (
        await client.post(
            "/vendas", headers=auth_admin,
            json=_venda(
                variante, "100.00", "FIADO",
                cliente_id=cliente["id"], vencimento_fiado="2027-01-31",
            ),
        )
    ).json()
    from app.modules.vendas.models import Sale

    await session.execute(
        update(Sale).where(Sale.id == venda["id"]).values(vencimento_fiado=None)
    )
    await session.commit()
    extrato = (
        await client.get(f"/clientes/{cliente['id']}/extrato", headers=auth_admin)
    ).json()
    linha = extrato["vendas"]["items"][0]
    assert linha["vencimento_fiado"] is None
    assert linha["fiado_sem_vencimento"] is True
    assert extrato["cliente"]["fiados_sem_vencimento"] == 1


async def test_crediario_total_do_conjunto_com_mais_de_50(client, auth_admin):
    variante = await _peca(client, auth_admin, preco="10.00", estoque=100)
    for i in range(55):
        cliente = await _cliente(client, auth_admin, nome=f"Devedora {i:03d}", limite="100.00")
        resposta = await client.post(
            "/vendas", headers=auth_admin,
            json=_venda(
                variante, "10.00", "FIADO",
                cliente_id=cliente["id"], vencimento_fiado="2027-01-31",
            ),
        )
        assert resposta.status_code == 201, resposta.text
    pagina = (
        await client.get(
            "/clientes?somente_devendo=true&size=50&page=1", headers=auth_admin
        )
    ).json()
    assert len(pagina["items"]) == 50
    assert pagina["total"] == 55
    assert pagina["a_receber_total"] == "550.00"
    assert pagina["devendo_total"] == 55


async def test_cadastro_completo_idempotente(client, auth_admin):
    chave = str(uuid.uuid4())
    dados = {"nome": "Maria Idempotente", "limite": "200.00", "client_uuid": chave}
    primeira = await client.post("/clientes", headers=auth_admin, json=dados)
    assert primeira.status_code == 201, primeira.text
    de_novo = await client.post("/clientes", headers=auth_admin, json=dados)
    assert de_novo.status_code == 200
    assert de_novo.json()["id"] == primeira.json()["id"]
    outro = await client.post(
        "/clientes", headers=auth_admin,
        json={"nome": "Outra Pessoa", "client_uuid": chave},
    )
    assert outro.status_code == 409
    # App velho, sem chave, continua cadastrando.
    assert (
        await client.post("/clientes", headers=auth_admin, json={"nome": "Sem Chave"})
    ).status_code == 201


# --------------------------------------------------------------- número honesto


async def test_custo_desconhecido_nao_e_zero(client, auth_admin, auth_vendedor):
    categoria = (
        await client.post("/categorias", headers=auth_admin, json={"nome": "Sem Custo"})
    ).json()
    produto = await criar_produto(
        client, auth_vendedor,
        {
            "categoria_id": categoria["id"],
            "nome": "Peca Da Vendedora",
            "variantes": [{
                "tamanho": "U", "cor": "Unica", "preco_venda": "100.00",
                "estoque_inicial": 5,
            }],
        },
    )
    variante = produto["variantes"][0]["id"]
    ficha = (await client.get(f"/produtos/{produto['id']}", headers=auth_admin)).json()
    assert ficha["variantes"][0]["custo_conhecido"] is False

    venda = (
        await client.post("/vendas", headers=auth_vendedor, json=_venda(variante, "100.00"))
    ).json()
    detalhe = (await client.get(f"/vendas/{venda['id']}", headers=auth_admin)).json()
    assert detalhe["custo_conhecido"] is False
    assert detalhe["lucro_bruto"] is None

    resumo = (
        await client.get(f"/relatorios/resumo?{_periodo()}", headers=auth_admin)
    ).json()
    assert resumo["vendas_sem_custo"] == 1
    assert resumo["valor_sem_custo"] == "100.00"
    assert resumo["resultado_completo"] is False
    assert resumo["margem_bruta_pct"] is None
    assert "imposto" in resumo["nao_incluido"]
    assert resumo["tipo_custo"] == "ULTIMO_CUSTO"


async def test_resultado_desconta_comissao_e_perdas_e_nomeia_taxa(
    client, auth_admin, auth_vendedor, session, vendedor
):
    await session.execute(
        update(User).where(User.id == vendedor.id).values(comissao_percentual=Decimal("10"))
    )
    await session.commit()
    variante = await _peca(client, auth_admin)
    venda = await client.post(
        "/vendas", headers=auth_vendedor, json=_venda(variante, "100.00", "CREDITO")
    )
    assert venda.status_code == 201, venda.text
    ajuste = await client.post(
        "/estoque/ajustes", headers=auth_admin,
        json={"variante_id": variante, "quantidade": -1, "motivo": "peça manchada"},
    )
    assert ajuste.status_code == 201, ajuste.text

    resumo = (
        await client.get(f"/relatorios/resumo?{_periodo()}", headers=auth_admin)
    ).json()
    assert resumo["lucro_bruto"] == "60.00"
    assert resumo["comissoes"] == "10.00"
    assert resumo["perdas_estoque"] == "40.00"
    assert resumo["pagamentos_sem_taxa"] == 1
    assert resumo["valor_sem_taxa"] == "100.00"
    assert resumo["taxas_cartao"] == "0.00"
    assert resumo["resultado"] == "10.00"
    assert resumo["resultado_completo"] is False
    assert resumo["margem_bruta_pct"] == "60.00"


async def test_mais_vendidos_e_por_dia_liquidos_e_detalhe_sem_lucro_cheio(
    client, auth_admin
):
    variante = await _peca(client, auth_admin)
    venda = (
        await client.post(
            "/vendas", headers=auth_admin,
            json=_venda(variante, "180.00", quantidade=2, desconto="20.00"),
        )
    ).json()
    devolucao = await client.post(
        f"/vendas/{venda['id']}/devolucoes", headers=auth_admin,
        json={
            "client_uuid": str(uuid.uuid4()),
            "itens": [{"item_id": venda["itens"][0]["id"], "quantidade": 1}],
        },
    )
    assert devolucao.status_code == 201, devolucao.text

    mais = (
        await client.get(f"/relatorios/mais-vendidos?{_periodo()}", headers=auth_admin)
    ).json()
    assert mais[0]["quantidade"] == 1
    assert mais[0]["faturamento"] == "90.00"
    assert mais[0]["lucro_bruto"] == "50.00"

    dias = (
        await client.get(f"/relatorios/vendas-por-dia?{_periodo()}", headers=auth_admin)
    ).json()
    assert dias[0]["faturamento"] == "90.00"
    assert dias[0]["quantidade_pecas"] == 1

    detalhe = (await client.get(f"/vendas/{venda['id']}", headers=auth_admin)).json()
    assert detalhe["receita_liquida"] == "90.00"
    assert detalhe["valor_devolvido"] == "90.00"
    assert detalhe["lucro_bruto"] == "50.00"

    outra = (
        await client.post("/vendas", headers=auth_admin, json=_venda(variante, "100.00"))
    ).json()
    cancelada = await client.post(
        f"/vendas/{outra['id']}/cancelamento", headers=auth_admin,
        json={"motivo": "venda errada"},
    )
    assert cancelada.status_code == 200, cancelada.text
    assert cancelada.json()["receita_liquida"] == "0.00"
    assert cancelada.json()["lucro_bruto"] == "0.00"


async def test_condicional_congela_preco_e_comissao_de_quem_abriu(
    client, auth_admin, auth_vendedor, auth_gerente, session, vendedor
):
    await session.execute(
        update(User).where(User.id == vendedor.id).values(comissao_percentual=Decimal("10"))
    )
    await session.commit()
    variante = await _peca(client, auth_admin)
    cliente = await _cliente(client, auth_admin)
    condicional = (
        await client.post(
            "/condicionais", headers=auth_vendedor,
            json={
                "client_uuid": str(uuid.uuid4()),
                "cliente_id": cliente["id"],
                "prazo": (hoje_na_loja() + timedelta(days=3)).isoformat(),
                "itens": [{"variante_id": variante, "quantidade": 1}],
            },
        )
    ).json()
    assert condicional["itens"][0]["preco_congelado"] is True
    # Reajuste e comissão nova enquanto a sacola está na casa da cliente.
    await client.patch(
        f"/variantes/{variante}", headers=auth_admin, json={"preco_venda": "150.00"}
    )
    await session.execute(
        update(User).where(User.id == vendedor.id).values(comissao_percentual=Decimal("0"))
    )
    await session.commit()

    aberta = (
        await client.get(f"/condicionais/{condicional['id']}", headers=auth_gerente)
    ).json()
    assert aberta["itens"][0]["preco_venda"] == "100.00"

    fechada = await client.post(
        f"/condicionais/{condicional['id']}/fechamento", headers=auth_gerente,
        json={
            "client_uuid": str(uuid.uuid4()),
            "itens": [{"variante_id": variante, "devolvida": 0}],
            "pagamentos": [{"forma": "DINHEIRO", "valor": "100.00"}],
        },
    )
    assert fechada.status_code == 201, fechada.text
    venda = (
        await client.get(f"/vendas/{fechada.json()['venda_id']}", headers=auth_admin)
    ).json()
    assert venda["total"] == "100.00"
    assert venda["vendedor"] == "Ana Vendedora"
    resumo = (
        await client.get(f"/relatorios/resumo?{_periodo()}", headers=auth_admin)
    ).json()
    assert resumo["comissoes"] == "10.00"


# ---------------------------------------------------------------------- estorno


async def test_estorno_de_recebimento_auditavel_e_taxa_do_cartao(
    client, auth_admin, auth_vendedor
):
    variante = await _peca(client, auth_admin)
    cliente = await _cliente(client, auth_admin, limite="500.00")
    await client.post(
        "/vendas", headers=auth_admin,
        json=_venda(
            variante, "100.00", "FIADO",
            cliente_id=cliente["id"], vencimento_fiado="2027-01-31",
        ),
    )
    pagamento = (
        await client.post(
            f"/clientes/{cliente['id']}/pagamentos", headers=auth_admin,
            json={"forma": "CREDITO", "valor": "100.00", "client_uuid": str(uuid.uuid4())},
        )
    ).json()
    # Cartão sem contrato na tabela: pendência, não 0%.
    assert pagamento["taxa_conhecida"] is False

    chave = str(uuid.uuid4())
    url = f"/clientes/{cliente['id']}/pagamentos/{pagamento['id']}/estorno"
    assert (
        await client.post(url, headers=auth_vendedor, json={"motivo": "cliente errada"})
    ).status_code == 403
    estorno = await client.post(
        url, headers=auth_admin, json={"motivo": "cliente errada", "client_uuid": chave}
    )
    assert estorno.status_code == 201, estorno.text
    # Desenho único (integração): colunas no lançamento original.
    assert estorno.json()["motivo_estorno"] == "cliente errada"
    assert estorno.json()["estornado_por_id"] is not None
    assert estorno.json()["id"] == pagamento["id"]
    assert estorno.json()["estornado_em"]

    ficha = (await client.get(f"/clientes/{cliente['id']}", headers=auth_admin)).json()
    assert ficha["deve"] == "100.00"
    extrato = (
        await client.get(f"/clientes/{cliente['id']}/extrato", headers=auth_admin)
    ).json()
    linha = extrato["pagamentos"]["items"][0]
    assert linha["estornado_em"]
    assert linha["motivo_estorno"] == "cliente errada"
    assert extrato["total_pago"] == "0.00"

    reenvio = await client.post(
        url, headers=auth_admin, json={"motivo": "cliente errada", "client_uuid": chave}
    )
    assert reenvio.status_code == 200
    segundo = await client.post(url, headers=auth_admin, json={"motivo": "de novo"})
    assert segundo.status_code == 409

    # Com contrato, a taxa do recebimento é fotografada.
    taxa = await client.post(
        "/taxas-cartao", headers=auth_admin,
        json={"forma": "DEBITO", "percentual": "2.00", "prazo_dias": 1},
    )
    assert taxa.status_code == 201, taxa.text
    debito = (
        await client.post(
            f"/clientes/{cliente['id']}/pagamentos", headers=auth_admin,
            json={"forma": "DEBITO", "valor": "100.00", "client_uuid": str(uuid.uuid4())},
        )
    ).json()
    assert debito["taxa_conhecida"] is True
    assert debito["taxa_percentual"] == "2.00"
    resumo = (
        await client.get(f"/relatorios/resumo?{_periodo()}", headers=auth_admin)
    ).json()
    assert resumo["taxas_cartao"] == "2.00"


async def test_tetos_de_supervisora_e_gerente_e_aprovador_sem_cargo(
    client, auth_admin, auth_supervisora, auth_gerente, auth_vendedor
):
    variante = await _peca(client, auth_admin)
    assert (await client.post("/vendas", headers=auth_supervisora,
        json=_venda(variante, "90.00", desconto="10.00"))).status_code == 201
    acima = await client.post("/vendas", headers=auth_supervisora,
        json=_venda(variante, "89.00", desconto="11.00"))
    assert acima.status_code == 403
    assert acima.json()["detail"]["teto_percentual"] == "10.00"
    assert (await client.post("/vendas", headers=auth_gerente,
        json=_venda(variante, "80.00", desconto="20.00"))).status_code == 201
    acima_g = await client.post("/vendas", headers=auth_gerente,
        json=_venda(variante, "75.00", desconto="25.00"))
    assert acima_g.status_code == 403
    assert acima_g.json()["detail"]["teto_percentual"] == "20.00"
    # Supervisora com senha certa não aprova: cargo, não credencial.
    invalida = await client.post("/vendas", headers=auth_vendedor, json=_venda(
        variante, "85.00", desconto="15.00",
        aprovacao={"email": "bia@loja.com", "senha": SENHA, "motivo": "tentou aprovar"}))
    assert invalida.status_code == 422
    assert invalida.json()["detail"]["motivo"] == "CARGO"
    # Sem motivo não há aprovação.
    sem_motivo = await client.post("/vendas", headers=auth_vendedor, json=_venda(
        variante, "85.00", desconto="15.00",
        aprovacao={"email": "carla@loja.com", "senha": SENHA, "motivo": "  "}))
    assert sem_motivo.status_code == 422


async def test_entrada_resolve_custo_zero_confirmado_e_taxa_sem_liquido_chutado(
    client, auth_admin
):
    variante = await _peca(client, auth_admin, custo=None, nome="Peca Entrada Custo")
    saldos = (await client.get("/estoque/saldos?q=Peca Entrada Custo",
                               headers=auth_admin)).json()
    linha = next(i for i in saldos["items"] if i["variante_id"] == variante)
    assert linha["custo_conhecido"] is False and linha["valor_em_custo"] is None
    valor = (await client.get("/relatorios/valor-do-estoque", headers=auth_admin)).json()
    assert valor["pecas_sem_custo"] >= 1 and valor["tipo_custo"] == "ULTIMO_CUSTO"

    entrada = await client.post("/estoque/entradas", headers=auth_admin, json={
        "client_uuid": str(uuid.uuid4()),
        "itens": [{"variante_id": variante, "quantidade": 1, "custo_unitario": "30.00"}]})
    assert entrada.status_code == 201, entrada.text
    venda = (await client.post("/vendas", headers=auth_admin,
        json=_venda(variante, "100.00", "CREDITO"))).json()
    detalhe = (await client.get(f"/vendas/{venda['id']}", headers=auth_admin)).json()
    assert detalhe["custo_conhecido"] is True and detalhe["lucro_bruto"] == "70.00"
    # Cartão sem contrato: taxa e total de taxas são null, não zero.
    assert detalhe["pagamentos"][0]["taxa"] is None
    assert detalhe["taxas_cartao"] is None
    hoje = hoje_na_loja()
    agenda = (await client.get(
        f"/relatorios/recebiveis?inicio={hoje}&fim={hoje + timedelta(days=60)}",
        headers=auth_admin)).json()
    com_pendencia = [i for i in agenda["items"] if i["valor_sem_taxa"] != "0.00"]
    assert com_pendencia and all(i["liquido"] is None for i in com_pendencia)

    # Zero explícito de quem vê dinheiro é fato conhecido, diferente de ausência.
    gratis = await _peca(client, auth_admin, custo="0.00")
    venda2 = (await client.post("/vendas", headers=auth_admin,
        json=_venda(gratis, "100.00"))).json()
    d2 = (await client.get(f"/vendas/{venda2['id']}", headers=auth_admin)).json()
    assert d2["custo_conhecido"] is True and d2["lucro_bruto"] == "100.00"


async def test_crediario_total_respeita_filtros_combinados(client, auth_admin):
    variante = await _peca(client, auth_admin, preco="10.00")
    for nome in ("Alfa Devedora", "Alfa Outra", "Beta Devedora"):
        cliente = await _cliente(client, auth_admin, nome=nome, limite="100.00")
        assert (await client.post("/vendas", headers=auth_admin, json=_venda(
            variante, "10.00", "FIADO", cliente_id=cliente["id"],
            vencimento_fiado="2027-01-31"))).status_code == 201
    pagina = (await client.get(
        "/clientes?somente_devendo=true&q=Alfa&size=1&page=1",
        headers=auth_admin)).json()
    assert len(pagina["items"]) == 1
    assert pagina["total"] == 2
    assert pagina["a_receber_total"] == "20.00"
    assert pagina["devendo_total"] == 2
    # Período sem venda: margem sem base é null, nunca 0%.
    vazio = (await client.get(
        "/relatorios/resumo?inicio=2020-01-01&fim=2020-01-31",
        headers=auth_admin)).json()
    assert vazio["margem_bruta_pct"] is None
    assert "imposto" in vazio["nao_incluido"]
