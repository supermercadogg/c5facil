"""Análise cadastral (docs/analise-cadastral.md), primeira entrega: as críticas por regra sobre a cópia do Consinco
da Listagem (`catalogo_*`) e o índice das notas de entrada (`nfe_*`). Só críticas e recomendações: o módulo não tem
nenhuma rota de escrita no Consinco, e a equipe corrige na tela de lá.

Cada rodada calcula as críticas de novo e acerta as que já estão no banco:
- crítica nova entra aberta;
- a que continua igual fica como está (aberta, aceita ou rejeitada: rejeitada não volta enquanto o dado for o mesmo);
- a que sumiu (o dado mudou no Consinco) fica corrigida.
"""

import asyncio
import hashlib
import logging
from collections import Counter, defaultdict

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import models as m
from app.analise import regras
from app.parametros import carregar

log = logging.getLogger(__name__)
_trava = asyncio.Lock()  # uma rodada por vez
ACOES = {"aceitar": m.ACHADO_ACEITO, "rejeitar": m.ACHADO_REJEITADO, "reabrir": m.ACHADO_ABERTO}


def chave(a: regras.Achado) -> str:
    return hashlib.sha256(f"{a.alvo}|{a.alvo_id}|{a.regra}|{a.valor}".encode()).hexdigest()


def _ean(codigo) -> str:
    return str(codigo or "").strip().lstrip("0")


def _codigo_fornecedor(c: dict) -> regras.CodigoFornecedor:
    # A cópia de antes de 14/12/2026 não tem o CNPJ do código F: raiz None (desconhecida).
    raiz = regras.raiz_do_codigo(c["fornecedor"]) if "fornecedor" in c else None
    return regras.CodigoFornecedor(codigo=str(c.get("codigo") or ""), raiz=raiz, embalagem=str(c.get("embalagem") or "1"))


async def _dados(s: AsyncSession):
    familias = [
        regras.Familia(id=f.id_familia, nome=f.nome or "", marca=f.marca or "", ncm=f.ncm or "", cest=f.cest or "",
                       csts=(f.cst_pis_entrada, f.cst_cofins_entrada, f.cst_pis_saida, f.cst_cofins_saida),
                       natureza=f.natureza_receita or "",
                       tributacoes=tuple(sorted(str(t.get("id") if isinstance(t, dict) else t)
                                                for t in (f.tributacoes or []))),
                       fornecedores=[regras.Fornecedor(regras._so_digitos(x.get("documento")), x.get("nome") or "",
                                                       bool(x.get("principal"))) for x in (f.fornecedores or [])],
                       embalagens=[str(e.get("qtd")) for e in (f.embalagens or []) if e.get("qtd")])
        for f in (await s.scalars(select(m.CatalogoFamilia).order_by(m.CatalogoFamilia.id_familia))).all()]
    produtos = [
        regras.Produto(id=p.id_produto, id_familia=p.id_familia, completa=p.descricao_completa or "",
                       reduzida=p.descricao_reduzida or "", preco=p.preco,
                       eans=[_ean(c.get("codigo")) for c in (p.codigos or []) if c.get("tipo") == "E" and _ean(c.get("codigo"))],
                       codigos_fornecedor=[_codigo_fornecedor(c) for c in (p.codigos or []) if c.get("tipo") == "F"])
        for p in (await s.scalars(select(m.CatalogoProduto).order_by(m.CatalogoProduto.id_produto))).all()]
    procurados = {e for p in produtos for e in p.eans}
    ncm_das_notas: dict[str, Counter] = defaultdict(Counter)
    entradas_por_ean: dict[str, list[regras.Entrada]] = defaultdict(list)
    if procurados:
        itens = await s.execute(
            select(m.NfeItem.ean, m.NfeItem.ean_tributado, m.NfeItem.ncm, m.NfeItem.codigo, m.NfeArquivo.data_emissao,
                   m.NfeArquivo.emitente_documento, m.NfeArquivo.emitente_nome)
            .join(m.NfeArquivo, m.NfeArquivo.id == m.NfeItem.arquivo_id).where(m.NfeArquivo.situacao == "nota"))
        for ean, ean_tributado, ncm, codigo, data, documento, nome in itens.all():
            achados = {_ean(ean), _ean(ean_tributado)} & procurados
            if not achados:
                continue
            entrada = regras.Entrada(data=data or "", documento=regras._so_digitos(documento), nome=nome or "",
                                     codigo=codigo or "", ncm=regras._so_digitos(ncm))
            for e in achados:
                entradas_por_ean[e].append(entrada)
                if entrada.ncm:
                    ncm_das_notas[e][entrada.ncm] += 1
    return familias, produtos, ncm_das_notas, entradas_por_ean


async def analisar(fabrica: async_sessionmaker[AsyncSession], usuario: str) -> m.AnaliseRodada:
    """Uma rodada sobre o catálogo inteiro. Só lê a cópia local e grava os achados no banco do C5Facil."""
    async with _trava:
        async with fabrica() as s:
            rodada = m.AnaliseRodada(iniciado_por=usuario)
            s.add(rodada)
            await s.commit()
            try:
                params = await carregar(s)
                familias, produtos, ncm_das_notas, entradas = await _dados(s)
                calculados = {chave(a): a for a in regras.criticar(
                    familias, produtos, str(params.get("marca_padrao") or ""), ncm_das_notas, entradas)}
                existentes = {a.chave: a for a in (await s.scalars(
                    select(m.AnaliseAchado).where(m.AnaliseAchado.origem == "regra"))).all()}
                agora = m.agora()
                novos = corrigidos = 0
                for k, a in calculados.items():
                    achado = existentes.get(k)
                    if achado is None:
                        s.add(m.AnaliseAchado(chave=k, alvo=a.alvo, alvo_id=a.alvo_id, regra=a.regra,
                                              gravidade=a.gravidade, texto=a.texto, sugestao=a.sugestao, valor=a.valor,
                                              evidencias=a.evidencias or None, origem="regra", visto_em=agora))
                        novos += 1
                        continue
                    achado.gravidade, achado.texto, achado.sugestao = a.gravidade, a.texto, a.sugestao
                    achado.evidencias, achado.visto_em = a.evidencias or None, agora
                    if achado.situacao == m.ACHADO_CORRIGIDO:  # o dado voltou a ser o criticado
                        achado.situacao, achado.decidido_por, achado.decidido_em = m.ACHADO_ABERTO, None, None
                for k, achado in existentes.items():
                    if k not in calculados and achado.situacao in (m.ACHADO_ABERTO, m.ACHADO_ACEITO):
                        achado.situacao, achado.decidido_em, achado.decidido_por = m.ACHADO_CORRIGIDO, agora, None
                        corrigidos += 1
                rodada.novos, rodada.corrigidos = novos, corrigidos
                rodada.abertos = sum(1 for k in calculados
                                     if k not in existentes or existentes[k].situacao == m.ACHADO_ABERTO)
                rodada.situacao, rodada.concluido_em = "pronto", m.agora()
                rodada.mensagem = (f"{len(familias)} família(s) e {len(produtos)} produto(s) analisados: "
                                   f"{novos} crítica(s) nova(s), {corrigidos} corrigida(s), {rodada.abertos} aberta(s).")
                await s.commit()
            except Exception:
                log.exception("análise cadastral")
                await s.rollback()
                rodada = await s.get(m.AnaliseRodada, rodada.id)
                rodada.situacao, rodada.concluido_em = "erro", m.agora()
                rodada.mensagem = ("A análise parou por um erro inesperado do C5Facil. As críticas continuam as da "
                                   "rodada anterior. Tente de novo; se repetir, avise o suporte.")
                await s.commit()
            await s.refresh(rodada)  # para ler depois de fechar a sessão
            return rodada


async def ultima_rodada(s: AsyncSession) -> m.AnaliseRodada | None:
    return await s.scalar(select(m.AnaliseRodada).order_by(m.AnaliseRodada.id.desc()).limit(1))


async def decidir(s: AsyncSession, achado_id: int, acao: str, usuario: str, motivo: str = "") -> m.AnaliseAchado:
    """Aceitar (a corrigir na tela do Consinco), rejeitar (com o motivo) ou reabrir. Só no C5Facil."""
    achado = await s.get(m.AnaliseAchado, achado_id)
    if achado is None:
        raise ValueError("Esta crítica não existe mais. Recarregue a página.")
    if acao not in ACOES:
        raise ValueError("Ação desconhecida.")
    if achado.situacao == m.ACHADO_CORRIGIDO:
        raise ValueError("Esta crítica já foi corrigida no Consinco e não precisa de decisão.")
    if acao == "rejeitar" and not motivo.strip():
        raise ValueError("Diga por que a crítica não vale: o motivo ajuda as próximas decisões.")
    achado.situacao = ACOES[acao]
    achado.decidido_por, achado.decidido_em = (usuario, m.agora()) if acao != "reabrir" else (None, None)
    achado.motivo = motivo.strip() if acao == "rejeitar" else ""
    await s.commit()
    return achado


def _linha(a: m.AnaliseAchado, familias: dict, produtos: dict) -> dict:
    if a.alvo == "familia":
        f = familias.get(a.alvo_id)
        alvo, nome, familia = f"Família {a.alvo_id}", (f.nome if f else ""), a.alvo_id
    else:
        p = produtos.get(a.alvo_id)
        alvo, nome, familia = f"Produto {a.alvo_id}", (p.descricao_completa if p else ""), (p.id_familia if p else None)
    return {"id": a.id, "alvo": alvo, "alvo_tipo": a.alvo, "alvo_id": a.alvo_id, "nome": nome, "familia": familia,
            "regra": a.regra, "regra_nome": regras.REGRAS.get(a.regra, a.regra),
            "gravidade": "Crítica" if a.gravidade == regras.CRITICA else "Aviso",
            "texto": a.texto, "sugestao": a.sugestao or "", "situacao": a.situacao,
            "situacao_nome": m.ROTULOS_ACHADO.get(a.situacao, a.situacao),
            "decidido": " ".join(x for x in (a.decidido_por or "",
                                             m.no_fuso_local(a.decidido_em).strftime("%Y-%m-%d %H:%M")
                                             if a.decidido_em else "") if x),
            "motivo": a.motivo or ""}


async def linhas(s: AsyncSession) -> list[dict]:
    familias = {f.id_familia: f for f in (await s.scalars(select(m.CatalogoFamilia))).all()}
    produtos = {p.id_produto: p for p in (await s.scalars(select(m.CatalogoProduto))).all()}
    achados = (await s.scalars(select(m.AnaliseAchado).order_by(m.AnaliseAchado.alvo, m.AnaliseAchado.alvo_id,
                                                                m.AnaliseAchado.id))).all()
    return [_linha(a, familias, produtos) for a in achados]


async def abertas_por_alvo(s: AsyncSession) -> dict[tuple[str, int], int]:
    """Quantas críticas abertas cada família e cada produto têm (coluna da Listagem)."""
    linhas_ = await s.execute(select(m.AnaliseAchado.alvo, m.AnaliseAchado.alvo_id, func.count())
                              .where(m.AnaliseAchado.situacao == m.ACHADO_ABERTO)
                              .group_by(m.AnaliseAchado.alvo, m.AnaliseAchado.alvo_id))
    return {(alvo, alvo_id): n for alvo, alvo_id, n in linhas_.all()}
