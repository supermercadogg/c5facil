import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.sessions import SessionMiddleware

from app import db
from app import models as m
from app.config import configuracao
from app.conectores.consinco import Consinco, Credencial
from app.conectores.erros import ErroConector, SessaoExpirada
from app.conectores.varejofacil import VarejoFacil
from app.listagem.servico import marcar_interrompidas
from app.nfe import repositorio as nfe
from app.parametros import semear
from app.web import analise as rotas_analise
from app.web import config as rotas_config
from app.web import importacao as rotas_importacao
from app.web import lista as rotas_lista
from app.web import listagem as rotas_listagem
from app.web import precos as rotas_precos
from app.web.base import PrecisaEntrar, avisar, operador, tela

logging.basicConfig(level=logging.INFO)


def criar_app(*, vf: VarejoFacil | None = None, consinco: Consinco | None = None, database_url: str | None = None,
              pasta_nfe: str | None = None) -> FastAPI:
    cfg = configuracao()

    @asynccontextmanager
    async def ciclo(app: FastAPI):
        app.state.fabrica = db.iniciar(database_url or cfg.database_url)
        await db.criar_tabelas()
        async with app.state.fabrica() as s:
            await semear(s)
            await marcar_interrompidas(s)
            await nfe.marcar_interrompidas(s)
        app.state.vf = vf or VarejoFacil(
            cfg.vf_url, api_key=cfg.vf_api_key, usuario=cfg.vf_usuario, senha=cfg.vf_senha,
            timeout=cfg.timeout_segundos, tentativas=cfg.tentativas_leitura,
            simultaneas=cfg.vf_consultas_simultaneas,
        )
        app.state.consinco = consinco or Consinco(
            auth_url=cfg.consinco_auth_url, cadastros_url=cfg.consinco_cadastros_url,
            produtos_url=cfg.consinco_produtos_url, precificacao_url=cfg.consinco_precificacao_url,
            empresa=cfg.consinco_empresa,
            timeout=cfg.timeout_segundos, tentativas=cfg.tentativas_leitura,
        )
        app.state.timeout = cfg.timeout_segundos
        app.state.pasta_nfe = pasta_nfe or cfg.nfe_xml_pasta
        app.state.sessoes: dict[str, Credencial] = {}
        app.state.tarefas = set()
        app.state.travas_lista = {}  # uma preparação de cada vez por lista (app/lista/servico.py)
        app.state.tarefas_lista = {}  # conferências em segundo plano da Lista de importação
        app.state.gravacoes_precos = {}  # gravação dos preços marcados, por lote (app/precos/servico.py)
        yield
        await app.state.vf.fechar()
        await app.state.consinco.fechar()
        await db.encerrar()

    app = FastAPI(title="C5Facil", lifespan=ciclo)
    app.add_middleware(SessionMiddleware, secret_key=cfg.chave_sessao, session_cookie="c5facil", same_site="lax")
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

    @app.exception_handler(PrecisaEntrar)
    async def _precisa_entrar(request: Request, _):
        return RedirectResponse(f"/entrar?volta={request.url.path}", status_code=303)

    @app.exception_handler(SessaoExpirada)
    async def _sessao_expirada(request: Request, exc: SessaoExpirada):
        request.app.state.sessoes.pop(request.session.pop("sid", None), None)
        avisar(request, exc.mensagem, "erro")
        return RedirectResponse("/entrar", status_code=303)

    @app.exception_handler(ErroConector)
    async def _erro_conector(request: Request, exc: ErroConector):
        avisar(request, exc.mensagem, "erro")
        return RedirectResponse(request.headers.get("referer") or "/", status_code=303)

    @app.get("/")
    async def inicio(request: Request, _=Depends(operador)):
        return tela(request, "inicio.html")

    @app.get("/entrar")
    async def entrar_form(request: Request, volta: str = "/"):
        return tela(request, "entrar.html", volta=volta, usuario=None)

    @app.post("/entrar")
    async def entrar(request: Request, usuario: str = Form(...), senha: str = Form(...), volta: str = Form("/")):
        try:
            credencial = await request.app.state.consinco.entrar(usuario.strip(), senha)
        except ErroConector as e:
            return tela(request, "entrar.html", status_code=401, volta=volta, usuario=None, erro=e.mensagem, nome=usuario)
        sid = secrets.token_urlsafe(32)
        request.app.state.sessoes[sid] = credencial
        request.session["sid"] = sid
        return RedirectResponse(volta if volta.startswith("/") else "/", status_code=303)

    @app.post("/sair")
    async def sair(request: Request):
        request.app.state.sessoes.pop(request.session.pop("sid", None), None)
        return RedirectResponse("/entrar", status_code=303)

    @app.get("/auditoria")
    async def auditoria(request: Request, ref: str = "", _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
        consulta = select(m.Auditoria).order_by(m.Auditoria.id.desc()).limit(200)
        if ref:
            consulta = consulta.where(m.Auditoria.referencia == ref)
        return tela(request, "auditoria.html", registros=(await s.scalars(consulta)).all(), ref=ref)

    app.include_router(rotas_importacao.rotas)
    app.include_router(rotas_lista.rotas)
    app.include_router(rotas_precos.rotas)
    app.include_router(rotas_listagem.rotas)
    app.include_router(rotas_analise.rotas)
    app.include_router(rotas_config.rotas)
    return app


app = criar_app()
