"""Telas da Lista de importação (docs/lista-importacao.md): a lista e a planilha de revisão."""

import asyncio

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db
from app import models as m
from app.conectores.consinco import Credencial
from app.conectores.erros import ErroConector, SessaoExpirada
from app.fontes.base import item_de
from app.importacao import servico as importacao
from app.lista import servico as lista
from app.nfe import repositorio as nfe
from app.parametros import carregar
from app.web.base import avisar, consinco_de, em_segundo_plano, fonte, operador, tela, templates
from app.web.importacao import CAMPOS, preparar_e_ler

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
                colunas=lista.COLUNAS, rotulos=lista.ROTULOS, maximo=lista.MAX_PLANILHA,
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


@rotas.post("/migrar")
async def migrar(request: Request, ids: str = Form(""), cred: Credencial = Depends(operador),
                 s: AsyncSession = Depends(db.sessao)):
    """Lê de novo do VF e confere no Consinco os marcados (e os grupos deles), e abre a planilha."""
    lote = await _lote(s, cred)
    escolhidos = lista.expandir_grupos(await lista.propostas(s, lote), _ids(ids))
    if not escolhidos:
        avisar(request, "Marque os itens que quer migrar.", "erro")
        return RedirectResponse(URL, status_code=303)
    if len(escolhidos) > lista.MAX_PLANILHA:
        avisar(request, f"A planilha abre no máximo {lista.MAX_PLANILHA} itens de cada vez, e os marcados são "
                        f"{len(escolhidos)} (contando os grupos de família inteiros). Marque menos.", "erro")
        return RedirectResponse(URL, status_code=303)
    tarefa = _iniciar_tarefa(request, lote, cred, await carregar(s), escolhidos, "migrar")
    return RedirectResponse(f"{URL}/revisao?ids={','.join(map(str, escolhidos))}&tarefa={tarefa.id}", status_code=303)


@rotas.get("/tarefas/{tarefa_id}")
async def tarefa(request: Request, tarefa_id: str, _=Depends(operador)):
    andamento = request.app.state.tarefas_lista.get(tarefa_id)
    return JSONResponse(andamento.para_tela() if andamento else {"situacao": "pronto", "mensagem": ""})


@rotas.get("/revisao")
async def revisao(request: Request, ids: str = "", tarefa: str = "", cred: Credencial = Depends(operador),
                  s: AsyncSession = Depends(db.sessao)):
    lote = await _lote(s, cred)
    escolhidos = lista.expandir_grupos(await lista.propostas(s, lote), _ids(ids))[:lista.MAX_PLANILHA * 2]
    andamento = request.app.state.tarefas_lista.get(tarefa)
    if andamento and andamento.situacao == "andamento":
        return tela(request, "importacao/revisao.html", lote=lote, aguardando=andamento, linhas=[], ids=ids)
    if andamento and andamento.mensagem:
        avisar(request, andamento.mensagem, "erro")
    params = await carregar(s)
    linhas = await lista.planilha(s, lote, escolhidos, fonte(request, lote.fonte, params), consinco_de(request, cred))
    return tela(request, "importacao/revisao.html", lote=lote, aguardando=None, linhas=linhas, ids=ids, params=params,
                gravacao_preco=importacao.precos.gravacao_ligada(params), campos_familia=lista.CAMPOS_FAMILIA)


async def _da_lista(s: AsyncSession, proposta_id: int) -> m.Proposta:
    p = await s.get(m.Proposta, proposta_id)
    lote = await s.get(m.Lote, p.lote_id) if p else None
    if p is None or lote is None or lote.tipo != lista.TIPO:
        raise ErroConector("Este item não está mais na Lista de importação. Atualize a página.")
    return p


def _linha_json(p: m.Proposta, **extra) -> dict:
    pendentes = importacao.ajustes_pendentes(p)
    chave = lista.situacao(p)
    return {"id": p.id, "situacao": chave, "rotulo": lista.ROTULOS[chave], "mensagem": p.mensagem or "",
            "id_consinco": p.id_consinco, "id_familia": lista.familia_no_consinco(p),
            "pendentes": [f"{k} ({v})" for k, v in pendentes.items()],
            "migrado": p.situacao in lista.MIGRADOS, **extra}


def _sessao_expirada(request: Request, e: SessaoExpirada) -> JSONResponse:
    """Como na tela comum: a sessão do Consinco acabou, então a do C5Facil também."""
    request.app.state.sessoes.pop(request.session.pop("sid", None), None)
    return JSONResponse({"ok": False, "tipo": "erro", "mensagem": e.mensagem, "sessao": True}, status_code=401)


def _campos_do_form(form) -> dict:
    return {c: str(form.get(c, "")).strip() for c in CAMPOS}


@rotas.post("/propostas/{proposta_id}/rascunho")
async def rascunho(request: Request, proposta_id: int, _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    try:
        p = await _da_lista(s, proposta_id)
        await lista.salvar_rascunho(s, p, _campos_do_form(await request.form()))
    except ErroConector as e:
        return JSONResponse({"ok": False, "mensagem": e.mensagem}, status_code=409)
    return JSONResponse({"ok": True})


@rotas.post("/propostas/{proposta_id}/aprovar")
async def aprovar(request: Request, proposta_id: int, cred: Credencial = Depends(operador),
                  s: AsyncSession = Depends(db.sessao)):
    """Botão "Aprovar" de uma linha: grava só este produto. Responde em JSON para a planilha atualizar a linha."""
    p = None
    try:
        p = await _da_lista(s, proposta_id)
        await lista.aprovar(s, p, _campos_do_form(await request.form()), consinco_de(request, cred), FONTE)
    except importacao.ErroValidacao as e:
        return JSONResponse({**_linha_json(p), "tipo": "erro", "erros": e.erros,
                             "mensagem": "Corrija o que está marcado na linha. Nada foi gravado."}, status_code=422)
    except importacao.JaNaLista as e:  # o item saiu da lista: o produto dele já estava em outra linha
        return JSONResponse({"tipo": "erro", "erros": {}, "mensagem": e.mensagem.replace(", aberto agora", "")},
                            status_code=409)
    except SessaoExpirada as e:
        return _sessao_expirada(request, e)
    except ErroConector as e:
        if p is None:
            return JSONResponse({"tipo": "erro", "erros": {}, "mensagem": e.mensagem}, status_code=409)
        await s.refresh(p)
        return JSONResponse({**_linha_json(p), "tipo": "erro", "erros": {}, "mensagem": e.mensagem}, status_code=409)
    await s.refresh(p)
    ok = p.situacao in lista.MIGRADOS
    tipo = "ok" if ok and not importacao.ajustes_pendentes(p) else ("aviso" if ok else "erro")
    return JSONResponse({**_linha_json(p), "tipo": tipo, "erros": {}})


@rotas.post("/propostas/{proposta_id}/rejeitar")
async def rejeitar(request: Request, proposta_id: int, cred: Credencial = Depends(operador),
                   s: AsyncSession = Depends(db.sessao)):
    try:
        p = await _da_lista(s, proposta_id)
        await importacao.rejeitar(s, p, cred.usuario)
    except ErroConector as e:
        return JSONResponse({"tipo": "erro", "mensagem": e.mensagem}, status_code=409)
    return JSONResponse({**_linha_json(p, mensagem="Não migrar. Nada foi gravado."), "tipo": "ok"})


@rotas.post("/propostas/{proposta_id}/reabrir")
async def reabrir(request: Request, proposta_id: int, cred: Credencial = Depends(operador),
                  s: AsyncSession = Depends(db.sessao)):
    try:
        p = await _da_lista(s, proposta_id)
        await importacao.reabrir(s, p, cred.usuario)
    except ErroConector as e:
        return JSONResponse({"tipo": "erro", "mensagem": e.mensagem}, status_code=409)
    return JSONResponse({**_linha_json(p), "tipo": "ok"})


@rotas.post("/grupo")
async def grupo(request: Request, acao: str = Form(""), ids: str = Form(""), cred: Credencial = Depends(operador),
                s: AsyncSession = Depends(db.sessao)):
    """Botões "Mesma família", "Separar" e "Tornar líder". Só mudam rascunhos; nada vai ao Consinco."""
    lote = await _lote(s, cred)
    escolhidos = _ids(ids)
    origem, consinco = fonte(request, lote.fonte, await carregar(s)), consinco_de(request, cred)
    try:
        if acao == "juntar":
            texto = await lista.juntar(s, lote, escolhidos, origem, consinco)
        elif acao == "separar":
            texto = await lista.separar(s, lote, escolhidos, origem, consinco)
        elif acao == "lider" and escolhidos:
            texto = await lista.tornar_lider(s, lote, escolhidos[0], origem, consinco)
        else:
            return JSONResponse({"ok": False, "mensagem": "Ação desconhecida."}, status_code=400)
    except importacao.ErroValidacao as e:
        return JSONResponse({"ok": False, "mensagem": " ".join(e.erros.values())}, status_code=422)
    except SessaoExpirada as e:
        return _sessao_expirada(request, e)
    except ErroConector as e:
        return JSONResponse({"ok": False, "mensagem": e.mensagem}, status_code=409)
    avisar(request, texto)
    return JSONResponse({"ok": True, "mensagem": texto})


@rotas.get("/propostas/{proposta_id}/origem", response_class=HTMLResponse)
async def origem(request: Request, proposta_id: int, _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    """Pedaço de tela com o quadro "Como está no Varejo Fácil" e as notas dos fornecedores (painel da planilha)."""
    p = await s.get(m.Proposta, proposta_id)
    if p is None:
        return HTMLResponse("<p>Este item não existe mais.</p>")
    notas = await nfe.dos_fornecedores(s, item_de(p.dados_fonte)) if p.dados_fonte else None
    return templates.TemplateResponse(request, "importacao/_origem.html", {
        "item": p.dados_fonte or {}, "notas_fornecedores": notas, "params": await carregar(s), "proposta": p})
