from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db
from app import models as m
from app.conectores.consinco import Credencial
from app.conectores.erros import ErroConector
from app.parametros import carregar
from app.importacao.servico import ler_chaves
from app.precos import servico
from app.web.base import avisar, consinco_de, em_segundo_plano, fonte, operador, tela

rotas = APIRouter(prefix="/precos")


@rotas.get("")
async def inicio(request: Request, _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    lotes = (await s.scalars(
        select(m.Lote).where(m.Lote.tipo == "precos").order_by(m.Lote.id.desc()).limit(20)
    )).all()
    return tela(request, "precos/inicio.html", lotes=lotes, params=await carregar(s))


@rotas.post("")
async def comparar(request: Request, codigos: str = Form(""), cred: Credencial = Depends(operador),
                   s: AsyncSession = Depends(db.sessao)):
    chaves = ler_chaves(codigos)
    if not chaves:
        avisar(request, "Cole pelo menos um código do Varejo Fácil, um por linha.", "erro")
        return RedirectResponse("/precos", status_code=303)
    lote = await servico.criar_lote(s, fonte="varejofacil", chaves=chaves, usuario=cred.usuario)
    params = await carregar(s)
    em_segundo_plano(request, servico.comparar(
        lote.id, fonte(request, lote.fonte, params), consinco_de(request, cred), request.app.state.fabrica
    ))
    return RedirectResponse(f"/precos/lotes/{lote.id}", status_code=303)


@rotas.get("/lotes/{lote_id}")
async def lote(request: Request, lote_id: int, _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    lote = await s.get(m.Lote, lote_id)
    if lote is None or lote.tipo != "precos":
        avisar(request, "Comparação não encontrada.", "erro")
        return RedirectResponse("/precos", status_code=303)
    propostas = (await s.scalars(
        select(m.Proposta).where(m.Proposta.lote_id == lote_id).order_by(m.Proposta.id)
    )).all()
    sem_comparacao = sum(1 for p in propostas if p.situacao == m.PENDENTE and not p.comparacao)
    return tela(request, "precos/lote.html", lote=lote, propostas=propostas, sem_comparacao=sem_comparacao)


@rotas.post("/lotes/{lote_id}/continuar")
async def continuar(request: Request, lote_id: int, cred: Credencial = Depends(operador),
                    s: AsyncSession = Depends(db.sessao)):
    lote = await s.get(m.Lote, lote_id)
    if lote and lote.tipo == "precos" and lote.situacao != "preparando":
        params = await carregar(s)
        em_segundo_plano(request, servico.comparar(
            lote.id, fonte(request, lote.fonte, params), consinco_de(request, cred), request.app.state.fabrica
        ))
    return RedirectResponse(f"/precos/lotes/{lote_id}", status_code=303)


@rotas.post("/lotes/{lote_id}/gravar")
async def gravar(request: Request, lote_id: int, cred: Credencial = Depends(operador),
                 s: AsyncSession = Depends(db.sessao)):
    """Cada item marcado é uma aprovação individual: é relido no Consinco e gravado sozinho."""
    form = await request.form()
    marcados = [int(v) for v in form.getlist("marcado") if str(v).isdigit()]
    if not marcados:
        avisar(request, "Marque pelo menos um item para gravar.", "erro")
        return RedirectResponse(f"/precos/lotes/{lote_id}", status_code=303)

    consinco = consinco_de(request, cred)
    gravados, problemas = 0, []
    for proposta_id in marcados:
        proposta = await s.get(m.Proposta, proposta_id)
        if proposta is None or proposta.lote_id != lote_id:
            continue
        texto = str(form.get(f"preco_{proposta_id}", "")).replace("R$", "").strip()
        if "," in texto:
            texto = texto.replace(".", "").replace(",", ".")
        try:
            await servico.gravar_preco(s, proposta, float(texto), consinco)
            gravados += proposta.situacao == m.GRAVADO
        except ValueError:
            problemas.append(f"{proposta.resumo}: preço “{form.get(f'preco_{proposta_id}')}” inválido")
        except ErroConector as e:
            problemas.append(f"{proposta.resumo}: {e.mensagem}")
            if "não está disponível" in e.mensagem:
                problemas = [e.mensagem]
                break
    if problemas:
        avisar(request, f"{gravados} gravado(s). Problemas: " + " | ".join(problemas[:10]), "erro")
    else:
        avisar(request, f"{gravados} preço(s) gravado(s).")
    return RedirectResponse(f"/precos/lotes/{lote_id}", status_code=303)
