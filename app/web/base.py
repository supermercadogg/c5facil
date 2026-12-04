"""Peças comuns das telas: login do operador, avisos e tarefas em segundo plano."""

import asyncio
from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app import models as m
from app.auditoria import AuditorBanco
from app.conectores.consinco import Credencial, SessaoConsinco
from app.fontes.varejofacil import FonteVarejoFacil
from app.importacao.servico import (CODIGO_ACESSO_MAX, COMPLEMENTO_MAX, DESCRICAO_COMPLETA_MAX, DESCRICAO_REDUZIDA_MAX,
                                    NOME_FAMILIA_MAX)
from app.web.campos_api import CAMPOS_TELA

templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")
templates.env.globals["ROTULOS"] = m.ROTULOS
templates.env.globals["DESCRICAO_REDUZIDA_MAX"] = DESCRICAO_REDUZIDA_MAX
templates.env.globals["NOME_FAMILIA_MAX"] = NOME_FAMILIA_MAX
templates.env.globals["COMPLEMENTO_MAX"] = COMPLEMENTO_MAX
templates.env.globals["DESCRICAO_COMPLETA_MAX"] = DESCRICAO_COMPLETA_MAX
templates.env.globals["CODIGO_ACESSO_MAX"] = CODIGO_ACESSO_MAX
templates.env.globals["CAMPOS_API"] = CAMPOS_TELA
templates.env.globals["METODOS_CADASTRO"] = m.METODOS_CADASTRO


def _reais(valor) -> str:
    if not isinstance(valor, (int, float)):
        return "—"
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _data_br(valor) -> str:
    """"2026-11-11" -> "11/11/2026"; o que não for data volta como veio."""
    texto = str(valor or "")[:10]
    partes = texto.split("-")
    return "/".join(reversed(partes)) if len(partes) == 3 and all(p.isdigit() for p in partes) else texto


def _data_hora(valor, formato: str = "%d/%m/%Y %H:%M") -> str:
    """Data e hora gravadas no banco (UTC), no fuso do host."""
    return m.no_fuso_local(valor).strftime(formato) if valor else "—"


def _quantidade(valor) -> str:
    """12.0 -> "12"; 0.5 -> "0,5"."""
    if not isinstance(valor, (int, float)):
        return str(valor or "")
    return f"{valor:g}".replace(".", ",")


templates.env.filters["reais"] = _reais
templates.env.filters["data_br"] = _data_br
templates.env.filters["data_hora"] = _data_hora
templates.env.filters["quantidade"] = _quantidade


class PrecisaEntrar(Exception):
    pass


async def operador(request: Request) -> Credencial:
    credencial = request.app.state.sessoes.get(request.session.get("sid"))
    if credencial is None or credencial.vencida:
        raise PrecisaEntrar()
    return credencial


def consinco_de(request: Request, credencial: Credencial) -> SessaoConsinco:
    return request.app.state.consinco.sessao(credencial, AuditorBanco(request.app.state.fabrica))


def fonte(request: Request, nome: str, params: dict):
    """Fontes disponíveis. Novas fontes (CSV, XLS, SysPDV...) entram aqui."""
    if nome == "varejofacil":
        return FonteVarejoFacil(request.app.state.vf, loja_preco=int(params.get("precos_loja_vf") or 1))
    raise ValueError(f"fonte desconhecida: {nome}")


def avisar(request: Request, texto: str, tipo: str = "ok") -> None:
    request.session["aviso"] = {"tipo": tipo, "texto": texto}


def tela(request: Request, modelo: str, status_code: int = 200, **contexto):
    contexto.setdefault("usuario", request.app.state.sessoes.get(request.session.get("sid")))
    contexto["aviso"] = request.session.pop("aviso", None)
    return templates.TemplateResponse(request, modelo, contexto, status_code=status_code)


def em_segundo_plano(request: Request, corrotina) -> None:
    tarefas: set = request.app.state.tarefas
    tarefa = asyncio.create_task(corrotina)
    tarefas.add(tarefa)
    tarefa.add_done_callback(tarefas.discard)
