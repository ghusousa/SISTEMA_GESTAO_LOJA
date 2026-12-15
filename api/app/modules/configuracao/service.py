"""Regras da identidade da loja. São poucas — de propósito."""

from app.core.segmentos import Segmento, Vocabulario, vocabulario
from app.modules.configuracao.models import StoreConfig
from app.modules.configuracao.repository import ConfiguracaoRepository
from app.modules.configuracao.schemas import ConfiguracaoUpdate
from sqlalchemy.ext.asyncio import AsyncSession


class ConfiguracaoService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = ConfiguracaoRepository(session)

    async def obter(self) -> StoreConfig:
        config = await self.repo.obter_ou_criar()
        await self.session.commit()
        return config

    async def obter_na_transacao(self) -> StoreConfig:
        """A configuração SEM commit, para quem já está no meio de uma transação
        (venda, devolução): o `obter` comum confirma a linha, e confirmar aqui
        gravaria metade da venda de quem chamou."""
        return await self.repo.obter_ou_criar()

    async def atualizar(self, dados: ConfiguracaoUpdate) -> StoreConfig:
        config = await self.repo.obter_ou_criar()
        campos = dados.model_dump(exclude_unset=True)
        # A série nunca fica vazia: `null` não é uma série, e o banco recusaria.
        # Regra de dinheiro nunca fica vazia: `null` não é teto nem validade, e o
        # banco recusaria. Ausente e nulo querem dizer a mesma coisa: não mexe.
        for obrigatorio in (
            "serie_nfce",
            "desconto_teto_vendedora",
            "desconto_teto_supervisora",
            "desconto_teto_gerente",
            "vale_validade_dias",
        ):
            if campos.get(obrigatorio, 0) is None:
                campos.pop(obrigatorio)
        for campo, valor in campos.items():
            setattr(config, campo, valor.value if isinstance(valor, Segmento) else valor)
        await self.session.commit()
        await self.session.refresh(config)
        return config

    async def vocabulario(self) -> Vocabulario:
        """As palavras da loja, para quem precisa delas no servidor (ex.: o recibo)."""
        return vocabulario((await self.repo.obter_ou_criar()).segmento)
