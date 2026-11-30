"""Listagem de produtos e famílias: cópia do Consinco para consulta rápida, com botão de sincronização."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app import db
from app import models as m
from app.conectores.consinco import Credencial
from app.listagem import servico
from app.web.base import avisar, consinco_de, em_segundo_plano, operador, tela

rotas = APIRouter(prefix="/listagem")


def _situacao(sinc: m.Sincronizacao | None) -> dict:
    if sinc is None:
        return {"situacao": None}
    return {"id": sinc.id, "situacao": sinc.situacao, "etapa": sinc.etapa, "mensagem": sinc.mensagem}


@rotas.get("")
async def inicio(request: Request, _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    return tela(request, "listagem/inicio.html", ultima=await servico.ultima(s),
                concluida=await servico.ultima_concluida(s), colunas=servico.COLUNAS)


@rotas.get("/dados")
async def dados(_=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    return JSONResponse({"linhas": await servico.linhas(s)})


@rotas.get("/situacao")
async def situacao(_=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    return JSONResponse(_situacao(await servico.ultima(s)))


@rotas.post("/sincronizar")
async def sincronizar(request: Request, cred: Credencial = Depends(operador), s: AsyncSession = Depends(db.sessao)):
    if await servico.em_andamento(s):
        avisar(request, "Já há uma sincronização em andamento. Espere ela terminar.", "erro")
        return RedirectResponse("/listagem", status_code=303)
    sinc = m.Sincronizacao(iniciado_por=cred.usuario, etapa="Começando a leitura do Consinco")
    s.add(sinc)
    await s.commit()
    em_segundo_plano(request, servico.sincronizar(sinc.id, consinco_de(request, cred), request.app.state.fabrica))
    return RedirectResponse("/listagem", status_code=303)
