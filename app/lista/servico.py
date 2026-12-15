"""Lista de importação (docs/lista-importacao.md): o que migrar da origem e o que já foi.

A lista é um lote permanente (tipo "lista"), um por fonte, e cada produto é uma proposta dele. A preparação, a tela de
um item e a gravação são as da importação (app/importacao/servico.py). Aqui ficam o que é só da lista: adicionar e
deletar, conferir e reler, as linhas da tela e a escolha dos marcados que vão para um lote de importação.

Nada daqui grava no Consinco."""

import asyncio
import logging
import secrets
import time
from dataclasses import asdict, dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import models as m
from app.conectores.consinco import SessaoConsinco
from app.conectores.erros import ErroConector, FalhaGeral, SessaoExpirada
from app.fontes.base import FonteProdutos, item_de
from app.importacao import estruturais
from app.importacao import servico as importacao
from app.importacao.servico import no_consinco

log = logging.getLogger(__name__)

TIPO = importacao.TIPO_LISTA
MAX_LOTE = 1000  # itens por lote de importação gerado da lista (o que a tela do lote mostra)
PARALELO = importacao.PARALELO

# Situação de cada item na lista (o que o operador vê), a partir da situação da proposta.
ROTULOS = {
    "lendo": "Lendo no Varejo Fácil…",
    "nao_lido": "Não lido",
    "a_migrar": "A migrar",
    "migrado": "Migrado",
    "falta_completar": "Migrado, falta completar",
    "nao_esta_no_vf": "Não está no VF",
    "repetido": "Repetido na lista",  # só itens de antes de 10/12/2026: hoje o repetido sai da lista
    "inconsistente": "Inconsistente",
    "gravando": "Gravando…",
    "recusado": "Recusado pelo Consinco",
    "verificar": "Conferir antes de tentar de novo",
    "nao_migrar": "Não migrar",
}
MIGRADOS = (m.GRAVADO, m.JA_CADASTRADO)
# Não sai da lista: o que já foi migrado (a lista é o registro) e o que tem escrita em andamento ou incerta.
NAO_DELETA = (m.GRAVADO, m.JA_CADASTRADO, m.GRAVANDO, m.VERIFICAR)


def situacao(p: m.Proposta, preparando: bool = False) -> str:
    if p.situacao == m.PENDENTE and p.dados_fonte is None:
        return "lendo" if preparando else "nao_lido"
    if p.situacao == m.GRAVADO:
        return "falta_completar" if importacao.ajustes_pendentes(p) else "migrado"
    return {m.PENDENTE: "a_migrar", m.JA_CADASTRADO: "migrado", m.NAO_ENCONTRADO: "nao_esta_no_vf",
            m.REPETIDO: "repetido", m.INCONSISTENTE: "inconsistente", m.GRAVANDO: "gravando", m.FALHA: "recusado",
            m.VERIFICAR: "verificar", m.REJEITADO: "nao_migrar"}.get(p.situacao, "a_migrar")


def familia_no_consinco(p: m.Proposta):
    """A família do produto no Consinco, só para mostrar (gravações leem no Consinco)."""
    if p.id_familia:
        return p.id_familia
    aprovada = p.aprovada or {}
    return aprovada.get("seq_familia") or (aprovada.get("payload") or {}).get("seqFamilia")


# --- o lote da lista ---

async def lote_da_lista(s: AsyncSession, fonte: str, usuario: str) -> m.Lote:
    lote = await s.scalar(select(m.Lote).where(m.Lote.tipo == TIPO, m.Lote.fonte == fonte).order_by(m.Lote.id))
    if lote is None:
        lote = m.Lote(tipo=TIPO, fonte=fonte, criado_por=usuario, situacao="pronto")
        s.add(lote)
        await s.commit()
    return lote


async def propostas(s: AsyncSession, lote: m.Lote) -> list[m.Proposta]:
    return list((await s.scalars(select(m.Proposta).where(m.Proposta.lote_id == lote.id).order_by(m.Proposta.id))).all())


async def adicionar(s: AsyncSession, lote: m.Lote, chaves: list[str], usuario: str) -> tuple[int, int]:
    """Põe na lista os códigos que ainda não estão (pelo código como foi colado). Devolve (novos, já estavam). O que
    só se mostra repetido depois da leitura da origem (EAN de um produto que já está) sai da lista na preparação."""
    existentes = set((await s.scalars(select(m.Proposta.chave_fonte).where(m.Proposta.lote_id == lote.id))).all())
    novas = [c for c in chaves if c not in existentes]
    agora = m.agora()
    for chave in novas:
        s.add(m.Proposta(lote_id=lote.id, chave_fonte=chave, adicionado_por=usuario, adicionado_em=agora))
    await s.flush()
    lote.total = await _contar(s, lote.id)
    await s.commit()
    return len(novas), len(chaves) - len(novas)


async def _contar(s: AsyncSession, lote_id: int) -> int:
    return await s.scalar(select(func.count()).select_from(m.Proposta).where(m.Proposta.lote_id == lote_id))


async def preparar(lote_id: int, fonte: FonteProdutos, consinco: SessaoConsinco,
                   fabrica: async_sessionmaker[AsyncSession], trava: asyncio.Lock) -> None:
    """Lê na origem e confere no Consinco os itens que ainda não foram lidos. Uma preparação de cada vez: a que chega
    durante outra espera e depois lê o que ficou (inclusive os códigos colados nesse meio tempo)."""
    async with trava:
        async with fabrica() as s:
            lote = await s.get(m.Lote, lote_id)
            lote.total = await _contar(s, lote_id)
            await s.commit()
        await importacao.preparar_lote(lote_id, fonte, consinco, fabrica)  # também lê os dados dos migrados


# --- deletar ---

async def deletar(s: AsyncSession, lote: m.Lote, ids: list[int]) -> tuple[int, list[str]]:
    """Tira os itens da lista, só no C5Facil (nunca mexe no Consinco nem na origem). Devolve (quantos saíram, o que
    não pôde sair e por quê)."""
    todas = await propostas(s, lote)
    por_id = {p.id: p for p in todas}
    removidas, bloqueadas = [], []
    for id_ in ids:
        p = por_id.get(id_)
        if p is None:
            continue
        if p.situacao in NAO_DELETA:
            bloqueadas.append(f"{p.chave_fonte} ({ROTULOS[situacao(p)]})")
        elif estruturais.iniciado(p.aprovada):
            bloqueadas.append(f"{p.chave_fonte} (cadastro pelo CadastrosEstruturais começado: parte já está no Consinco)")
        else:
            removidas.append(p)
    for p in removidas:
        await s.delete(p)
    await s.flush()
    lote.total = await _contar(s, lote.id)
    await s.commit()
    return len(removidas), bloqueadas


# --- conferir no Consinco e ler de novo na origem (em segundo plano) ---

@dataclass
class Tarefa:
    """Uma conferência em segundo plano, acompanhada pela tela. Fica só na memória do C5Facil: se ele reiniciar, o
    operador clica de novo (é só leitura)."""
    tipo: str  # conferir | reler
    total: int
    id: str = field(default_factory=lambda: secrets.token_urlsafe(8))
    feitos: int = 0
    situacao: str = "andamento"  # andamento | pronto | erro
    mensagem: str = ""
    criada: float = field(default_factory=time.time)

    def para_tela(self) -> dict:
        return {"id": self.id, "tipo": self.tipo, "total": self.total, "feitos": self.feitos,
                "situacao": self.situacao, "mensagem": self.mensagem}


def nova_tarefa(tarefas: dict[str, Tarefa], tipo: str, total: int) -> Tarefa:
    for chave in [k for k, t in tarefas.items() if time.time() - t.criada > 6 * 3600]:
        tarefas.pop(chave, None)
    tarefa = Tarefa(tipo=tipo, total=total)
    tarefas[tarefa.id] = tarefa
    return tarefa


async def _consultar(chave: str, situacao_atual: str, lida: bool, reler: bool, eans: list[str] | None,
                     fonte: FonteProdutos, consinco: SessaoConsinco) -> dict:
    """Só leituras (Consinco primeiro, depois a origem). Nada é gravado aqui. `eans`: os do produto, para conferir se
    algum já é de outro produto no Consinco (None: não confere)."""
    if situacao_atual in MIGRADOS:
        # Migrado também se confere (desde 14/12/2026): o código de transição pode ter saído do produto na tela do
        # Consinco. Sem ele, o item volta a pendente e os EANs são conferidos, para não criar o produto em dobro.
        resultado = {"migrado": await consinco.produto_por_transicao(chave)}
        if reler:
            resultado.update(item=await fonte.ler_item(chave), releu=True)
        if not resultado["migrado"]:
            item = resultado.get("item")
            resultado["causa"] = await importacao.ean_em_outro_produto(
                consinco, item.eans if item is not None else eans, chave)
        return resultado
    if situacao_atual in (m.GRAVANDO, m.VERIFICAR, m.REPETIDO):
        return {}  # com escrita em andamento: a tela do item confere
    if situacao_atual == m.NAO_ENCONTRADO or not lida:
        return {"examinar": await importacao._examinar(chave, fonte, consinco)}
    existente = await consinco.produto_por_transicao(chave)
    if existente:
        return {"existente": existente}
    resultado = {}
    if reler:
        resultado = {"item": await fonte.ler_item(chave), "releu": True}
        if resultado["item"] is not None and eans is not None:
            eans = resultado["item"].eans
    if eans is not None:
        resultado["causa"] = await importacao.ean_em_outro_produto(consinco, eans, chave)
    return resultado


async def atualizar(ids: list[int], reler: bool, tarefa: Tarefa, fonte: FonteProdutos, consinco: SessaoConsinco,
                    fabrica: async_sessionmaker[AsyncSession]) -> None:
    """Botões "Conferir no Consinco" e "Ler de novo do VF". Confere cada item no
    Consinco pelo código de transição; com `reler`, lê de novo na origem os que não estão lá."""
    try:
        async with fabrica() as s:
            lista = list((await s.scalars(select(m.Proposta).where(m.Proposta.id.in_(ids)).order_by(m.Proposta.id))).all())
            tarefa.total = len(lista)
            erros = []
            for i in range(0, len(lista), PARALELO):
                grupo = lista[i:i + PARALELO]
                resultados = await asyncio.gather(*(_um(p, reler, fonte, consinco) for p in grupo))
                for p, r in zip(grupo, resultados):
                    if "erro" in r:
                        erros.append(f"{p.chave_fonte}: {r['erro']}")
                    else:
                        await _aplicar(s, p, r, consinco.usuario)
                tarefa.feitos += len(grupo)
                await s.commit()
        tarefa.situacao = "pronto"
        tarefa.mensagem = (f"{len(erros)} item(ns) não foram conferidos: {'; '.join(erros[:5])}"
                           f"{'…' if len(erros) > 5 else ''}. Nada foi gravado." if erros else "")
    except (SessaoExpirada, FalhaGeral) as e:
        tarefa.situacao, tarefa.mensagem = "erro", f"{e.mensagem} Nada foi gravado."
    except Exception:
        log.exception("falha ao conferir itens da lista")
        tarefa.situacao = "erro"
        tarefa.mensagem = "A conferência parou por um erro inesperado. Tente de novo; se repetir, avise o suporte."


async def _um(p: m.Proposta, reler: bool, fonte: FonteProdutos, consinco: SessaoConsinco) -> dict:
    try:
        eans = (((p.dados_fonte or {}).get("eans") or [])
                if importacao.confere_ean(p) or p.situacao in MIGRADOS else None)
        return await _consultar(p.chave_fonte, p.situacao, p.dados_fonte is not None, reler, eans, fonte, consinco)
    except (SessaoExpirada, FalhaGeral):
        raise
    except ErroConector as e:
        return {"erro": e.mensagem}


async def _aplicar(s: AsyncSession, p: m.Proposta, r: dict, usuario: str) -> None:
    if "examinar" in r:
        await importacao._aplicar(s, p, r["examinar"])
    elif "migrado" in r:
        importacao.aplicar_conferencia_migrado(p, r["migrado"], usuario)
        _releitura(p, r)
        if r.get("causa"):
            importacao.aplicar_conferencia_ean(p, r["causa"], usuario)
    elif existente := r.get("existente"):
        p.situacao = m.GRAVADO if p.situacao in (m.VERIFICAR, m.GRAVANDO) else m.JA_CADASTRADO
        p.id_consinco, p.id_familia = existente.get("idProduto"), existente.get("idFamilia")
        p.mensagem = f"Está no Consinco como {no_consinco(p.id_consinco, p.id_familia)}. Nada foi gravado agora."
        p.atualizado_por = usuario
    else:
        _releitura(p, r)
        if "causa" in r:
            importacao.aplicar_conferencia_ean(p, r["causa"], usuario)


def _releitura(p: m.Proposta, r: dict) -> None:
    if not r.get("releu"):
        return
    item = r.get("item")
    if item is None:
        p.mensagem = "O produto não abriu no Varejo Fácil agora. Os dados são os da leitura anterior."
    else:
        p.dados_fonte, p.resumo, p.lido_em = asdict(item), item.descricao[:300], m.agora()


# --- lote de importação com os marcados ---

def para_o_lote(todas: list[m.Proposta], ids: list[int]) -> tuple[list[str], list[str]]:
    """Os códigos dos marcados que vão para um lote de importação (como os colados na Importação manual) e os que não
    vão, com o porquê. Fica de fora o que não pode ser aprovado de novo por outro lote: o que já está no Consinco, o
    que tem escrita em andamento ou incerta e o cadastro pelo CadastrosEstruturais já começado (outro lote criaria a
    família em dobro)."""
    marcados = set(ids)
    chaves, fora = [], []
    for p in todas:
        if p.id not in marcados:
            continue
        if p.situacao in NAO_DELETA or p.situacao == m.REJEITADO:
            fora.append(f"{p.chave_fonte} ({ROTULOS[situacao(p)]})")
        elif estruturais.iniciado(p.aprovada):
            fora.append(f"{p.chave_fonte} (cadastro já começado: termine pela proposta dele)")
        else:
            chaves.append(p.chave_fonte)
    return chaves, fora


# --- linhas da tela da lista ---

def _data(valor) -> str:
    return m.no_fuso_local(valor).strftime("%Y-%m-%d %H:%M") if valor else ""


def _numero(valor) -> int | None:
    texto = str(valor or "").strip()
    return int(texto) if texto.isdigit() else None


async def nomes_das_familias(s: AsyncSession, todas: list[m.Proposta]) -> dict[int, str]:
    """Nome da família no Consinco de cada item migrado, só para mostrar na lista (desde 14/12/2026). Vem da cópia do
    Consinco da Listagem (`catalogo_familia`, da última sincronização); a família criada depois dela, pelo nome que o
    C5Facil mandou ao criá-la. Nenhuma decisão de gravação lê daqui."""
    ids = {n for p in todas if p.situacao in MIGRADOS and (n := _numero(familia_no_consinco(p)))}
    if not ids:
        return {}
    nomes = dict((await s.execute(select(m.CatalogoFamilia.id_familia, m.CatalogoFamilia.nome)
                                  .where(m.CatalogoFamilia.id_familia.in_(ids)))).all())
    if faltam := ids - {k for k, v in nomes.items() if v}:
        criadas = await s.execute(select(m.Proposta.id_familia, m.Proposta.aprovada).where(
            m.Proposta.situacao == m.GRAVADO, m.Proposta.id_familia.in_(faltam)))
        for id_familia, aprovada in criadas.all():
            campos = (aprovada or {}).get("campos") or {}
            if campos.get("familia_modo") == "nova" and campos.get("familia_nome"):
                nomes[id_familia] = nomes.get(id_familia) or campos["familia_nome"]
    return {k: v for k, v in nomes.items() if v}


def linhas(todas: list[m.Proposta], preparando: bool, nomes_familia: dict[int, str] | None = None) -> list[dict]:
    nomes_familia = nomes_familia or {}
    resultado = []
    for p in todas:
        item = item_de(p.dados_fonte) if p.dados_fonte else None
        chave_situacao = situacao(p, preparando)
        linha = {"id": p.id, "chave": p.chave_fonte, "situacao": ROTULOS[chave_situacao],
                 "situacao_chave": chave_situacao, "mensagem": p.mensagem or "",
                 "produto_consinco": p.id_consinco if p.situacao in MIGRADOS else None,
                 "familia_consinco": familia_no_consinco(p) if p.situacao in MIGRADOS else None,
                 "familia_consinco_nome": (nomes_familia.get(_numero(familia_no_consinco(p)), "")
                                           if p.situacao in MIGRADOS else ""),
                 "lido_em": _data(p.lido_em),
                 "adicionado": " ".join(x for x in (_data(p.adicionado_em), p.adicionado_por or "") if x)}
        if item is not None:
            detalhes = item.detalhes or {}
            impostos = item.impostos_federais or {}
            linha.update({
                "descricao": item.descricao, "descricao_reduzida": item.descricao_reduzida,
                "eans": "\n".join(item.eans), "unidade": item.unidade, "balanca": "Sim" if item.pesavel else "Não",
                "ncm": item.ncm, "cest": item.cest,
                "pis": " ".join(x for x in ((impostos.get("PIS") or {}).get("id", ""),
                                            (impostos.get("PIS") or {}).get("descricao", "")) if x),
                "cofins": " ".join(x for x in ((impostos.get("COFINS") or {}).get("id", ""),
                                               (impostos.get("COFINS") or {}).get("descricao", "")) if x),
                "natureza": item.natureza_receita,
                "fornecedor": " ".join(x for x in (item.fornecedor_nome, item.fornecedor_cnpj) if x),
                "preco": item.preco,
                "codigo_interno": str(detalhes.get("codigoInterno") or ""),
                "fora_de_linha": {True: "Sim", False: "Não"}.get(detalhes.get("foraDeLinha"), ""),
                "data_inclusao": str(detalhes.get("dataInclusao") or "")[:10],
                "data_alteracao": str(detalhes.get("dataAlteracao") or "")[:10],
            })
        else:
            linha["descricao"] = p.resumo or ""
        resultado.append(linha)
    return resultado


# (chave, título, tipo para ordenar, chave do ícone "i" em app/web/campos_api.py)
COLUNAS = [
    ("chave", "Código VF", "numero", "codigo_transicao"),
    ("situacao", "Situação", "texto", "lista_imp:situacao"),
    ("descricao", "Descrição", "texto", "descricao_completa"),
    ("descricao_reduzida", "Descrição reduzida", "texto", "descricao_reduzida"),
    ("eans", "Códigos de barras", "texto", "eans"),
    ("unidade", "Unid.", "texto", "unidade"),
    ("balanca", "Balança", "texto", "pesavel"),
    ("ncm", "NCM", "texto", "ncm"),
    ("cest", "CEST", "texto", "cest"),
    ("pis", "PIS", "texto", "vf:PIS"),
    ("cofins", "COFINS", "texto", "vf:COFINS"),
    ("natureza", "Natureza", "texto", "vf:natureza_receita"),
    ("fornecedor", "Fornecedor", "texto", "fornecedor"),
    ("preco", "Preço", "numero", "preco_vf"),
    ("codigo_interno", "Código interno", "texto", "vf:codigoInterno"),
    ("fora_de_linha", "Fora de linha", "texto", "vf:foraDeLinha"),
    ("data_inclusao", "Inclusão no VF", "data", "vf:dataInclusao"),
    ("data_alteracao", "Alteração no VF", "data", "vf:dataAlteracao"),
    ("produto_consinco", "Produto no Consinco", "numero", "lista_imp:produto_consinco"),
    ("familia_consinco", "Família no Consinco", "numero", "lista_imp:familia_consinco"),
    ("lido_em", "Lido do VF em", "data", "lista_imp:lido_em"),
    ("adicionado", "Adicionado", "data", "lista_imp:adicionado"),
    ("mensagem", "Observação", "texto", "lista_imp:mensagem"),
]
