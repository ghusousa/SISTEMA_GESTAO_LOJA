"""Operação e segurança (auditoria de 2026-12-14): refresh fora do JSON do navegador,
X-Forwarded-For só de proxy confiável, padrão que não nasce inseguro, teto nas rotas que
conferem segredo, busca de balcão enxuta, seed com senha conhecida e o usuário de execução.
"""

import re

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.core import limite as modulo_limite
from app.core.config import PASTA_API, Settings
from app.core.exceptions import MuitasTentativas
from app.core.limite import Limite, ip_do_cliente
from app.modules.usuarios.models import User


async def test_navegador_nao_recebe_refresh_no_json_e_app_continua(
    client: AsyncClient, admin: User
) -> None:
    navegador = await client.post(
        "/auth/login",
        json={"email": admin.email, "senha": "senha1234"},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert navegador.status_code == 200
    assert "refresh_token" not in navegador.json()
    assert "loja_refresh=" in navegador.headers.get("set-cookie", "")
    # Veio no cookie, volta só no cookie.
    renovada = await client.post("/auth/refresh")
    assert renovada.status_code == 200, renovada.text
    assert "refresh_token" not in renovada.json()

    # O app instalado, sem cabeçalho nenhum, continua com o contrato dele.
    client.cookies.clear()
    app = await client.post("/auth/login", json={"email": admin.email, "senha": "senha1234"})
    assert app.json()["refresh_token"]
    renovada_app = await client.post(
        "/auth/refresh", json={"refresh_token": app.json()["refresh_token"]}
    )
    assert renovada_app.json()["refresh_token"]


def _pedido(ip: str, encaminhado: str | None = None) -> Request:
    cabecalhos = [(b"x-forwarded-for", encaminhado.encode())] if encaminhado else []
    return Request({"type": "http", "client": (ip, 1234), "headers": cabecalhos})


def test_forwarded_for_so_de_proxy_confiavel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(modulo_limite.settings, "confiar_no_proxy_da_pilha", False)
    monkeypatch.setattr(modulo_limite.settings, "vercel", False)
    monkeypatch.setattr(modulo_limite.settings, "proxies_confiaveis", [])
    # Cliente escrevendo o próprio "IP": ignorado.
    assert ip_do_cliente(_pedido("203.0.113.9", "198.51.100.1")) == "203.0.113.9"
    monkeypatch.setattr(modulo_limite.settings, "proxies_confiaveis", ["10.0.0.0/8"])
    assert ip_do_cliente(_pedido("10.1.2.3", "198.51.100.1")) == "198.51.100.1"
    assert ip_do_cliente(_pedido("203.0.113.9", "198.51.100.1")) == "203.0.113.9"
    assert ip_do_cliente(_pedido("10.1.2.3", "lixo")) == "10.1.2.3"
    # Proxy que acrescenta: o começo da lista é do cliente; vale o primeiro não
    # confiável da direita, o que o proxy viu conectar.
    assert ip_do_cliente(_pedido("10.1.2.3", "1.1.1.1, 198.51.100.1, 10.0.0.2")) == "198.51.100.1"


def test_sem_ambiente_nao_nasce_dev_nem_aceita_o_segredo_de_exemplo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for chave in ("AMBIENTE", "JWT_SECRET", "CORS_ORIGINS", "DEBUG", "VERCEL"):
        monkeypatch.delenv(chave, raising=False)
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(_env_file=None)
    s = Settings(_env_file=None, jwt_secret="x" * 48)
    assert s.ambiente == "producao" and s.producao
    assert s.cors_origins == []


def test_limite_de_taxa_fecha_e_diz_quando_abre() -> None:
    limite = Limite(2, 60)
    limite.conferir("a")
    limite.conferir("a")
    with pytest.raises(MuitasTentativas):
        limite.conferir("a")
    limite.conferir("b")  # outra chave, outra fila


async def test_busca_de_balcao_sem_nascimento_nem_telefone_sem_termo(
    client: AsyncClient, auth_vendedor: dict
) -> None:
    import uuid

    criada = await client.post(
        "/clientes/balcao",
        headers=auth_vendedor,
        json={
            "client_uuid": str(uuid.uuid4()), "nome": "Marina Souza",
            "telefone": "11977776666", "nascimento": "1990-03-14",
        },
    )
    assert criada.status_code == 201, criada.text
    sem_termo = (await client.get("/clientes/balcao", headers=auth_vendedor,
                                  params={"page": 5, "size": 100})).json()
    assert sem_termo["size"] == 10 and sem_termo["page"] == 1
    assert all(c["telefone"] is None and c["nascimento"] is None for c in sem_termo["items"])
    com_termo = (await client.get("/clientes/balcao", headers=auth_vendedor,
                                  params={"q": "marina"})).json()
    assert com_termo["items"][0]["telefone"] == "11977776666"
    assert com_termo["items"][0]["nascimento"] is None


def test_seed_com_senha_conhecida_fora_de_demonstracao_e_recusado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    from scripts import seed_demo

    def cliente(demonstracao: bool) -> httpx.Client:
        return httpx.Client(
            base_url="http://x/api/v1",
            transport=httpx.MockTransport(
                lambda pedido: httpx.Response(200, json={"demonstracao": demonstracao})
            ),
        )

    monkeypatch.setattr(seed_demo, "BASE", "https://loja.exemplo.com.br/api/v1")
    monkeypatch.delenv("AMBIENTE", raising=False)
    assert seed_demo._pode_senha_conhecida(cliente(False)) is not None
    assert seed_demo._pode_senha_conhecida(cliente(True)) is None
    monkeypatch.setattr(seed_demo, "BASE", "http://127.0.0.1:8131/api/v1")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://postgres@localhost/loja_capturas")
    assert seed_demo._pode_senha_conhecida(cliente(False)) is None
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://postgres@localhost/loja")
    assert seed_demo._pode_senha_conhecida(cliente(False)) is not None


async def test_usuario_de_execucao_sem_superusuario_nem_ddl(session: AsyncSession) -> None:
    """Contra o Postgres de verdade: loja_app escreve dado e não cria tabela nem role."""
    from sqlalchemy.engine import make_url

    from app.core.config import settings
    from app.papeis_do_banco import preparar

    url = make_url(settings.database_url)
    banco = url.database
    execucao = str(url.set(username="loja_app", password="t" * 24)
                   .render_as_string(hide_password=False))
    await preparar(settings.database_url, execucao)
    try:
        linha = (
            await session.execute(
                text(
                    "SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles "
                    "WHERE rolname = 'loja_app'"
                )
            )
        ).one()
        assert linha == (False, False, False)
        pode = (
            await session.execute(
                text(
                    "SELECT has_table_privilege('loja_app', 'sales', 'INSERT'), "
                    "has_schema_privilege('loja_app', 'public', 'CREATE')"
                )
            )
        ).one()
        assert pode == (True, False)
        assert banco
        temporario = (
            await session.execute(
                text("SELECT has_database_privilege('loja_app', :b, 'TEMPORARY'), "
                     "has_database_privilege('loja_app', :b, 'CONNECT')"),
                {"b": banco},
            )
        ).one()
        assert temporario == (False, True)
    finally:
        await session.rollback()


def test_workflows_sem_segredo_em_input_log_ou_resumo() -> None:
    raiz = PASTA_API.parent / ".github" / "workflows"
    senha = (raiz / "senha-demo.yml").read_text()
    assert "inputs:" not in senha and "secrets.APPLE_DEMO_PASSWORD" in senha
    for nome in ("link-ipa.yml", "publicar-apple.yml"):
        texto = (raiz / nome).read_text()
        assert "GITHUB_STEP_SUMMARY" not in texto
        assert not re.search(r"console\.log\([^)]*\$\{url\}", texto)
        # Repositório público: artefato de Actions também é de quem lê.
        assert "upload-artifact" not in texto
    ci = (raiz / "ci.yml").read_text()
    assert "correcoes-auditoria-2026-12-14" in ci and "workflow_dispatch:" in ci
    assert "github.head_ref != 'correcoes-auditoria-2026-12-14'" in ci


def test_instalador_do_windows_tambem_nasce_fechado() -> None:
    ps1 = (PASTA_API.parent / "instalar.ps1").read_text(encoding="utf-8-sig")
    assert "SENHA_BANCO_APP=$(Sortear 32)" in ps1
    assert '$cors = "*"' not in ps1
