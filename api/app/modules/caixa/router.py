from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.datas import hoje_na_loja
from app.core.deps import ExigeCaixa, SessionDep
from app.core.pagination import Pagina, Paginacao, paginacao
from app.modules.caixa.schemas import (
    ContagemCaixaOut,
    DiaCaixaOut,
    FechamentoIn,
    FechamentoOut,
    MovimentoTurnoIn,
    RevisaoFechamentoOut,
    TurnoIn,
    TurnoOut,
)
from app.modules.caixa.service import CaixaService

router = APIRouter(prefix="/caixa", tags=["caixa"])


@router.get("/dia", response_model=DiaCaixaOut, summary="O que o sistema espera no caixa do dia")
async def dia(
    session: SessionDep,
    _: ExigeCaixa,
    data: Annotated[date | None, Query(description="Padrão: hoje no fuso da loja")] = None,
) -> DiaCaixaOut:
    dia_pedido = data or hoje_na_loja()
    return await CaixaService(session).dia(dia_pedido)


@router.get(
    "/contagem",
    response_model=ContagemCaixaOut,
    summary="Contagem cega do fechamento: o que contar, sem valor esperado",
)
async def contagem(
    session: SessionDep,
    _: ExigeCaixa,
    data: Annotated[date | None, Query(description="Padrão: hoje no fuso da loja")] = None,
) -> ContagemCaixaOut:
    return await CaixaService(session).contagem(data or hoje_na_loja())


@router.post(
    "/fechamentos",
    response_model=FechamentoOut,
    status_code=status.HTTP_201_CREATED,
    summary="Registra a conferência do caixa (refechar o mesmo dia atualiza)",
)
async def fechar(
    session: SessionDep, usuario: ExigeCaixa, dados: FechamentoIn
) -> FechamentoOut:
    return await CaixaService(session).fechar(dados, usuario)


@router.get(
    "/fechamentos", response_model=Pagina[FechamentoOut], summary="Histórico de fechamentos"
)
async def listar(
    session: SessionDep,
    _: ExigeCaixa,
    p: Annotated[Paginacao, Depends(paginacao)],
    inicio: date | None = None,
    fim: date | None = None,
) -> Pagina[FechamentoOut]:
    return await CaixaService(session).listar(p, inicio, fim)


@router.post("/turnos", response_model=TurnoOut, status_code=status.HTTP_201_CREATED,
             summary="Abre o turno da gaveta com o fundo contado")
async def abrir_turno(session: SessionDep, usuario: ExigeCaixa, dados: TurnoIn,
                      resposta: Response) -> TurnoOut:
    servico = CaixaService(session)
    turno = await servico.abrir_turno(dados, usuario)
    if servico.replay:
        resposta.status_code = status.HTTP_200_OK
    return turno


@router.get("/turnos", response_model=Pagina[TurnoOut], summary="Turnos da gaveta")
async def listar_turnos(session: SessionDep, _: ExigeCaixa,
                        p: Annotated[Paginacao, Depends(paginacao)]) -> Pagina[TurnoOut]:
    return await CaixaService(session).listar_turnos(p)


@router.get("/turnos/{turno_id}", response_model=TurnoOut, summary="Um turno e o esperado dele")
async def obter_turno(session: SessionDep, _: ExigeCaixa, turno_id: int) -> TurnoOut:
    return await CaixaService(session).obter_turno(turno_id)


@router.post("/turnos/{turno_id}/movimentos", response_model=TurnoOut,
             status_code=status.HTTP_201_CREATED, summary="Sangria ou suprimento do turno")
async def mover_turno(session: SessionDep, usuario: ExigeCaixa, turno_id: int,
                      dados: MovimentoTurnoIn, resposta: Response) -> TurnoOut:
    servico = CaixaService(session)
    turno = await servico.mover_turno(turno_id, dados, usuario)
    if servico.replay:
        resposta.status_code = status.HTTP_200_OK
    return turno


@router.get("/fechamentos/{fechamento_id}/revisoes",
            response_model=Pagina[RevisaoFechamentoOut],
            summary="Histórico de fechamento e refechamentos")
async def listar_revisoes(session: SessionDep, _: ExigeCaixa, fechamento_id: int,
                          p: Annotated[Paginacao, Depends(paginacao)]
                          ) -> Pagina[RevisaoFechamentoOut]:
    return await CaixaService(session).listar_revisoes(fechamento_id, p)
