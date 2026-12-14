"""Análise cadastral: as críticas por regra do catálogo (cópia da Listagem), com aceitar, rejeitar e reabrir.
Nada daqui grava no Consinco: a equipe corrige na tela de lá, e a próxima sincronização fecha a crítica."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app import db
from app import models as m
from app.analise import regras, servico
from app.conectores.consinco import Credencial
from app.listagem import servico as listagem
from app.web.base import avisar, operador, tela

rotas = APIRouter(prefix="/analise")


@rotas.get("")
async def inicio(request: Request, _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    return tela(request, "analise/inicio.html", rodada=await servico.ultima_rodada(s),
                catalogo=await listagem.ultima_concluida(s), regras=regras.REGRAS, situacoes=list(m.ROTULOS_ACHADO.items()))


@rotas.get("/dados")
async def dados(_=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    return JSONResponse({"linhas": await servico.linhas(s)})


@rotas.post("/analisar")
async def analisar(request: Request, cred: Credencial = Depends(operador), s: AsyncSession = Depends(db.sessao)):
    if await listagem.ultima_concluida(s) is None:
        avisar(request, "A Listagem ainda está vazia: sincronize com o Consinco primeiro.", "erro")
        return RedirectResponse("/analise", status_code=303)
    rodada = await servico.analisar(request.app.state.fabrica, cred.usuario)
    avisar(request, rodada.mensagem, "ok" if rodada.situacao == "pronto" else "erro")
    return RedirectResponse("/analise", status_code=303)


@rotas.post("/achados/{achado_id}")
async def decidir(achado_id: int, acao: str = Form(...), motivo: str = Form(""),
                  cred: Credencial = Depends(operador), s: AsyncSession = Depends(db.sessao)):
    try:
        achado = await servico.decidir(s, achado_id, acao, cred.usuario, motivo)
    except ValueError as e:
        return JSONResponse({"erro": str(e)}, status_code=409)
    return JSONResponse({"linha": servico._linha(achado, {}, {}) | {"ok": True}})
