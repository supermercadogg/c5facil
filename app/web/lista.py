"""Tela da Lista de importação (docs/lista-importacao.md)."""

import asyncio

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db
from app import models as m
from app.conectores.consinco import Credencial
from app.importacao import servico as importacao
from app.lista import servico as lista
from app.nfe import repositorio as nfe
from app.parametros import carregar
from app.web.base import avisar, consinco_de, em_segundo_plano, fonte, operador, tela
from app.web.importacao import iniciar_lote, preparar_e_ler

FONTE = "varejofacil"
URL = "/importacao/varejo-facil/lista"

rotas = APIRouter(prefix=URL)


def _trava(request: Request, lote_id: int) -> asyncio.Lock:
    return request.app.state.travas_lista.setdefault(lote_id, asyncio.Lock())


def _ids(texto: str) -> list[int]:
    return list(dict.fromkeys(int(x) for x in str(texto or "").replace(";", ",").split(",") if x.strip().isdigit()))


async def _lote(s: AsyncSession, cred: Credencial) -> m.Lote:
    return await lista.lote_da_lista(s, FONTE, cred.usuario)


async def _iniciar_preparacao(request: Request, s: AsyncSession, lote: m.Lote, cred: Credencial) -> None:
    """Lê na origem o que ainda não foi lido e, depois, os XMLs novos da pasta (como a Importação manual)."""
    preparar = lista.preparar(lote.id, fonte(request, lote.fonte, await carregar(s)), consinco_de(request, cred),
                              request.app.state.fabrica, _trava(request, lote.id))
    leitura = await nfe.iniciar_leitura(s, cred.usuario)
    em_segundo_plano(request, preparar if leitura is None else preparar_e_ler(preparar, leitura.id, request))


async def _nao_lidos(s: AsyncSession, lote: m.Lote) -> int:
    return await s.scalar(select(func.count()).select_from(m.Proposta).where(
        m.Proposta.lote_id == lote.id, m.Proposta.situacao == m.PENDENTE, m.Proposta.dados_fonte.is_(None)))


@rotas.get("")
async def inicio(request: Request, tarefa: str = "", cred: Credencial = Depends(operador),
                 s: AsyncSession = Depends(db.sessao)):
    lote = await _lote(s, cred)
    return tela(request, "importacao/lista.html", lote=lote, preparando=_trava(request, lote.id).locked(),
                nao_lidos=await _nao_lidos(s, lote), tarefa=request.app.state.tarefas_lista.get(tarefa),
                colunas=lista.COLUNAS, rotulos=lista.ROTULOS, maximo=lista.MAX_LOTE,
                leitura_nfe=await nfe.ultima(s), indice_nfe=await nfe.resumo(s), pasta_nfe=request.app.state.pasta_nfe)


@rotas.get("/dados")
async def dados(request: Request, cred: Credencial = Depends(operador), s: AsyncSession = Depends(db.sessao)):
    lote = await _lote(s, cred)
    todas = await lista.propostas(s, lote)
    return JSONResponse({"linhas": lista.linhas(todas, _trava(request, lote.id).locked(),
                                                await lista.nomes_das_familias(s, todas))})


@rotas.get("/situacao")
async def situacao(request: Request, tarefa: str = "", cred: Credencial = Depends(operador),
                   s: AsyncSession = Depends(db.sessao)):
    lote = await _lote(s, cred)
    andamento = request.app.state.tarefas_lista.get(tarefa)
    return JSONResponse({"preparando": _trava(request, lote.id).locked(), "nao_lidos": await _nao_lidos(s, lote),
                         "total": lote.total, "tarefa": andamento.para_tela() if andamento else None})


@rotas.post("/adicionar")
async def adicionar(request: Request, codigos: str = Form(""), cred: Credencial = Depends(operador),
                    s: AsyncSession = Depends(db.sessao)):
    chaves = importacao.ler_chaves(codigos)
    if not chaves:
        avisar(request, "Cole pelo menos um código do Varejo Fácil, um por linha.", "erro")
        return RedirectResponse(URL, status_code=303)
    lote = await _lote(s, cred)
    novos, ja_estavam = await lista.adicionar(s, lote, chaves, cred.usuario)
    if novos:
        await _iniciar_preparacao(request, s, lote, cred)
    texto = f"{novos} código(s) adicionado(s) à lista; o C5Facil lê cada um no Varejo Fácil e confere no Consinco."
    if ja_estavam:
        texto += f" {ja_estavam} já estava(m) na lista e não entrou(aram) de novo."
    avisar(request, texto if novos else f"Todos os {ja_estavam} código(s) já estavam na lista. Nada mudou.",
           "ok" if novos else "erro")
    return RedirectResponse(URL, status_code=303)


@rotas.post("/continuar")
async def continuar(request: Request, cred: Credencial = Depends(operador), s: AsyncSession = Depends(db.sessao)):
    lote = await _lote(s, cred)
    if not _trava(request, lote.id).locked():
        await _iniciar_preparacao(request, s, lote, cred)
    return RedirectResponse(URL, status_code=303)


@rotas.post("/deletar")
async def deletar(request: Request, ids: str = Form(""), cred: Credencial = Depends(operador),
                  s: AsyncSession = Depends(db.sessao)):
    lote = await _lote(s, cred)
    removidos, bloqueados = await lista.deletar(s, lote, _ids(ids))
    texto = f"{removidos} item(ns) saíram da lista (só no C5Facil; nada mudou no Consinco nem no Varejo Fácil)."
    if bloqueados:
        texto += f" Não saíram {len(bloqueados)}: {'; '.join(bloqueados[:10])}{'…' if len(bloqueados) > 10 else ''}."
    avisar(request, texto, "erro" if bloqueados else "ok")
    return RedirectResponse(URL, status_code=303)


def _iniciar_tarefa(request: Request, lote: m.Lote, cred: Credencial, params: dict, ids: list[int], tipo: str):
    tarefa = lista.nova_tarefa(request.app.state.tarefas_lista, tipo, len(ids))
    em_segundo_plano(request, lista.atualizar(ids, tipo != "conferir", tarefa, fonte(request, lote.fonte, params),
                                              consinco_de(request, cred), request.app.state.fabrica))
    return tarefa


@rotas.post("/conferir")
async def conferir(request: Request, ids: str = Form(""), modo: str = Form("conferir"),
                   cred: Credencial = Depends(operador), s: AsyncSession = Depends(db.sessao)):
    escolhidos = _ids(ids)
    if not escolhidos:
        avisar(request, "Marque pelo menos um item da lista.", "erro")
        return RedirectResponse(URL, status_code=303)
    lote = await _lote(s, cred)
    tarefa = _iniciar_tarefa(request, lote, cred, await carregar(s), escolhidos,
                             "reler" if modo == "reler" else "conferir")
    return RedirectResponse(f"{URL}?tarefa={tarefa.id}", status_code=303)


@rotas.post("/lote")
async def gerar_lote(request: Request, ids: str = Form(""), cred: Credencial = Depends(operador),
                     s: AsyncSession = Depends(db.sessao)):
    """Gera um lote de importação com os marcados, como se os códigos fossem colados na Importação manual: o C5Facil lê
    de novo no VF, confere no Consinco e cada produto vira uma proposta para revisar e aprovar."""
    lote = await _lote(s, cred)
    chaves, fora = lista.para_o_lote(await lista.propostas(s, lote), _ids(ids))
    de_fora = (f" {len(fora)} marcado(s) não entraram: {'; '.join(fora[:10])}{'…' if len(fora) > 10 else ''}."
               if fora else "")
    if not chaves:
        avisar(request, f"Nenhum lote foi gerado.{de_fora or ' Marque os itens que quer migrar.'}", "erro")
        return RedirectResponse(URL, status_code=303)
    if len(chaves) > lista.MAX_LOTE:
        avisar(request, f"Um lote tem no máximo {lista.MAX_LOTE} itens, e os marcados são {len(chaves)}. Marque menos.",
               "erro")
        return RedirectResponse(URL, status_code=303)
    novo = await iniciar_lote(request, s, cred, lote.fonte, chaves)
    avisar(request, f"Lote de importação gerado com {len(chaves)} item(ns) da lista.{de_fora}", "erro" if fora else "ok")
    return RedirectResponse(f"/importacao/lotes/{novo.id}", status_code=303)
