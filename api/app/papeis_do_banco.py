"""O usuário com que a API roda: `loja_app`, sem superusuário.

A API rodava com o dono do banco (`loja`, o superusuário que o Postgres cria): um furo na
aplicação — uma injeção, uma dependência comprometida — começava com DROP, COPY para
arquivo, as outras bases (a da demonstração inclusive) e a troca de senha de quem quisesse.
`loja_app` lê e escreve DADOS nas tabelas da loja e mais nada: sem DDL, sem criar role ou
banco, sem conectar em outra base.

Quem chama é o `docker/entrada.sh`, ANTES das migrations e com a conexão do dono: cria ou
converge a role, dá as permissões do que existe e as `DEFAULT PRIVILEGES` do que a migration
seguinte criar. Depois das migrations a entrada troca a `DATABASE_URL` do processo pela de
execução e apaga a do dono do ambiente — o processo da API nunca a vê.

Limites nomeados: a senha do dono continua no ambiente do CONTÊINER (é o compose que a põe,
e `docker inspect` no hospedeiro a mostra a quem já manda no Docker); separar a migração num
contêiner próprio é o passo seguinte, desenhado em docs/OPERACAO-SEGURANCA.md. E quem tem
DML em tudo ainda apaga os dados da loja — contra isso, backup; o que se fecha aqui é o
salto para o servidor de banco inteiro.
"""

import asyncio
import os
import re
import sys
from urllib.parse import unquote, urlsplit

import asyncpg

#: A mesma régua das outras senhas de banco do instalador: entra em URL e em SQL.
SENHA_VALIDA = re.compile(r"[A-Za-z0-9_-]{16,}")
ROLE = "loja_app"


def _dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def preparar(url_dono: str, url_execucao: str) -> None:
    execucao = urlsplit(url_execucao)
    senha = unquote(execucao.password or "")
    banco = execucao.path.lstrip("/")
    if execucao.username != ROLE or not SENHA_VALIDA.fullmatch(senha) or not banco:
        raise SystemExit(
            "DATABASE_URL_EXECUCAO inválida: esperava o usuário loja_app com senha de "
            "16+ caracteres [A-Za-z0-9_-] (SENHA_BANCO_APP no .env)."
        )
    if not re.fullmatch(r"[A-Za-z0-9_]+", banco):
        raise SystemExit("Nome de banco inválido na DATABASE_URL_EXECUCAO.")
    conn = await asyncpg.connect(_dsn(url_dono))
    try:
        # A senha vai por parâmetro do format() do Postgres, nunca montada em texto aqui.
        await conn.execute(
            """
            DO $do$ BEGIN
                IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'loja_app') THEN
                    CREATE ROLE loja_app;
                END IF;
            END $do$
            """
        )
        await conn.execute(
            "SELECT 1 FROM (SELECT set_config('loja.senha_app', $1, false)) s", senha
        )
        await conn.execute(
            """
            DO $do$ BEGIN
                EXECUTE format(
                    'ALTER ROLE loja_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
                    'NOREPLICATION NOBYPASSRLS PASSWORD %L',
                    current_setting('loja.senha_app'));
            END $do$
            """
        )
        # Role que já existia pode ter ganhado grupo à mão (pg_write_all_data e afins):
        # NOSUPERUSER não tira grupo, então os grupos saem aqui, toda subida.
        await conn.execute(
            """
            DO $do$ DECLARE grupo text; BEGIN
                FOR grupo IN
                    SELECT r.rolname FROM pg_auth_members m
                    JOIN pg_roles r ON r.oid = m.roleid
                    WHERE m.member = (SELECT oid FROM pg_roles WHERE rolname = 'loja_app')
                LOOP
                    EXECUTE format('REVOKE %I FROM loja_app', grupo);
                END LOOP;
            END $do$
            """
        )
        for sql in (
            f'REVOKE CONNECT, TEMPORARY ON DATABASE "{banco}" FROM PUBLIC',
            # Só CONNECT: a API não cria tabela temporária, e privilégio que não se usa
            # é privilégio que sobra para quem furar a aplicação.
            f'REVOKE TEMPORARY ON DATABASE "{banco}" FROM loja_app',
            f'GRANT CONNECT ON DATABASE "{banco}" TO loja_app',
            "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
            "GRANT USAGE ON SCHEMA public TO loja_app",
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO loja_app",
            "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO loja_app",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO loja_app",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "GRANT USAGE, SELECT ON SEQUENCES TO loja_app",
        ):
            await conn.execute(sql)
    finally:
        await conn.close()


def main() -> int:
    execucao = os.environ.get("DATABASE_URL_EXECUCAO", "")
    if not urlsplit(execucao).password:
        return 0  # instalação de antes: a entrada avisa e segue como sempre
    asyncio.run(preparar(os.environ["DATABASE_URL"], execucao))
    print("✓ usuário de execução do banco pronto (loja_app, sem superusuário)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
