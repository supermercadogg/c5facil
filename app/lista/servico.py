"""Lista de importação (docs/lista-importacao.md): o que migrar da origem e o que já foi.

A lista é um lote permanente (tipo "lista"), um por fonte, e cada produto é uma proposta dele. A preparação, a tela de
um item e a gravação são as da importação (app/importacao/servico.py). Aqui ficam o que é só da lista: adicionar e
deletar, conferir e reler, as linhas da tela, o grupo de família e a aprovação de uma linha da planilha.

Nada daqui grava no Consinco por conta própria: a única escrita é `aprovar`, chamada pelo botão "Aprovar" de uma linha,
que passa pela mesma gravação da proposta (consulta antes, reserva, auditoria)."""

import asyncio
import logging
import secrets
import time
from dataclasses import asdict, dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import defer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import models as m
from app.conectores.consinco import SessaoConsinco
from app.conectores.erros import ErroConector, FalhaGeral, SessaoExpirada
from app.fontes.base import FonteProdutos, item_de
from app.importacao import estruturais
from app.importacao import servico as importacao
from app.importacao.servico import ErroValidacao, campos_atuais, no_consinco

log = logging.getLogger(__name__)

TIPO = importacao.TIPO_LISTA
MAX_PLANILHA = 50  # itens por vez na planilha de revisão (um grupo de família conta inteiro)
PARALELO = importacao.PARALELO

# Campos da família: no grupo, só o líder edita; os membros mostram os do líder (a família é uma só no Consinco).
# O CNPJ do fornecedor não está aqui: no membro, ele é o do código no fornecedor (F), que é do produto.
CAMPOS_FAMILIA = ("familia_nome", "pesavel", "permite_decimal", "ncm", "cest", "embalagem_sigla",
                  "embalagem_compra_sigla", "embalagem_compra_qtd", "cst_pis_entrada", "cst_pis_saida",
                  "cst_cofins_entrada", "cst_cofins_saida", "natureza_receita")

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


def lider_de(p: m.Proposta) -> str:
    """A chave do líder, se o produto é membro de um grupo de família; vazio se não é."""
    return str(campos_atuais(p).get("familia_de") or "").strip()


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
        await importacao.preparar_lote(lote_id, fonte, consinco, fabrica)
        await _dados_dos_migrados(lote_id, fonte, fabrica)


async def _dados_dos_migrados(lote_id: int, fonte: FonteProdutos, fabrica: async_sessionmaker[AsyncSession]) -> None:
    """A preparação não lê na origem o que já está no Consinco. Na lista, ele também mostra os dados da origem (e a
    Análise cadastral vai usar): lê agora. Só leitura; quem não abrir fica sem os dados, sem erro."""
    try:
        async with fabrica() as s:
            faltam = list((await s.scalars(select(m.Proposta).where(
                m.Proposta.lote_id == lote_id, m.Proposta.situacao == m.JA_CADASTRADO,
                m.Proposta.dados_fonte.is_(None)).order_by(m.Proposta.id))).all())
            for i in range(0, len(faltam), PARALELO):
                grupo = faltam[i:i + PARALELO]
                itens = await asyncio.gather(*(_ler(fonte, p.chave_fonte) for p in grupo))
                for p, item in zip(grupo, itens):
                    if item is not None:
                        p.dados_fonte, p.resumo, p.lido_em = asdict(item), item.descricao[:300], m.agora()
                await s.commit()
    except (SessaoExpirada, FalhaGeral):
        return  # o botão "Ler de novo do VF" completa depois
    except Exception:
        log.exception("falha ao ler na origem os itens da lista que já estão no Consinco")


async def _ler(fonte: FonteProdutos, chave: str):
    try:
        return await fonte.ler_item(chave)
    except (SessaoExpirada, FalhaGeral):
        raise
    except ErroConector:
        return None


# --- deletar ---

async def deletar(s: AsyncSession, lote: m.Lote, ids: list[int]) -> tuple[int, list[str]]:
    """Tira os itens da lista, só no C5Facil (nunca mexe no Consinco nem na origem). Devolve (quantos saíram, o que
    não pôde sair e por quê)."""
    todas = await propostas(s, lote)
    por_id = {p.id: p for p in todas}
    membros = _membros_por_lider(todas)
    removidas, bloqueadas = [], []
    for id_ in ids:
        p = por_id.get(id_)
        if p is None:
            continue
        if p.situacao in NAO_DELETA:
            bloqueadas.append(f"{p.chave_fonte} ({ROTULOS[situacao(p)]})")
        elif estruturais.iniciado(p.aprovada):
            bloqueadas.append(f"{p.chave_fonte} (cadastro pelo CadastrosEstruturais começado: parte já está no Consinco)")
        elif any(x.situacao not in MIGRADOS and x.id not in ids for x in membros.get(p.chave_fonte, [])):
            bloqueadas.append(f"{p.chave_fonte} (cria a família de um grupo: escolha outro líder antes)")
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
    tipo: str  # conferir | reler | migrar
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
    """Botões "Conferir no Consinco" e "Ler de novo do VF", e a releitura antes da planilha. Confere cada item no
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


# --- grupo de família ---

def _membros_por_lider(todas: list[m.Proposta]) -> dict[str, list[m.Proposta]]:
    membros: dict[str, list[m.Proposta]] = {}
    for p in todas:
        if lider := lider_de(p):
            membros.setdefault(lider, []).append(p)
    return membros


def expandir_grupos(todas: list[m.Proposta], ids: list[int]) -> list[int]:
    """Os itens marcados mais o grupo inteiro de cada um (líder e membros), na ordem da lista: a planilha nunca
    mostra membro sem o líder."""
    por_chave = {p.chave_fonte: p for p in todas}
    membros = _membros_por_lider(todas)
    escolhidos = set(ids)
    for p in [p for p in todas if p.id in escolhidos]:
        lider = lider_de(p) or p.chave_fonte
        if lider in por_chave:
            escolhidos.add(por_chave[lider].id)
        escolhidos.update(x.id for x in membros.get(lider, []))
    return [p.id for p in todas if p.id in escolhidos]


def ordenar_por_grupo(lista: list[m.Proposta]) -> list[m.Proposta]:
    """Cada líder seguido dos membros dele; o resto na ordem em que veio."""
    chaves = {p.chave_fonte for p in lista}
    membros = _membros_por_lider(lista)
    ordem, vistos = [], set()
    for p in lista:
        if p.id in vistos or (lider_de(p) in chaves):
            continue
        ordem.append(p)
        vistos.add(p.id)
        for x in membros.get(p.chave_fonte, []):
            if x.id not in vistos:
                ordem.append(x)
                vistos.add(x.id)
    ordem += [p for p in lista if p.id not in vistos]
    return ordem


def prefixo_comum(descricoes: list[str]) -> str:
    """As palavras iniciais que todas as descrições têm em comum."""
    partes = [d.upper().split() for d in descricoes if d and d.strip()]
    if not partes:
        return ""
    comum = []
    for palavras in zip(*partes):
        if len(set(palavras)) != 1:
            break
        comum.append(palavras[0])
    return " ".join(comum)


def sugestao_do_grupo(descricoes: dict[str, str]) -> tuple[str, dict[str, str]]:
    """Nome da família (palavras iniciais em comum, até 35) e o complemento de cada um (o que sobra, se couber em
    15). Ex.: CHINELO HAVAIANAS TOP PRETO 35/36 e ... 37/38 -> família CHINELO HAVAIANAS TOP PRETO, 35/36 e 37/38."""
    nome = prefixo_comum(list(descricoes.values()))
    if not nome or len(nome) > importacao.NOME_FAMILIA_MAX:
        return "", {}
    complementos = {}
    for chave, descricao in descricoes.items():
        resto = " ".join(descricao.upper().split()[len(nome.split()):])
        if 0 < len(resto) <= importacao.COMPLEMENTO_MAX:
            complementos[chave] = resto
    return nome, complementos


async def _campos_para_editar(s, p, fonte, consinco) -> dict:
    return campos_atuais(p) or await importacao.campos_da_fonte(s, p, fonte, consinco)


async def juntar(s: AsyncSession, lote: m.Lote, ids: list[int], fonte: FonteProdutos,
                 consinco: SessaoConsinco) -> str:
    """Botão "Mesma família": os marcados passam a ir para uma família só. Se um marcado já está num grupo, o grupo
    inteiro entra, com o líder dele. O líder é o que já está no Consinco, senão o líder de um grupo marcado, senão o
    primeiro marcado. Só muda rascunhos; nada vai ao Consinco."""
    todas = await propostas(s, lote)
    por_id = {p.id: p for p in todas}
    por_chave = {p.chave_fonte: p for p in todas}
    membros = _membros_por_lider(todas)
    marcadas = [por_id[i] for i in ids if i in por_id]
    fora = [p for p in marcadas if p.situacao not in MIGRADOS and p.situacao not in importacao.PODE_GRAVAR]
    if fora:
        raise ErroValidacao({"grupo": "Só entram num grupo os itens que ainda podem ser aprovados ou já estão no "
                                      "Consinco. Desmarque: " + ", ".join(
                                          f"{p.chave_fonte} ({ROTULOS[situacao(p)]})" for p in fora) + "."})
    if any(p.dados_fonte is None for p in marcadas):
        raise ErroValidacao({"grupo": "Há itens ainda não lidos do Varejo Fácil. Espere a leitura e tente de novo."})

    envolvidos: dict[int, m.Proposta] = {}
    raizes = []
    for p in marcadas:
        raiz = lider_de(p) or p.chave_fonte
        if raiz in membros and raiz in por_chave and raiz not in raizes:
            raizes.append(raiz)
        for x in [por_chave.get(raiz), *membros.get(raiz, []), p]:
            if x is not None:
                envolvidos[x.id] = x
    migradas = [p for p in envolvidos.values() if p.situacao in MIGRADOS]
    if len(migradas) > 1:
        raise ErroValidacao({"grupo": "Mais de um destes produtos já está no Consinco, cada um na sua família: "
                                      + ", ".join(p.chave_fonte for p in migradas) + ". Marque só um produto "
                                      "migrado (os outros entram na família dele)."})
    lider = migradas[0] if migradas else (por_chave[raizes[0]] if raizes else (marcadas or [None])[0])
    grupo = [p for p in todas if p.id in envolvidos and lider is not None and p.id != lider.id
             and p.situacao in importacao.PODE_GRAVAR and p.dados_fonte is not None]
    if lider is None or not grupo:
        raise ErroValidacao({"grupo": "Marque pelo menos dois produtos para irem para a mesma família."})

    descricoes = {p.chave_fonte: item_de(p.dados_fonte).descricao for p in [lider, *grupo] if p.dados_fonte}
    nome, complementos = sugestao_do_grupo(descricoes)
    if lider.situacao not in MIGRADOS:
        campos = await _campos_para_editar(s, lider, fonte, consinco)
        campos.pop("familia_de", None)
        campos["familia_modo"], campos["seq_familia"] = "nova", ""
        padrao = descricoes.get(lider.chave_fonte, "")[:importacao.NOME_FAMILIA_MAX].strip().upper()
        if nome and str(campos.get("familia_nome") or "").strip().upper() == padrao:
            campos["familia_nome"] = nome
        if not str(campos.get("complemento") or "").strip() and lider.chave_fonte in complementos:
            campos["complemento"] = complementos[lider.chave_fonte]
        lider.rascunho = campos
    for p in grupo:
        campos = await _campos_para_editar(s, p, fonte, consinco)
        campos["familia_modo"], campos["familia_de"], campos["seq_familia"] = "grupo", lider.chave_fonte, ""
        if not str(campos.get("complemento") or "").strip() and p.chave_fonte in complementos:
            campos["complemento"] = complementos[p.chave_fonte]
        p.rascunho = campos
    await s.commit()
    if lider.situacao in MIGRADOS:
        return (f"{len(grupo)} produto(s) vão para a família do {lider.chave_fonte}, que já está no Consinco "
                f"(família {familia_no_consinco(lider) or '?'}).")
    return (f"{len(grupo) + 1} produtos na mesma família. O {lider.chave_fonte} cria a família e é aprovado "
            "primeiro; os outros ficam liberados depois.")


async def separar(s: AsyncSession, lote: m.Lote, ids: list[int], fonte: FonteProdutos,
                  consinco: SessaoConsinco) -> str:
    """Botão "Separar": os marcados saem do grupo; marcar o líder desfaz o grupo inteiro. Cada um volta a criar a
    sua família."""
    todas = await propostas(s, lote)
    por_id = {p.id: p for p in todas}
    membros = _membros_por_lider(todas)
    soltar = {}
    for i in ids:
        p = por_id.get(i)
        if p is None:
            continue
        if lider_de(p):
            soltar[p.id] = p
        for x in membros.get(p.chave_fonte, []):
            soltar[x.id] = x
    for p in soltar.values():
        if p.situacao not in importacao.PODE_GRAVAR:
            continue
        campos = await _campos_para_editar(s, p, fonte, consinco)
        campos.pop("familia_de", None)
        campos["familia_modo"], campos["seq_familia"] = "nova", ""
        p.rascunho = campos
    await s.commit()
    return f"{len(soltar)} produto(s) fora do grupo: cada um cria a sua família." if soltar else "Nenhum dos marcados está num grupo."


async def tornar_lider(s: AsyncSession, lote: m.Lote, id_: int, fonte: FonteProdutos, consinco: SessaoConsinco) -> str:
    """Troca o líder de um grupo: o novo cria a família, com os campos de família que o antigo tinha."""
    todas = await propostas(s, lote)
    novo = next((p for p in todas if p.id == id_), None)
    chave_antiga = lider_de(novo) if novo is not None else ""
    if not chave_antiga:
        raise ErroValidacao({"grupo": "Este produto não é membro de um grupo."})
    antigo = next((p for p in todas if p.chave_fonte == chave_antiga), None)
    if antigo is not None and antigo.situacao in MIGRADOS:
        raise ErroValidacao({"grupo": f"O {antigo.chave_fonte} já está no Consinco e a família já existe: o líder "
                                      "não muda."})
    if novo.situacao not in importacao.PODE_GRAVAR:
        raise ErroValidacao({"grupo": f"O {novo.chave_fonte} está como “{ROTULOS[situacao(novo)]}” e não pode criar a "
                                      "família."})
    da_familia = await _campos_para_editar(s, antigo, fonte, consinco) if antigo is not None else {}
    campos = await _campos_para_editar(s, novo, fonte, consinco)
    campos.update({k: da_familia[k] for k in CAMPOS_FAMILIA if k in da_familia})
    campos.pop("familia_de", None)
    campos["familia_modo"], campos["seq_familia"] = "nova", ""
    novo.rascunho = campos
    for p in _membros_por_lider(todas).get(chave_antiga, []) + ([antigo] if antigo is not None else []):
        if p.id == novo.id or p.situacao not in importacao.PODE_GRAVAR:
            continue
        outros = await _campos_para_editar(s, p, fonte, consinco)
        outros["familia_modo"], outros["familia_de"], outros["seq_familia"] = "grupo", novo.chave_fonte, ""
        p.rascunho = outros
    await s.commit()
    return f"O {novo.chave_fonte} passou a criar a família do grupo."


def _no_grupo(todas: list[m.Proposta], chave_lider: str) -> list[m.Proposta]:
    return [p for p in todas if p.chave_fonte == chave_lider or lider_de(p) == chave_lider]


def _conferir_complemento(p: m.Proposta, campos: dict, grupo: list[m.Proposta]) -> None:
    """No grupo, o complemento é obrigatório e diferente entre os produtos: é ele que diferencia a descrição completa
    (nome da família + complemento) no Consinco."""
    complemento = str(campos.get("complemento") or "").strip().upper()
    if not complemento:
        raise ErroValidacao({"complemento": (
            "No grupo de família, o complemento é obrigatório: é ele que diferencia os produtos da mesma família "
            "(ex.: 35/36, UVA). Nada foi gravado.")})
    for outro in grupo:
        if outro.id != p.id and str(campos_atuais(outro).get("complemento") or "").strip().upper() == complemento:
            raise ErroValidacao({"complemento": (
                f"O {outro.chave_fonte}, do mesmo grupo, já usa o complemento “{complemento}”. Use outro. "
                "Nada foi gravado.")})


async def salvar_rascunho(s: AsyncSession, p: m.Proposta, campos: dict) -> None:
    """Guarda o que o operador editou e ainda não aprovou. O grupo de família (familia_de) continua o do rascunho:
    ele só muda pelos botões de grupo."""
    if p.situacao not in importacao.PODE_GRAVAR or p.dados_fonte is None:
        raise ErroConector(f"Este item está como “{ROTULOS[situacao(p)]}” e não pode ser editado.")
    anterior = campos_atuais(p)
    novo = {**campos}
    if anterior.get("familia_de"):
        novo["familia_modo"], novo["familia_de"], novo["seq_familia"] = "grupo", anterior["familia_de"], ""
        # A planilha não manda os campos da família do membro (mostra os do líder): ficam os dele, que voltam a valer
        # se ele sair do grupo.
        novo.update({k: anterior.get(k, "") for k in CAMPOS_FAMILIA})
    elif novo.get("familia_modo") == "grupo":
        novo["familia_modo"] = "nova"
    p.rascunho = novo
    await s.commit()


async def aprovar(s: AsyncSession, p: m.Proposta, campos: dict, consinco: SessaoConsinco, fonte_nome: str) -> None:
    """Botão "Aprovar" de uma linha: grava só este produto, pela mesma gravação da proposta. O membro de um grupo
    entra na família do líder, lida no Consinco pelo código de transição do líder (nunca do banco local)."""
    await salvar_rascunho(s, p, campos)  # um erro de validação não perde o que foi editado
    campos = dict(p.rascunho)
    todas = list((await s.scalars(select(m.Proposta).options(defer(m.Proposta.dados_fonte))
                                  .where(m.Proposta.lote_id == p.lote_id))).all())
    lider = campos.get("familia_de")
    if lider:
        _conferir_complemento(p, campos, _no_grupo(todas, lider))
        existente = await consinco.produto_por_transicao(lider)
        if not existente or not existente.get("idFamilia"):
            raise ErroValidacao({"familia_modo": (
                f"O produto {lider}, que cria a família do grupo, ainda não está no Consinco. Aprove ele primeiro. "
                "Nada foi gravado.")})
        campos.update(familia_modo="existente", seq_familia=str(existente["idFamilia"]))
    elif any(lider_de(x) == p.chave_fonte for x in todas):
        _conferir_complemento(p, campos, _no_grupo(todas, p.chave_fonte))
    await importacao.aprovar_e_gravar(s, p, campos, consinco, fonte_nome)


# --- linhas da tela da lista ---

def _texto_familia(p: m.Proposta, por_chave: dict[str, m.Proposta], membros: dict[str, list[m.Proposta]]) -> str:
    if (p.situacao in (m.NAO_ENCONTRADO, m.REPETIDO, m.INCONSISTENTE)
            or (p.situacao == m.PENDENTE and p.dados_fonte is None)):
        return ""
    if p.situacao in MIGRADOS:  # a família dele está na coluna "Família no Consinco"
        return ""
    if lider := lider_de(p):
        do_lider = por_chave.get(lider)
        if do_lider is not None and do_lider.situacao in MIGRADOS:
            return f"família {familia_no_consinco(do_lider) or '?'} (do VF {lider})"
        return f"na família do VF {lider} (aguardando)"
    if p.chave_fonte in membros:
        return f"nova, cria a família de {len(membros[p.chave_fonte]) + 1} produtos"
    atuais = campos_atuais(p)
    if atuais.get("familia_modo") == "existente" and str(atuais.get("seq_familia") or "").strip():
        return f"família {atuais['seq_familia']}"
    return "nova"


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
    por_chave = {p.chave_fonte: p for p in todas}
    membros = _membros_por_lider(todas)
    resultado = []
    for p in todas:
        item = item_de(p.dados_fonte) if p.dados_fonte else None
        chave_situacao = situacao(p, preparando)
        linha = {"id": p.id, "chave": p.chave_fonte, "situacao": ROTULOS[chave_situacao],
                 "situacao_chave": chave_situacao, "mensagem": p.mensagem or "",
                 "familia": _texto_familia(p, por_chave, membros),
                 "grupo": lider_de(p) or (p.chave_fonte if p.chave_fonte in membros else ""),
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
    ("familia", "Grupo de família", "texto", "lista_imp:familia"),
    ("produto_consinco", "Produto no Consinco", "numero", "lista_imp:produto_consinco"),
    ("familia_consinco", "Família no Consinco", "numero", "lista_imp:familia_consinco"),
    ("lido_em", "Lido do VF em", "data", "lista_imp:lido_em"),
    ("adicionado", "Adicionado", "data", "lista_imp:adicionado"),
    ("mensagem", "Observação", "texto", "lista_imp:mensagem"),
]


# --- planilha de revisão ---

def _digitos(texto) -> str:
    return "".join(c for c in str(texto or "") if c.isdigit())


AVISOS_DO_MEMBRO = (  # (campo, o que dizer), comparando o VF do membro com o que o líder vai gravar na família
    ("ncm", "NCM"), ("cst_pis_entrada", "CST PIS de entrada"), ("cst_pis_saida", "CST PIS de saída"),
    ("cst_cofins_entrada", "CST COFINS de entrada"), ("cst_cofins_saida", "CST COFINS de saída"),
    ("embalagem_sigla", "unidade"), ("embalagem_compra_sigla", "embalagem de compra"),
    ("embalagem_compra_qtd", "quantidade da embalagem de compra"), ("fornecedor_cnpj", "fornecedor"),
)


def avisos_do_membro(original: dict, do_lider: dict, lider: str) -> list[str]:
    """O VF do membro diz outra coisa sobre a família: o operador decide se ele é mesmo da mesma família."""
    if not do_lider:
        return []
    avisos = []
    for campo, rotulo in AVISOS_DO_MEMBRO:
        meu, dele = str(original.get(campo) or "").strip().upper(), str(do_lider.get(campo) or "").strip().upper()
        if campo in ("ncm", "fornecedor_cnpj"):
            meu, dele = _digitos(meu), _digitos(dele)
        if meu != dele:
            avisos.append(f"{rotulo} no VF: {meu or 'vazio'}; na família (do {lider}): {dele or 'vazio'}")
    return avisos


async def planilha(s: AsyncSession, lote: m.Lote, ids: list[int], fonte: FonteProdutos,
                   consinco: SessaoConsinco) -> list[dict]:
    """As linhas da planilha: os campos de cada item (rascunho, última aprovação ou o que vem da origem), o que veio
    da origem (para mostrar ao lado), o papel no grupo e os avisos. Só leituras."""
    from app.importacao import fornecedor as fornecedores
    from app.importacao import natureza
    from app.parametros import carregar

    todas = await propostas(s, lote)
    por_id = {p.id: p for p in todas}
    por_chave = {p.chave_fonte: p for p in todas}
    membros = _membros_por_lider(todas)
    params = await carregar(s)
    avisos_ncm: dict[str, str | None] = {}
    situacoes_forn: dict[str, str] = {}
    campos_do_lider: dict[str, dict] = {}
    resultado = []
    for p in ordenar_por_grupo([por_id[i] for i in ids if i in por_id]):
        editavel = p.situacao in importacao.PODE_GRAVAR and p.dados_fonte is not None
        linha = {"p": p, "item": item_de(p.dados_fonte) if p.dados_fonte else None, "editavel": editavel,
                 "situacao": situacao(p), "rotulo": ROTULOS[situacao(p)], "campos": {}, "original": {},
                 "papel": "", "lider": "", "lider_migrado": False, "familia_do_lider": None, "membros": 0,
                 "avisos": [], "aviso_ncm": None, "fornecedor": "", "natureza": {}, "da_familia": {},
                 "familia": familia_no_consinco(p) if p.situacao in MIGRADOS else None}
        if p.chave_fonte in membros:
            linha["papel"], linha["membros"] = "lider", len(membros[p.chave_fonte])
        if lider := lider_de(p):
            do_lider = por_chave.get(lider)
            linha.update(papel="membro", lider=lider,
                         lider_migrado=do_lider is not None and do_lider.situacao in MIGRADOS,
                         familia_do_lider=familia_no_consinco(do_lider) if do_lider is not None else None)
        if editavel:
            original = await importacao.campos_da_fonte(s, p, fonte, consinco)
            campos = {"preco": "", **campos_atuais(p)} if campos_atuais(p) else dict(original)
            if campos.get("familia_de"):
                campos["familia_modo"] = "grupo"
            linha.update(campos=campos, original=original)
            if linha["papel"] == "membro":
                linha["da_familia"] = campos_do_lider.get(lider, {})
                linha["avisos"] = avisos_do_membro(original, linha["da_familia"], lider)
                if do_lider is not None and do_lider.situacao == m.REJEITADO:
                    linha["avisos"].insert(0, f"O {lider}, que cria a família, está como Não migrar: escolha outro "
                                              "líder (Tornar líder) ou separe este produto.")
            else:
                ncm = str(campos.get("ncm") or "")
                if campos.get("familia_modo") != "existente":
                    if ncm not in avisos_ncm:
                        avisos_ncm[ncm] = await importacao.aviso_ncm(consinco, ncm, params)
                    linha["aviso_ncm"] = avisos_ncm[ncm]
                    cnpj = importacao.documento_valido(campos.get("fornecedor_cnpj"))
                    if cnpj not in situacoes_forn:
                        try:
                            situacoes_forn[cnpj] = (await fornecedores.situacao(consinco, cnpj)).estado
                        except SessaoExpirada:
                            raise
                        except ErroConector:
                            situacoes_forn[cnpj] = "erro"
                    linha["fornecedor"] = situacoes_forn[cnpj]
                linha["natureza"] = await natureza.para_tela(consinco, campos, p.dados_fonte)
        elif p.situacao in MIGRADOS:
            campos = campos_atuais(p)
            linha["campos"] = campos
        else:
            campos = {}
        if linha["papel"] == "lider":
            campos_do_lider[p.chave_fonte] = linha["campos"] or campos
        resultado.append(linha)
    return resultado
