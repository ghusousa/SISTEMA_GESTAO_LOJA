"""Leitura e escrita da linha única de configuração."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.segmentos import Segmento
from app.modules.configuracao.models import StoreConfig

#: Nome de uma loja que ainda não se apresentou. Nunca fica em branco na tela.
NOME_PADRAO = "Minha Loja"


class ConfiguracaoRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def obter(self) -> StoreConfig | None:
        return await self.session.scalar(select(StoreConfig).where(StoreConfig.id == 1))

    async def obter_ou_criar(self) -> StoreConfig:
        """Instalação antiga que subiu sem passar pelo instalador novo não pode ficar sem
        configuração — a tela de login quebraria. Aqui ela nasce com o nome neutro."""
        config = await self.obter()
        if config is None:
            # Duas vendas simultâneas numa instalação ainda sem a linha liam "não
            # existe" as duas e a segunda morria na PK. O INSERT com ON CONFLICT
            # espera a transação vizinha decidir: se ela gravou, aqui não entra
            # nada e a leitura seguinte acha a linha dela; se ela voltou atrás,
            # entra a nossa. Sem commit próprio — quem chamou é dono da transação.
            await self.session.execute(
                insert(StoreConfig)
                .values(id=1, nome=NOME_PADRAO, segmento=Segmento.OUTRO.value)
                .on_conflict_do_nothing(index_elements=["id"])
            )
            config = await self.obter()
            assert config is not None
        return config
