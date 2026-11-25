from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db
from app import models as m
from app.parametros import PADROES, TIPOS_EQUIVALENCIA
from app.web.base import avisar, operador, tela

rotas = APIRouter(prefix="/configuracoes")


@rotas.get("")
async def configuracoes(request: Request, _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    # Só os parâmetros em uso: um que saiu do código (ex.: familia_agrupar_pela_origem) fica no banco, mas não aparece.
    parametros = (await s.scalars(select(m.Parametro).where(m.Parametro.chave.in_(PADROES))
                                  .order_by(m.Parametro.chave))).all()
    equivalencias = (await s.scalars(
        select(m.Equivalencia).order_by(m.Equivalencia.tipo, m.Equivalencia.valor_fonte)
    )).all()
    return tela(request, "config/index.html", parametros=parametros, equivalencias=equivalencias,
                tipos=TIPOS_EQUIVALENCIA)


@rotas.post("")
async def salvar(request: Request, _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    form = await request.form()
    for p in (await s.scalars(select(m.Parametro))).all():
        if p.chave in form and p.chave in PADROES:
            p.valor = str(form[p.chave]).strip()
    await s.commit()
    avisar(request, "Configurações salvas.")
    return RedirectResponse("/configuracoes", status_code=303)


@rotas.post("/equivalencias")
async def nova_equivalencia(request: Request, tipo: str = Form(...), valor_fonte: str = Form(...),
                            valor_consinco: str = Form(...), descricao: str = Form(""), fonte: str = Form("varejofacil"),
                            _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    if tipo not in TIPOS_EQUIVALENCIA or not valor_fonte.strip() or not valor_consinco.strip():
        avisar(request, "Preencha o tipo, o valor da origem e o valor no Consinco.", "erro")
        return RedirectResponse("/configuracoes", status_code=303)
    existente = await s.scalar(select(m.Equivalencia).where(
        m.Equivalencia.tipo == tipo, m.Equivalencia.fonte == fonte, m.Equivalencia.valor_fonte == valor_fonte.strip()))
    if existente:
        existente.valor_consinco, existente.descricao = valor_consinco.strip(), descricao.strip()
    else:
        s.add(m.Equivalencia(tipo=tipo, fonte=fonte, valor_fonte=valor_fonte.strip(),
                             valor_consinco=valor_consinco.strip(), descricao=descricao.strip()))
    await s.commit()
    avisar(request, "Equivalência salva.")
    return RedirectResponse("/configuracoes", status_code=303)


@rotas.post("/equivalencias/{equivalencia_id}/remover")
async def remover_equivalencia(request: Request, equivalencia_id: int, _=Depends(operador),
                               s: AsyncSession = Depends(db.sessao)):
    """Remove só a regra de de-para local (pedido explícito do operador); não toca no Consinco nem no VF."""
    equivalencia = await s.get(m.Equivalencia, equivalencia_id)
    if equivalencia:
        await s.delete(equivalencia)
        await s.commit()
        avisar(request, "Equivalência removida.")
    return RedirectResponse("/configuracoes", status_code=303)
