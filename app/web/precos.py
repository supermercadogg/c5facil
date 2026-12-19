from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db
from app import models as m
from app.conectores.consinco import Credencial
from app.parametros import carregar
from app.importacao.servico import ler_chaves
from app.precos import servico
from app.web.base import avisar, consinco_de, em_segundo_plano, fonte, operador, tela

rotas = APIRouter(prefix="/precos")


@rotas.get("")
async def inicio(request: Request, _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    lotes = (await s.scalars(
        select(m.Lote).where(m.Lote.tipo == servico.TIPO_MANUAL).order_by(m.Lote.id.desc()).limit(20)
    )).all()
    return tela(request, "precos/inicio.html", lotes=lotes, params=await carregar(s))


@rotas.get("/sincronizacao")
async def sincronizacao(request: Request, _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    """Sincronização de preços: todos os produtos que já estão no Consinco."""
    lotes = (await s.scalars(
        select(m.Lote).where(m.Lote.tipo == servico.TIPO_TODOS).order_by(m.Lote.id.desc()).limit(20)
    )).all()
    return tela(request, "precos/sincronizacao.html", lotes=lotes, params=await carregar(s))


@rotas.post("/sincronizacao")
async def sincronizar(request: Request, cred: Credencial = Depends(operador), s: AsyncSession = Depends(db.sessao)):
    lote = await servico.criar_lote_todos(s, fonte="varejofacil", usuario=cred.usuario)
    if lote is None:
        avisar(request, "Já há uma sincronização de preços em andamento. Espere terminar.", "erro")
        return RedirectResponse("/precos/sincronizacao", status_code=303)
    params = await carregar(s)
    em_segundo_plano(request, servico.sincronizar_todos(
        lote.id, fonte(request, lote.fonte, params), consinco_de(request, cred), request.app.state.fabrica
    ))
    return RedirectResponse(f"/precos/lotes/{lote.id}", status_code=303)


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


async def _familias_da_copia(s: AsyncSession, propostas) -> dict[int, int]:
    """Família de cada produto comparado antes de 18/12/2026, quando a comparação ainda não guardava a família. Vem da
    cópia da Listagem (`catalogo_produto`), só para mostrar na tela; nenhuma gravação lê daqui."""
    ids = {c["id_produto"] for p in propostas if (c := p.comparacao) and c.get("id_produto") and not c.get("id_familia")}
    if not ids:
        return {}
    return dict((await s.execute(select(m.CatalogoProduto.id_produto, m.CatalogoProduto.id_familia)
                                 .where(m.CatalogoProduto.id_produto.in_(ids)))).all())


@rotas.get("/lotes/{lote_id}")
async def lote(request: Request, lote_id: int, situacao: str = "", _=Depends(operador),
               s: AsyncSession = Depends(db.sessao)):
    lote = await s.get(m.Lote, lote_id)
    if lote is None or lote.tipo not in servico.TIPOS:
        avisar(request, "Comparação não encontrada.", "erro")
        return RedirectResponse("/precos", status_code=303)
    todas = (await s.scalars(
        select(m.Proposta).where(m.Proposta.lote_id == lote_id).order_by(m.Proposta.id)
    )).all()
    contagem: dict[str, int] = {}
    for p in todas:
        contagem[p.situacao] = contagem.get(p.situacao, 0) + 1
    sem_comparacao = sum(1 for p in todas if p.situacao == m.PENDENTE and not p.comparacao)
    propostas = [p for p in todas if p.situacao == situacao] if situacao else todas
    return tela(request, "precos/lote.html", lote=lote, propostas=propostas, sem_comparacao=sem_comparacao,
                gravacao=_gravacoes(request).get(lote_id), familias=await _familias_da_copia(s, propostas),
                contagem=contagem, situacao=situacao, todos=lote.tipo == servico.TIPO_TODOS,
                nome=f"{'Sincronização' if lote.tipo == servico.TIPO_TODOS else 'Comparação'} {lote.id}")


@rotas.post("/lotes/{lote_id}/continuar")
async def continuar(request: Request, lote_id: int, cred: Credencial = Depends(operador),
                    s: AsyncSession = Depends(db.sessao)):
    lote = await s.get(m.Lote, lote_id)
    if lote and lote.tipo in servico.TIPOS and lote.situacao != "preparando":
        params = await carregar(s)
        em_segundo_plano(request, servico.comparar(
            lote.id, fonte(request, lote.fonte, params), consinco_de(request, cred), request.app.state.fabrica
        ))
    return RedirectResponse(f"/precos/lotes/{lote_id}", status_code=303)


# Campos do formulário da gravação: a caixa e o preço de cada linha. Uma sincronização de todos os produtos passa de
# mil linhas, e o Starlette recusa, por padrão, formulário com mais de mil campos.
MAX_CAMPOS = 20_000


def _gravacoes(request: Request) -> dict:
    return request.app.state.gravacoes_precos


@rotas.post("/lotes/{lote_id}/gravar")
async def gravar(request: Request, lote_id: int, cred: Credencial = Depends(operador),
                 s: AsyncSession = Depends(db.sessao)):
    """Cada item marcado é uma aprovação individual: é relido no Consinco e gravado sozinho, em segundo plano (com
    centenas de itens, a gravação leva minutos)."""
    form = await request.form(max_fields=MAX_CAMPOS)
    voltar = f"/precos/lotes/{lote_id}" + (f"?situacao={form.get('situacao')}" if form.get("situacao") else "")
    marcados = list(dict.fromkeys(int(v) for v in form.getlist("marcado") if str(v).isdigit()))
    if not marcados:
        avisar(request, "Marque pelo menos um item para gravar.", "erro")
        return RedirectResponse(voltar, status_code=303)
    andamento = _gravacoes(request).get(lote_id)
    if andamento and andamento.situacao == "andamento":
        avisar(request, "Já há uma gravação em andamento nesta comparação. Espere terminar.", "erro")
        return RedirectResponse(voltar, status_code=303)

    itens, invalidos = [], []
    for proposta_id in marcados:
        texto = str(form.get(f"preco_{proposta_id}", "")).replace("R$", "").strip()
        if "," in texto:
            texto = texto.replace(".", "").replace(",", ".")
        try:
            itens.append((proposta_id, float(texto)))
        except ValueError:
            proposta = await s.get(m.Proposta, proposta_id)
            invalidos.append(f"{proposta.resumo if proposta else proposta_id}: preço “{form.get(f'preco_{proposta_id}')}” inválido")
    if invalidos:
        avisar(request, "Nada foi gravado. Corrija o preço e grave de novo: " + " | ".join(invalidos[:10]), "erro")
        return RedirectResponse(voltar, status_code=303)

    gravacao = servico.Gravacao(total=len(itens))
    _gravacoes(request)[lote_id] = gravacao
    em_segundo_plano(request, servico.gravar_marcados(lote_id, itens, consinco_de(request, cred),
                                                      request.app.state.fabrica, gravacao))
    return RedirectResponse(voltar, status_code=303)
