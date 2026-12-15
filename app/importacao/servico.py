"""Importação de produtos: prepara uma proposta por item e grava no Consinco só a versão aprovada pelo operador."""

import asyncio
import copy
import logging
import re
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import models as m
from app.conectores.consinco import SessaoConsinco
from app.conectores.erros import ErroConector, FalhaGeral, ResultadoIncerto, SessaoExpirada
from app.fontes.base import FonteProdutos, ItemFonte, item_de
from app.importacao import estruturais, natureza
from app.nfe import repositorio as nfe
from app.parametros import carregar, equivalente
from app.precos import servico as precos

log = logging.getLogger(__name__)

PARALELO = 8
TIPO_LISTA = "lista"  # lote permanente da Lista de importação (app/lista)
PODE_GRAVAR = (m.PENDENTE, m.FALHA, m.VERIFICAR)
DESCRICAO_REDUZIDA_MAX = 24  # caracteres; o que cabe no cupom e na etiqueta
NOME_FAMILIA_MAX = 35  # caracteres (nome da família no Consinco)
COMPLEMENTO_MAX = 15  # caracteres (complemento do produto no Consinco)
DESCRICAO_COMPLETA_MAX = 50  # caracteres (descricaoCompleta no POST /api/v1/Produto)
CODIGO_ACESSO_MAX = 60  # caracteres (codigoAcesso no POST /api/v1/Produto/produto-codigo)

# Campos da família nova que o POST do produto não aceita: vão logo depois, num PATCH cada.
# Chave em `aprovada`: (rótulo para o operador, onde fica no Consinco, campo).
AJUSTES_FAMILIA = {
    "origem": ("Origem da mercadoria", "divisao", "codOrigemTrib"),
    "ipi_ncm": ("IPI conforme NCM", "familia", "atualizNcmIpi"),
    # Num PATCH só dela: o do atualizNcmIpi sempre dá 400, e com a natureza a rota funciona (200 em 02/12/2026).
    "natureza": ("Natureza da receita", "natureza", "codNatRec, seqNatRec"),
    "lista_venda": ("Lista de venda", "lista", "idLista"),  # POST /Familia/lista-venda; não há PATCH e o 2º POST é recusado
}
# Depois deles, o código no fornecedor (F), pelo POST /api/v1/Produto/produto-codigo do CadastrosEstruturais. No POST do
# SMProdutos (e no codigo-acesso dele) a raiz do CNPJ fica gravada com o zero da frente ("02884314"), e a tela do
# Consinco não acha o fornecedor; pelo produto-codigo, com os 8 dígitos, acha (testes de 01/12/2026).
AJUSTES_DO_PRODUTO = {**AJUSTES_FAMILIA, "codigo_fornecedor": ("Código no fornecedor", "codigo", "codigoAcesso")}

# Tabela A do CST: origem da mercadoria. Vai no campo codOrigemTrib da divisão da família no Consinco.
ORIGENS = {
    "0": "0 · Nacional (exceto 3, 4, 5 e 8)",
    "1": "1 · Estrangeira, importação direta",
    "2": "2 · Estrangeira, importação indireta (comprada no mercado interno)",
    "3": "3 · Nacional, conteúdo de importação acima de 40% e até 70%",
    "4": "4 · Nacional, produção conforme processos produtivos básicos",
    "5": "5 · Nacional, conteúdo de importação até 40%",
    "6": "6 · Estrangeira, importação direta, sem similar nacional (CAMEX)",
    "7": "7 · Estrangeira, comprada no mercado interno, sem similar nacional (CAMEX)",
    "8": "8 · Nacional, conteúdo de importação acima de 70%",
}


class ErroValidacao(Exception):
    def __init__(self, erros: dict[str, str]):
        super().__init__("; ".join(erros.values()))
        self.erros = erros


class JaNaLista(Exception):
    """O código levou a um produto que já está na mesma lista: o item saiu dela, e a proposta `outra` cuida dele."""
    def __init__(self, outra: int, mensagem: str):
        super().__init__(mensagem)
        self.outra, self.mensagem = outra, mensagem


def ler_chaves(texto: str) -> list[str]:
    """Um código por linha. Aceita colagem de planilha: usa só a primeira coluna e ignora linhas vazias e repetidas."""
    chaves = []
    for linha in texto.splitlines():
        partes = re.split(r"[\t;, ]+", linha.strip())
        if partes and partes[0]:
            chaves.append(partes[0])
    return list(dict.fromkeys(chaves))


async def criar_lote(s: AsyncSession, *, fonte: str, chaves: list[str], usuario: str) -> m.Lote:
    lote = m.Lote(tipo="importacao", fonte=fonte, criado_por=usuario, total=len(chaves))
    s.add(lote)
    await s.flush()
    for chave in chaves:
        s.add(m.Proposta(lote_id=lote.id, chave_fonte=chave))
    await s.commit()
    return lote


def no_consinco(id_produto, id_familia=None) -> str:
    """Ex.: "produto 16, família 102" (a família só quando é conhecida)."""
    texto = f"produto {id_produto or '(número não informado)'}"
    return f"{texto}, família {id_familia}" if id_familia else texto


# O EAN é conferido no Consinco enquanto o produto ainda não foi para lá (nem começou pelo CadastrosEstruturais).
CONFERE_EAN = (m.PENDENTE, m.FALHA, m.INCONSISTENTE)
MIGRADO = (m.GRAVADO, m.JA_CADASTRADO)


async def ean_em_outro_produto(consinco: SessaoConsinco, eans, chave: str) -> str:
    """O produto não está no Consinco pelo código de transição. Se algum EAN dele já é de outro produto de lá (ex.:
    cadastrado na tela sem o I), devolve a causa para o operador; senão, vazio. Só leitura: quem resolve é o operador,
    na tela do Consinco."""
    achados = []
    for ean in dict.fromkeys(str(e).strip() for e in (eans or []) if str(e).strip()):
        achados += [(ean, c.get("idProduto"), c.get("idFamilia")) for c in await consinco.codigos_de_acesso(ean, "E")]
    if not achados:
        return ""
    if len(achados) == 1:
        ean, produto, familia = achados[0]
        causa = (f"O EAN {ean} já está no Consinco, no {no_consinco(produto, familia)}, que não tem o código de "
                 f"transição {chave}.")
    else:
        causa = (f"Estes EANs já estão no Consinco, em produtos que não têm o código de transição {chave}: "
                 + "; ".join(f"{ean} no {no_consinco(produto, familia)}" for ean, produto, familia in achados) + ".")
    return (f"{causa} Resolva na tela do Consinco: se for este mesmo produto, inclua nele o código de transição {chave} "
            "(tipo I); se não for, tire o EAN do produto errado. Depois confira de novo no C5Facil (“Conferir no "
            "Consinco” na lista, ou abrindo a proposta). Nada foi gravado.")


def confere_ean(proposta: m.Proposta) -> bool:
    return (proposta.situacao in CONFERE_EAN and proposta.dados_fonte is not None
            and not estruturais.iniciado(proposta.aprovada))


def aplicar_conferencia_ean(proposta: m.Proposta, causa: str, usuario: str | None) -> bool:
    """Põe na proposta o resultado de ean_em_outro_produto. Devolve True se ela mudou."""
    if causa:
        if proposta.situacao == m.INCONSISTENTE and proposta.mensagem == causa:
            return False
        proposta.situacao, proposta.mensagem = m.INCONSISTENTE, causa
    elif proposta.situacao == m.INCONSISTENTE:
        proposta.situacao = m.PENDENTE
        proposta.mensagem = "Conferido: os EANs não estão mais em outro produto do Consinco. Revise e aprove."
    else:
        return False
    proposta.atualizado_por = usuario
    return True


def aplicar_conferencia_migrado(proposta: m.Proposta, existente: dict | None, usuario: str | None) -> bool:
    """Item migrado conferido de novo pelo código de transição (desde 14/12/2026). O Consinco é a verdade: o código
    pode ter saído do produto, ou ido para outro, na tela de lá (ex.: conserto de um cadastro errado). Sem o código,
    o item deixa de ser migrado e volta a pendente. Devolve True se a proposta mudou."""
    if proposta.situacao not in MIGRADO:
        return False
    antes = no_consinco(proposta.id_consinco, proposta.id_familia)
    if existente:
        produto, familia = existente.get("idProduto"), existente.get("idFamilia")
        if produto == proposta.id_consinco:
            if not familia or familia == proposta.id_familia:
                return False
            proposta.id_familia = familia  # só completa ou acerta a família; a mensagem fica
            return True
        proposta.id_consinco, proposta.id_familia = produto, familia
        proposta.mensagem = (f"Conferido: o código de transição {proposta.chave_fonte} agora está no Consinco no "
                             f"{no_consinco(produto, familia)} (antes estava no {antes}). Nada foi gravado agora.")
    else:
        proposta.situacao, proposta.id_consinco, proposta.id_familia = m.PENDENTE, None, None
        proposta.mensagem = (f"Conferido: o código de transição {proposta.chave_fonte} não está mais no Consinco "
                             f"(estava no {antes}), então o item não está migrado. Revise e aprove. "
                             "Nada foi gravado agora.")
    proposta.atualizado_por = usuario
    return True


async def conferir_migrado(s: AsyncSession, proposta: m.Proposta, consinco: SessaoConsinco, usuario: str) -> bool:
    """Ao abrir a proposta de um item migrado: confere de novo no Consinco. Devolve True se a proposta mudou."""
    if proposta.situacao not in MIGRADO:
        return False
    if aplicar_conferencia_migrado(proposta, await consinco.produto_por_transicao(proposta.chave_fonte), usuario):
        await s.commit()
        return True
    return False


async def conferir_eans(s: AsyncSession, proposta: m.Proposta, consinco: SessaoConsinco, usuario: str) -> None:
    """Depois de conferir pelo código de transição (conferir_no_consinco): o item fica Inconsistente enquanto um EAN
    dele for de outro produto no Consinco, e volta a pendente quando o operador resolve na tela de lá."""
    if not confere_ean(proposta):
        return
    causa = await ean_em_outro_produto(consinco, proposta.dados_fonte.get("eans"), proposta.chave_fonte)
    if aplicar_conferencia_ean(proposta, causa, usuario):
        await s.commit()


# Recusa do Consinco a um código que já existe (ORA-00001 na chave da tabela de códigos). Testado em 10/12/2026
# (docs/testes-postman/consinco_post_SMProdutosAPI_produto_ean_repetido.txt): o POST do SMProdutos é desfeito inteiro
# e o produto não é criado.
CODIGO_REPETIDO = "MAP_PRODCODIGOPK"


async def _codigo_repetido(consinco: SessaoConsinco, payload: dict, chave: str) -> tuple[str, str]:
    """O Consinco recusou o produto por um código repetido. Descobre qual (só leituras) e devolve a situação e a
    mensagem: Inconsistente se for um EAN; senão, recusado, com o código."""
    desfeito = "O Consinco recusou o produto porque um código dele já existe lá, e desfez o cadastro inteiro"
    achados = []
    try:
        eans = [c["CodigoAcesso"] for c in payload["codigos"] if c["TipoCodigo"] == "E"]
        if causa := await ean_em_outro_produto(consinco, eans, chave):
            return m.INCONSISTENTE, causa
        for c in payload["codigos"]:
            if c["TipoCodigo"] != "E":
                achados += [f"o código {c['CodigoAcesso']} (tipo {c['TipoCodigo']}) é do "
                            f"{no_consinco(a.get('idProduto'), a.get('idFamilia'))}"
                            for a in await consinco.codigos_de_acesso(c["CodigoAcesso"], c["TipoCodigo"])]
    except ErroConector:
        pass  # a mensagem abaixo pede a conferência na tela
    if achados:
        return m.FALHA, (f"{desfeito}: {'; '.join(achados)}. Confira na tela do Consinco e corrija lá ou nos códigos "
                         "da proposta; depois aprove de novo. Nada foi gravado.")
    return m.FALHA, (f"{desfeito}. O C5Facil não achou qual é: confira os códigos da proposta na tela do Consinco e "
                     "aprove de novo. Nada foi gravado.")


async def _sem_ean_de_outro(resultado: dict, item: ItemFonte, consinco: SessaoConsinco) -> dict:
    """O produto vai ficar pendente: antes, confere se algum EAN dele já é de outro produto no Consinco."""
    try:
        causa = await ean_em_outro_produto(consinco, item.eans, item.chave)
    except (SessaoExpirada, FalhaGeral):
        raise
    except ErroConector as e:  # a aprovação confere de novo
        causa = ""
        resultado["mensagem"] = " ".join(
            x for x in (resultado.get("mensagem"), f"Os EANs não foram conferidos no Consinco: {e.mensagem}") if x)
    if causa:
        resultado.update(situacao=m.INCONSISTENTE,
                         mensagem=" ".join(x for x in (resultado.get("mensagem"), causa) if x))
    return resultado


async def _examinar(chave: str, fonte: FonteProdutos, consinco: SessaoConsinco) -> dict:
    """Consulta o Consinco primeiro (é a verdade); só lê a origem se o item ainda não existe lá.
    Se o código não é a chave de um produto na origem, procura como código auxiliar (EAN etc.). Achando, a proposta
    passa a usar a chave do produto ("chave_fonte" no resultado), que é o código de transição no Consinco."""
    try:
        existente = await consinco.produto_por_transicao(chave)
        if existente:
            return {"situacao": m.JA_CADASTRADO, "id_consinco": existente.get("idProduto"),
                    "id_familia": existente.get("idFamilia"), "mensagem": f"Já existe no Consinco como {no_consinco(existente.get('idProduto'), existente.get('idFamilia'))}."}
        item = await fonte.ler_item(chave)
        if item is not None and item.chave != chave:
            # Ex.: "00000000029554" (como sai no relatório) é o produto 29554. O código de transição é o 29554.
            nota = f"O código {chave} é o produto {item.chave} do {fonte.rotulo}."
            existente = await consinco.produto_por_transicao(item.chave)
            if existente:
                return {"chave_fonte": item.chave, "situacao": m.JA_CADASTRADO, "id_consinco": existente.get("idProduto"),
                        "id_familia": existente.get("idFamilia"), "mensagem": f"{nota} Já existe no Consinco como "
                                    f"{no_consinco(existente.get('idProduto'), existente.get('idFamilia'))}."}
            return await _sem_ean_de_outro({"chave_fonte": item.chave, "situacao": m.PENDENTE, "dados_fonte": asdict(item),
                                            "resumo": item.descricao[:300], "mensagem": nota}, item, consinco)
        if item is not None:
            return await _sem_ean_de_outro({"situacao": m.PENDENTE, "dados_fonte": asdict(item),
                                            "resumo": item.descricao[:300], "mensagem": ""}, item, consinco)

        donos = await fonte.chaves_por_codigo(chave)
        if not donos:
            return {"situacao": m.NAO_ENCONTRADO, "mensagem": (
                f"O código {chave} não existe no {fonte.rotulo}, nem como código do produto nem como código auxiliar.")}
        if len(donos) > 1:
            return {"situacao": m.NAO_ENCONTRADO, "mensagem": (
                f"O código {chave} é código auxiliar de mais de um produto do {fonte.rotulo} ({', '.join(donos)}). "
                "Prepare de novo com o código do produto que você quer.")}
        dono = donos[0]
        nota = f"Achado pelo código auxiliar {chave}: é o produto {dono} do {fonte.rotulo}."
        existente = await consinco.produto_por_transicao(dono)
        if existente:
            return {"chave_fonte": dono, "situacao": m.JA_CADASTRADO, "id_consinco": existente.get("idProduto"),
                    "id_familia": existente.get("idFamilia"), "mensagem": f"{nota} Já existe no Consinco como "
                                f"{no_consinco(existente.get('idProduto'), existente.get('idFamilia'))}."}
        item = await fonte.ler_item(dono)
        if item is None:
            return {"situacao": m.NAO_ENCONTRADO, "mensagem": f"{nota} Mas o produto {dono} não abriu no {fonte.rotulo}."}
        return await _sem_ean_de_outro({"chave_fonte": dono, "situacao": m.PENDENTE, "dados_fonte": asdict(item),
                                        "resumo": item.descricao[:300], "mensagem": nota}, item, consinco)
    except (SessaoExpirada, FalhaGeral):
        raise  # vale para todos os itens: para a preparação inteira
    except ErroConector as e:
        return {"situacao": m.PENDENTE, "mensagem": e.mensagem}


async def _aplicar(s: AsyncSession, proposta: m.Proposta, resultado: dict) -> int | None:
    """Põe o resultado de _examinar na proposta. Se o código levou a um produto que já está na lista (ex.: o EAN de
    um produto colado também pelo id), o item é ignorado: sai da lista, e a proposta que já estava cuida dele. Nesse
    caso devolve o id dela."""
    nova = resultado.get("chave_fonte")
    if nova and nova != proposta.chave_fonte:
        outra = await s.scalar(select(m.Proposta.id).where(
            m.Proposta.lote_id == proposta.lote_id, m.Proposta.chave_fonte == nova, m.Proposta.id != proposta.id))
        if outra is not None:
            await ignorar(s, proposta)
            return outra
    for campo, valor in resultado.items():
        setattr(proposta, campo, valor)
    if resultado.get("dados_fonte") is not None:
        proposta.lido_em = m.agora()
    return None


async def ignorar(s: AsyncSession, proposta: m.Proposta) -> None:
    """Tira da lista um item de um produto que já está nela (só no C5Facil; nada foi gravado por ele)."""
    lote = await s.get(m.Lote, proposta.lote_id)
    await s.delete(proposta)
    lote.total = max(0, (lote.total or 0) - 1)


async def _aplicar_ou_avisar(s: AsyncSession, proposta: m.Proposta, resultado: dict) -> None:
    """_aplicar com o operador olhando o item: se ele saiu da lista, avisa e diz qual item cuida do produto."""
    codigo = proposta.chave_fonte
    if (outra := await _aplicar(s, proposta, resultado)) is not None:
        await s.commit()
        raise JaNaLista(outra, f"O código {codigo} é do produto {resultado['chave_fonte']}, que já está nesta lista. "
                               "Este item saiu da lista; o produto continua no item dele, aberto agora.")


async def preparar_lote(
    lote_id: int, fonte: FonteProdutos, consinco: SessaoConsinco, fabrica: async_sessionmaker[AsyncSession]
) -> None:
    """Roda em segundo plano. Pode ser chamada de novo para continuar de onde parou."""
    async with fabrica() as s:
        lote = await s.get(m.Lote, lote_id)
        lote.situacao, lote.mensagem = "preparando", ""
        await s.commit()
        pendentes = (await s.scalars(
            select(m.Proposta).where(
                m.Proposta.lote_id == lote_id, m.Proposta.situacao == m.PENDENTE, m.Proposta.dados_fonte.is_(None)
            ).order_by(m.Proposta.id)
        )).all()
        lote.processados = lote.total - len(pendentes)
        await s.commit()

        try:
            for i in range(0, len(pendentes), PARALELO):
                grupo = pendentes[i:i + PARALELO]
                resultados = await asyncio.gather(*(_examinar(p.chave_fonte, fonte, consinco) for p in grupo))
                ignorados = 0
                for proposta, r in zip(grupo, resultados):
                    if await _aplicar(s, proposta, r) is not None:
                        ignorados += 1  # produto que já está na lista: saiu dela (e do total)
                lote.processados += len(grupo) - ignorados
                await s.commit()
            lote.situacao = "pronto"
        except (SessaoExpirada, FalhaGeral) as e:
            lote.situacao, lote.mensagem = "erro", e.mensagem + " Depois clique em Continuar preparação."
        except Exception:
            log.exception("falha ao preparar lote %s", lote_id)
            lote.situacao = "erro"
            lote.mensagem = "A preparação parou por um erro inesperado. Clique em Continuar preparação; se repetir, avise o suporte."
        await s.commit()
    await dados_dos_migrados(lote_id, fonte, fabrica)


async def dados_dos_migrados(lote_id: int, fonte: FonteProdutos, fabrica: async_sessionmaker[AsyncSession]) -> None:
    """A preparação não lê na origem o que já está no Consinco. A proposta mostra os dados da origem também dele
    (e a Análise cadastral vai usar): lê agora, depois da preparação. Só leitura; o que não for lido aqui é lido ao
    abrir a proposta (ler_dados_do_migrado)."""
    try:
        async with fabrica() as s:
            faltam = list((await s.scalars(select(m.Proposta).where(
                m.Proposta.lote_id == lote_id, m.Proposta.situacao.in_(MIGRADO),
                m.Proposta.dados_fonte.is_(None)).order_by(m.Proposta.id))).all())
            for i in range(0, len(faltam), PARALELO):
                grupo = faltam[i:i + PARALELO]
                itens = await asyncio.gather(*(_ler_da_origem(fonte, p.chave_fonte) for p in grupo))
                for p, item in zip(grupo, itens):
                    if item is not None:
                        p.dados_fonte, p.resumo, p.lido_em = asdict(item), item.descricao[:300], m.agora()
                await s.commit()
    except (SessaoExpirada, FalhaGeral):
        return  # fica para quando a proposta for aberta
    except Exception:
        log.exception("falha ao ler na origem os itens do lote %s que já estão no Consinco", lote_id)


async def _ler_da_origem(fonte: FonteProdutos, chave: str):
    try:
        return await fonte.ler_item(chave)
    except (SessaoExpirada, FalhaGeral):
        raise
    except ErroConector:
        return None


async def ler_dados_do_migrado(s: AsyncSession, proposta: m.Proposta, fonte: FonteProdutos) -> str:
    """Item que já está no Consinco e ainda sem os dados da origem (preparado antes de 15/12/2026 na Importação
    manual, ou leitura que falhou): lê agora, para a proposta mostrar o quadro da origem e as notas. Só leitura.
    Devolve o aviso, se não deu para ler."""
    if proposta.situacao not in MIGRADO or proposta.dados_fonte is not None:
        return ""
    try:
        item = await fonte.ler_item(proposta.chave_fonte)
    except SessaoExpirada:
        raise
    except ErroConector as e:
        return f"Não foi possível ler o item no {fonte.rotulo} agora: {e.mensagem}"
    if item is None:
        return f"O produto {proposta.chave_fonte} não abriu no {fonte.rotulo}."
    proposta.dados_fonte, proposta.resumo, proposta.lido_em = asdict(item), item.descricao[:300], m.agora()
    await s.commit()
    return ""


# --- formulário de revisão ---

async def corrigir_chave(s: AsyncSession, proposta: m.Proposta) -> None:
    """Propostas preparadas antes de 25/11/2026 guardavam o código como foi digitado. Se ele não é o id do produto na
    origem (ex.: "00000000245722" para o 245722), passa a usar o id, que é o código de transição. Obrigatório antes de
    consultar o Consinco ou gravar: com o código digitado, o C5Facil não acharia o produto e criaria outro. Se o id
    já está em outro item da lista, este sai dela (JaNaLista)."""
    chave = str((proposta.dados_fonte or {}).get("chave") or "")
    if not chave or chave == proposta.chave_fonte or proposta.situacao not in PODE_GRAVAR:
        return
    digitado = proposta.chave_fonte
    await _aplicar_ou_avisar(s, proposta, {"chave_fonte": chave})
    proposta.mensagem = f"O código {digitado} é o produto {chave} da origem."
    await s.commit()


async def conferir_no_consinco(s: AsyncSession, proposta: m.Proposta, consinco: SessaoConsinco, usuario: str) -> bool:
    """Se o item já está no Consinco, marca a proposta e devolve True. Obrigatório antes de qualquer gravação."""
    existente = await consinco.produto_por_transicao(proposta.chave_fonte)
    if not existente:
        return False
    if proposta.situacao not in (m.GRAVADO, m.JA_CADASTRADO):
        proposta.situacao = m.GRAVADO if proposta.situacao in (m.VERIFICAR, m.GRAVANDO) else m.JA_CADASTRADO
    proposta.id_consinco = existente.get("idProduto")
    proposta.id_familia = existente.get("idFamilia") or proposta.id_familia
    proposta.mensagem = (f"Está no Consinco como {no_consinco(proposta.id_consinco, existente.get('idFamilia'))}. "
                         "Nada foi gravado agora.")
    proposta.atualizado_por = usuario
    await s.commit()
    await marcar_na_lista(s, proposta)
    return True


async def marcar_na_lista(s: AsyncSession, proposta: m.Proposta) -> None:
    """O produto está no Consinco: o mesmo produto na Lista de importação (outro lote) passa a Migrado na hora.
    Só mexe no que não tem escrita em andamento; o resto é conferido pelo botão da lista."""
    if proposta.situacao not in (m.GRAVADO, m.JA_CADASTRADO):
        return
    listas = select(m.Lote.id).where(m.Lote.tipo == TIPO_LISTA, m.Lote.id != proposta.lote_id)
    origem = await s.scalar(select(m.Lote.tipo).where(m.Lote.id == proposta.lote_id))
    como = ("pela Importação manual" if origem == "importacao" else "por outra lista")
    await s.execute(
        update(m.Proposta)
        .where(m.Proposta.lote_id.in_(listas), m.Proposta.chave_fonte == proposta.chave_fonte,
               m.Proposta.situacao.in_((m.PENDENTE, m.FALHA, m.REJEITADO, m.INCONSISTENTE)))
        .values(situacao=m.JA_CADASTRADO, id_consinco=proposta.id_consinco, id_familia=proposta.id_familia,
                mensagem=(f"Gravado {como} (lista {proposta.lote_id}) como "
                          f"{no_consinco(proposta.id_consinco, proposta.id_familia)}."))
    )
    await s.commit()


def impede_ncm(params: dict) -> bool:
    """Parâmetro ncm_inexistente: só "avisar" deixa aprovar; qualquer outro valor impede (o mais seguro)."""
    return str(params.get("ncm_inexistente") or "").strip().lower() != "avisar"


async def problema_ncm(consinco: SessaoConsinco, ncm: str) -> str | None:
    """Diz o que há de errado com o NCM no Consinco (não existe ou está inativo), ou None se está certo ou vazio.
    O Consinco grava família com NCM que não existe, mas isso atrapalha outras funções dele (docs/pendencias.md)."""
    if not re.sub(r"\D", "", ncm or ""):
        return None
    achado = await consinco.ncm(ncm)
    if achado is None:
        return f"O NCM {ncm} não existe no cadastro de NCM do Consinco."
    if str(achado.get("status") or "A").upper() == "I":
        return f"O NCM {ncm} está inativo no Consinco."
    return None


async def aviso_ncm(consinco: SessaoConsinco, ncm: str, params: dict) -> str | None:
    """Aviso para a tela da proposta, ou None se o NCM está certo."""
    try:
        problema = await problema_ncm(consinco, ncm)
    except SessaoExpirada:
        raise
    except ErroConector as e:
        return f"Não foi possível conferir o NCM no Consinco: {e.mensagem}"
    if problema is None:
        return None
    if impede_ncm(params):
        return (f"{problema} Corrija o NCM ou peça o cadastro dele no Consinco: com ele assim, a família nova não é "
                "aprovada.")
    return (f"{problema} O Consinco grava assim mesmo, mas isso atrapalha outras funções dele. Corrija o NCM ou peça "
            "o cadastro dele no Consinco antes de aprovar uma família nova.")


def descricao_completa(nome_familia: str, complemento: str = "") -> str:
    """A descrição completa do produto, como o Consinco monta: nome da família + complemento. O Consinco ignora a que
    vem no POST e monta a dele, mas o CadastrosEstruturais exige o campo; vai a mesma, para a auditoria bater."""
    partes = [str(p or "").strip() for p in (nome_familia, complemento)]
    return " ".join(p for p in partes if p).upper()[:DESCRICAO_COMPLETA_MAX]


def formatar_preco(valor) -> str:
    """7.5 -> "7,50" (como o operador digita); vazio se não há preço."""
    return f"{valor:.2f}".replace(".", ",") if isinstance(valor, (int, float)) else ""


def campos_atuais(proposta: m.Proposta) -> dict:
    """O que o operador editou por último: o rascunho (planilha da Lista de importação) ou a última versão aprovada.
    Vazio se nenhum dos dois; aí os campos saem da origem (campos_da_fonte)."""
    if proposta.rascunho:
        return dict(proposta.rascunho)
    if proposta.aprovada:
        return dict(proposta.aprovada.get("campos") or {})
    return {}


async def montar_campos(s: AsyncSession, proposta: m.Proposta, fonte: FonteProdutos, consinco: SessaoConsinco) -> dict:
    """Campos editáveis do formulário. Volta com o rascunho ou com o que o operador aprovou na tentativa anterior."""
    if proposta.dados_fonte is None:
        # A preparação não chegou a ler este item (falha de conexão): lê agora, do mesmo jeito.
        await _aplicar_ou_avisar(s, proposta, await _examinar(proposta.chave_fonte, fonte, consinco))
        await s.commit()
        if proposta.situacao != m.PENDENTE or proposta.dados_fonte is None:
            return {}
    if atuais := campos_atuais(proposta):
        return {"preco": "", **atuais}
    return await campos_da_fonte(s, proposta, fonte, consinco)


async def campos_da_fonte(s: AsyncSession, proposta: m.Proposta, fonte: FonteProdutos, consinco: SessaoConsinco) -> dict:
    """A proposta como sai da origem, sem o que o operador editou. Precisa de `dados_fonte`."""
    params = await carregar(s)
    item = item_de(proposta.dados_fonte)
    unidade = await equivalente(s, "unidade", fonte.nome, item.unidade)
    campos = {
        "descricao_reduzida": (item.descricao_reduzida or item.descricao)[:DESCRICAO_REDUZIDA_MAX].strip(),
        "complemento": "",  # o VF não tem complemento do produto
        "eans": "\n".join(item.eans),
        "familia_modo": "nova",
        "seq_familia": "",
        # A família do VF não é usada: a família nova leva a descrição do produto no VF, cortada no limite. Com o
        # complemento, ela forma a descrição completa do produto no Consinco.
        "familia_nome": item.descricao[:NOME_FAMILIA_MAX].strip(),
        "preco": formatar_preco(item.preco),
        "pesavel": "S" if item.pesavel else "N",
        "permite_decimal": "S" if item.pesavel else "N",
        "ncm": item.ncm,
        "cest": item.cest,
        "embalagem_sigla": unidade or params["embalagem_sigla_padrao"],
        "embalagem_compra_sigla": "",
        "embalagem_compra_qtd": "",
        **await fornecedor_proposto(s, item, params),
        **csts_da_fonte(item, params),
    }
    # A natureza da receita do VF, na tabela do CST de saída (vazio se o código não decide sozinho).
    campos["natureza_receita"] = await natureza.proposta(consinco, campos, item.natureza_receita)
    if item.qtd_compra and item.qtd_compra != 1:
        unidade_compra = await equivalente(s, "unidade", fonte.nome, item.unidade_compra)
        campos["embalagem_compra_sigla"] = unidade_compra or item.unidade_compra
        campos["embalagem_compra_qtd"] = f"{item.qtd_compra:g}"
    return campos


async def fornecedor_proposto(s: AsyncSession, item: ItemFonte, params: dict) -> dict:
    """CNPJ e código no fornecedor sugeridos: os da nota de entrada mais recente do produto (a primeira dos blocos de
    fornecedores da proposta, que vêm pela data de emissão). Com o XML, o código é o do produto na nota (cProd); sem
    ele, a referência desse fornecedor no VF. Sem nota nenhuma, o fornecedor principal do VF, como antes. É só a
    sugestão: o operador confere na tela, e a aprovação grava o que está nela (não lê as notas)."""
    notas = await nfe.dos_fornecedores(s, item)
    for bloco in notas["fornecedores"]:
        documento = documento_valido(bloco["documento"])
        if not bloco["nota"] or not documento:
            continue
        codigo = ""
        if len(documento) == 14:  # o código F só vale com CNPJ
            if bloco["estado"] == "achado":
                codigo = str((bloco["item"] or {}).get("codigo") or "").strip()
            else:
                codigo = _referencia_da_embalagem(bloco["referencias"], item.qtd_compra)
        return {"fornecedor_cnpj": documento, "codigo_fornecedor": codigo}
    return {"fornecedor_cnpj": item.fornecedor_cnpj or params["fornecedor_cnpj_padrao"],
            "codigo_fornecedor": codigo_fornecedor_proposto(item)}


def _referencia_da_embalagem(referencias: list[dict], qtd_compra) -> str:
    """Com mais de uma referência no fornecedor, a de quantidade igual à embalagem de compra (como no principal)."""
    def quantidade(r):
        try:
            return float(str(r.get("quantidade") or "").replace(",", "."))
        except ValueError:
            return None
    validas = [r for r in referencias if str(r.get("codigo") or "").strip()]
    escolhida = next((r for r in validas if quantidade(r) == (qtd_compra or 1)), validas[0] if validas else None)
    return str(escolhida["codigo"]).strip() if escolhida else ""


def codigo_fornecedor_proposto(item) -> str:
    """O código do produto no fornecedor principal do VF (sugestão quando o produto não tem nota de entrada), que vai
    como código tipo F. Só com CNPJ: o Consinco grava o
    código F com a raiz do CNPJ. As propostas preparadas antes de 30/11/2026 guardam a referência só nos detalhes."""
    if len(item.fornecedor_cnpj or "") != 14:
        return ""
    return item.codigo_fornecedor or str((item.detalhes or {}).get("referencia no fornecedor") or "").strip()


def campos_fixos(params: dict) -> dict:
    """Campos que não aparecem na tela: valem sempre os parâmetros origem_padrao (0 = Nacional; a loja não trabalha
    com importados) e marca_padrao (1 = SEM MARCA)."""
    return {"origem": str(params.get("origem_padrao") or "").strip(),
            "id_marca": str(params.get("marca_padrao") or "").strip()}


def _quantidade(texto: str) -> float | None:
    try:
        valor = float(texto.replace(",", "."))
    except ValueError:
        return None
    return valor if valor > 0 else None


def _inteiro_se_puder(valor: float):
    return int(valor) if valor == int(valor) else valor


def documento_valido(texto: str) -> str:
    """CPF (11) ou CNPJ (14), só números; vazio se não for nenhum dos dois."""
    numeros = re.sub(r"\D", "", texto or "")
    return numeros if len(numeros) in (11, 14) else ""


# CSTs de PIS e COFINS: campo da tela -> (imposto no VF, entrada/saída, campo do dadosFamilia no Consinco)
CSTS_PIS_COFINS = {
    "cst_pis_entrada": ("PIS", "Entrada", "cstPISEntrada"),
    "cst_pis_saida": ("PIS", "Saida", "cstPISSaida"),
    "cst_cofins_entrada": ("COFINS", "Entrada", "cstCOFINSEntrada"),
    "cst_cofins_saida": ("COFINS", "Saida", "cstCOFINSSaida"),
}


def csts_da_fonte(item, params: dict) -> dict[str, str]:
    """CSTs de PIS e COFINS da tabela e do regime escolhidos em Configurações. Vazio quando a origem não informa."""
    tabela = str(params.get("pis_cofins_tabela_vf") or "Geral").strip().capitalize()
    regime = str(params.get("pis_cofins_regime_vf") or "").strip().capitalize()
    csts = {}
    for campo, (imposto, sentido, _) in CSTS_PIS_COFINS.items():
        valores = ((item.impostos_federais.get(imposto) or {}).get("tabelas") or {}).get(tabela) or {}
        csts[campo] = str(valores.get(f"cst{sentido}{regime}") or "").strip()
    return csts


def montar_payload(chave: str, campos: dict, params: dict) -> dict:
    """Converte os campos aprovados no corpo do POST /api/v4/produtos/produto. Função pura: o que sai daqui é o que vai,
    menos o código no fornecedor (F), que vai depois do produto (separar_codigo_fornecedor)."""
    erros: dict[str, str] = {}
    texto = lambda k: (campos.get(k) or "").strip()  # noqa: E731

    if not texto("descricao_reduzida"):
        erros["descricao_reduzida"] = "Informe a descrição reduzida."
    elif len(texto("descricao_reduzida")) > DESCRICAO_REDUZIDA_MAX:
        erros["descricao_reduzida"] = (f"A descrição reduzida tem {len(texto('descricao_reduzida'))} caracteres. "
                                       f"Encurte para no máximo {DESCRICAO_REDUZIDA_MAX}.")
    if len(texto("complemento")) > COMPLEMENTO_MAX:
        erros["complemento"] = (f"O complemento tem {len(texto('complemento'))} caracteres. "
                                f"Encurte para no máximo {COMPLEMENTO_MAX}.")

    eans = list(dict.fromkeys(e for e in re.split(r"[\s,;]+", campos.get("eans") or "") if e))
    for ean in eans:
        if not ean.isdigit():
            erros["eans"] = f"O código de barras {ean} tem caracteres que não são números. Corrija ou apague."

    # O PDV só vende o produto que tem pelo menos um código com IndUtilVenda = S.
    codigos = [{"TipoCodigo": "I", "CodigoAcesso": str(chave), "QtdEmbalagem": 1, "IndUtilVenda": "N"}]
    codigos += [{"TipoCodigo": "E", "CodigoAcesso": e, "QtdEmbalagem": 1, "IndUtilVenda": "S"} for e in eans]
    if not eans:
        tipo_interno = (params.get("codigo_interno_tipo") or "").strip().upper()
        if len(tipo_interno) != 1:
            erros["eans"] = ("Sem código de barras, o produto precisa do código interno para vender, mas o parâmetro "
                             "codigo_interno_tipo está vazio. Preencha em Configurações (B = Interno).")
        codigos.append({"TipoCodigo": tipo_interno, "CodigoAcesso": str(chave), "QtdEmbalagem": 1, "IndUtilVenda": "S"})

    payload = {
        # Família nova: nome + complemento. Família existente: o nome dela vem do Consinco (nome_da_familia_existente).
        "descricaoCompleta": descricao_completa(texto("familia_nome"), texto("complemento")),
        "descricaoReduzida": texto("descricao_reduzida").upper(),
        "codigos": codigos,
    }
    if texto("complemento"):
        payload["complemento"] = texto("complemento").upper()

    if campos.get("familia_modo") == "existente":
        if not texto("seq_familia").isdigit():
            erros["seq_familia"] = "Informe o número da família do Consinco."
        else:
            payload["seqFamilia"] = int(texto("seq_familia"))
            payload["descricaoCompleta"] = descricao_completa("", texto("complemento"))
        codigo_fornecedor = texto("codigo_fornecedor")
        if codigo_fornecedor:
            # Vai na embalagem de compra da família, lida no Consinco ao aprovar (embalagem_compra_da_familia).
            cnpj = documento_valido(campos.get("fornecedor_cnpj"))
            if len(codigo_fornecedor) > CODIGO_ACESSO_MAX:
                erros["codigo_fornecedor"] = (f"O código no fornecedor tem {len(codigo_fornecedor)} caracteres. "
                                              f"Encurte para no máximo {CODIGO_ACESSO_MAX}.")
            elif len(cnpj) != 14:
                erros["codigo_fornecedor"] = ("O código no fornecedor precisa do CNPJ (14 números) do fornecedor. "
                                              "Informe o CNPJ ou apague o código.")
            else:
                payload["codigos"].append({"TipoCodigo": "F", "CodigoAcesso": codigo_fornecedor, "QtdEmbalagem": 1,
                                           "IndUtilVenda": "N", "CNPJFornecedor": cnpj})
    else:
        faltando = [rotulo for chave_p, rotulo in (
            ("divisao_padrao", "divisão"), ("comprador_padrao", "comprador"),
            ("forma_abastecimento", "forma de abastecimento"), ("tributacao_padrao", "tributação"),
        ) if not str(params.get(chave_p) or "").strip()]
        if faltando:
            erros["familia_modo"] = (
                f"Falta configurar {', '.join(faltando)} para famílias novas. Peça para preencher em Configurações."
            )
        if not texto("familia_nome"):
            erros["familia_nome"] = "Informe o nome da família."
        elif len(texto("familia_nome")) > NOME_FAMILIA_MAX:
            erros["familia_nome"] = (f"O nome da família tem {len(texto('familia_nome'))} caracteres. "
                                     f"Encurte para no máximo {NOME_FAMILIA_MAX}.")
        cnpj = documento_valido(campos.get("fornecedor_cnpj"))
        if not cnpj:
            erros["fornecedor_cnpj"] = "Informe o CNPJ (14 números) ou CPF (11 números) do fornecedor."
        codigo_fornecedor = texto("codigo_fornecedor")
        if len(codigo_fornecedor) > CODIGO_ACESSO_MAX:
            erros["codigo_fornecedor"] = (f"O código no fornecedor tem {len(codigo_fornecedor)} caracteres. "
                                          f"Encurte para no máximo {CODIGO_ACESSO_MAX}.")
        elif codigo_fornecedor and len(cnpj) == 11:
            erros["codigo_fornecedor"] = ("O código no fornecedor só vale para fornecedor com CNPJ, e este tem CPF. "
                                          "Apague o código ou troque o fornecedor.")
        if texto("cest") and not texto("cest").isdigit():
            erros["cest"] = "O CEST deve ter só números."
        invalidos = [p for p, ok in (("marca_padrao (código da marca; 1 = SEM MARCA)", texto("id_marca").isdigit()),
                                     ("origem_padrao (origem da mercadoria, de 0 a 8)", texto("origem") in ORIGENS))
                     if not ok]
        if invalidos:
            erros["familia_modo"] = (f"{erros.get('familia_modo', '')} Corrija em Configurações: "
                                     f"{', '.join(invalidos)}.").strip()
        for campo in CSTS_PIS_COFINS:
            if texto(campo) and not (texto(campo).isdigit() and len(texto(campo)) == 2):
                erros[campo] = "O CST tem 2 números (ex.: 01, 50). Corrija ou deixe vazio."
        sigla_compra, qtd_compra = texto("embalagem_compra_sigla").upper(), None
        if sigla_compra or texto("embalagem_compra_qtd"):
            qtd_compra = _quantidade(texto("embalagem_compra_qtd"))
            if not sigla_compra:
                erros["embalagem_compra_sigla"] = "Informe a sigla da embalagem de compra (ex.: CX) ou apague a quantidade."
            if qtd_compra is None:
                erros["embalagem_compra_qtd"] = "Informe quantas unidades vêm na embalagem de compra."

        if not faltando:
            embalagens = [{"QtdEmbalagem": 1, "SiglaEmbalagem": texto("embalagem_sigla").upper() or "UN",
                           "Status": "A", "QtdUnitEmbalagem": 1}]
            embalagem_compra = 1
            if sigla_compra and qtd_compra and qtd_compra != 1:
                embalagem_compra = _inteiro_se_puder(qtd_compra)
                embalagens.append({"QtdEmbalagem": embalagem_compra, "SiglaEmbalagem": sigla_compra,
                                   "Status": "A", "QtdUnitEmbalagem": embalagem_compra})
            if codigo_fornecedor and len(cnpj) == 14:
                # O código do produto no fornecedor, na embalagem em que ele vende (a de compra): o Consinco usa para
                # achar o produto e converter a quantidade na entrada da nota desse fornecedor.
                payload["codigos"].append({"TipoCodigo": "F", "CodigoAcesso": codigo_fornecedor,
                                           "QtdEmbalagem": embalagem_compra, "IndUtilVenda": "N",
                                           "CNPJFornecedor": cnpj})
            divisao = {
                "numeroDivisao": int(params["divisao_padrao"]),
                "embalagemCompraPadrao": embalagem_compra,
                "idComprador": int(params["comprador_padrao"]),
                "numeroTributacao": int(params["tributacao_padrao"]),
                "finalidadeFamilia": params.get("finalidade_familia") or "R",
                "formaAbastecimento": params["forma_abastecimento"],
            }
            if str(params.get("categoria_padrao") or "").strip().isdigit():
                divisao["idCategoria"] = int(params["categoria_padrao"])
            familia = {
                "familia": texto("familia_nome").upper(),
                "idMarca": int(texto("id_marca")) if texto("id_marca").isdigit() else None,
                "pesavel": "S" if campos.get("pesavel") == "S" else "N",
                "permiteDecimal": "S" if campos.get("permite_decimal") == "S" else "N",
                "permiteMultiplicacao": "S" if params.get("permite_multiplicacao") == "S" else "N",
                "IndicadorVasilhame": "S" if params.get("familia_vasilhame") == "S" else "N",
                "codigoNBMSH": re.sub(r"\D", "", campos.get("ncm") or "") or None,
                "cestCodigo": texto("cest") or None,
                **{api: texto(campo) or None for campo, (_, _, api) in CSTS_PIS_COFINS.items()},
                "embalagem": embalagens,
                "fornecedores": [{"cnpj": cnpj, "fornecedorPrincipal": "S"}],
                "divisoes": [divisao],
            }
            payload["dadosFamilia"] = {k: v for k, v in familia.items() if v is not None}

    if erros:
        raise ErroValidacao(erros)
    return payload


async def _codigo_f_na_familia_existente(consinco: SessaoConsinco, payload: dict, familia: dict, params: dict) -> None:
    """Na família existente, o código no fornecedor (F) só vai se o fornecedor é da família no Consinco. Vai na
    embalagem de compra da divisão da família (padraoEmbCompra), como o da família nova."""
    codigo = next((c for c in payload["codigos"] if c["TipoCodigo"] == "F"), None)
    if codigo is None:
        return
    fornecedor = await consinco.fornecedor_por_documento(codigo["CNPJFornecedor"])
    ids = {f.get("idFornecedor") for f in familia.get("familiaFornecedor") or []}
    if not fornecedor or fornecedor.get("idFornecedor") not in ids:
        raise ErroValidacao({"codigo_fornecedor": (
            f"O fornecedor {codigo['CNPJFornecedor']} não é fornecedor da família {familia.get('idFamilia')} no "
            "Consinco, então o código no fornecedor não pode ir. Apague o código ou ligue o fornecedor à família na "
            "tela do Consinco. Nada foi gravado.")})
    codigo["QtdEmbalagem"] = embalagem_compra_da_familia(familia, params)


def embalagem_compra_da_familia(familia: dict, params: dict):
    """A embalagem de compra da divisão padrão da família (padraoEmbCompra); 1 se não há."""
    divisoes = familia.get("familiaDivisao") or []
    divisao = next((d for d in divisoes if str(d.get("idDivisao")) == str(params.get("divisao_padrao") or "").strip()),
                   divisoes[0] if divisoes else {})
    try:
        valor = float(divisao.get("padraoEmbCompra") or 1)
    except (TypeError, ValueError):
        valor = 1
    return _inteiro_se_puder(valor) if valor > 0 else 1


async def _descricao_repetida(consinco: SessaoConsinco, descricao: str) -> None:
    """Outro produto do Consinco já tem esta descrição completa (nome da família + complemento)? Recusa, porque os
    dois ficariam iguais na tela e no cupom. O filtro do GET ainda não foi testado no Postman (docs/pendencias.md):
    a comparação é refeita aqui, então um filtro que não funciona só deixa de achar."""
    for produto in await consinco.produtos_por_descricao(descricao):
        if str(produto.get("descricaoCompleta") or "").strip().upper() == descricao.strip().upper():
            raise ErroValidacao({"complemento": (
                f"O produto {produto.get('idProduto')} do Consinco já tem a descrição “{descricao}”. Use outro "
                "complemento. Nada foi gravado.")})


def separar_codigo_fornecedor(payload: dict) -> tuple[dict, dict | None]:
    """Tira o código no fornecedor (F) do POST do SMProdutos. Ele vai logo depois do produto, pelo produto-codigo
    (AJUSTES_DO_PRODUTO). Devolve (payload sem o F, o F ou None)."""
    codigo = next((c for c in payload["codigos"] if c["TipoCodigo"] == "F"), None)
    if codigo is None:
        return payload, None
    return {**payload, "codigos": [c for c in payload["codigos"] if c is not codigo]}, codigo


MARCA_PRECO = " Preço de venda: "  # começo da parte da mensagem que fala do preço (trocada a cada tentativa)


def preco_aprovado(campos: dict, params: dict) -> dict | None:
    """O preço de venda da proposta, conferido. None se a gravação de preço está desligada (precos_gravacao)."""
    if not precos.gravacao_ligada(params):
        return None
    texto = str(campos.get("preco") or "").replace("R$", "").strip()
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        valor = round(float(texto), 2)
    except ValueError:
        valor = 0
    if valor <= 0:
        raise ErroValidacao({"preco": "Informe o preço de venda, maior que zero (ex.: 7,49). Nada foi gravado."})
    try:
        precos.configuracao(params)
    except ErroConector as e:
        raise ErroValidacao({"preco": f"{e.mensagem} Nada foi gravado."})
    return {"valor": valor, "situacao": "pendente"}


async def aprovar_e_gravar(
    s: AsyncSession, proposta: m.Proposta, campos: dict, consinco: SessaoConsinco, fonte_nome: str
) -> None:
    """Grava a versão aprovada. Ordem: validar → consultar o Consinco → reservar a proposta → uma única escrita."""
    await corrigir_chave(s, proposta)
    if proposta.situacao not in PODE_GRAVAR:
        raise ErroConector(f"Este item está como “{m.ROTULOS[proposta.situacao]}” e não pode ser gravado agora.")

    params = await carregar(s)
    campos = {**campos, **campos_fixos(params)}  # origem e marca não estão na tela
    metodo = metodo_de_cadastro(proposta, params)
    payload = montar_payload(proposta.chave_fonte, campos, params)
    if metodo == m.ESTRUTURAIS and (erros := estruturais.validar(campos, params, payload)):
        raise ErroValidacao(erros)
    preco = preco_aprovado(campos, params)

    if await conferir_no_consinco(s, proposta, consinco, consinco.usuario):
        return
    if not estruturais.iniciado(proposta.aprovada):  # começado, cada código é conferido antes do POST dele
        eans = [c["CodigoAcesso"] for c in payload["codigos"] if c["TipoCodigo"] == "E"]
        if causa := await ean_em_outro_produto(consinco, eans, proposta.chave_fonte):
            raise ErroValidacao({"eans": causa})
    if "seqFamilia" in payload:
        familia = await consinco.familia(payload["seqFamilia"], expandir="familiaFornecedor,familiaDivisao")
        if not familia:
            raise ErroValidacao({"seq_familia": (
                f"A família {payload['seqFamilia']} não existe no Consinco. Confira o número ou procure pelo nome. "
                "Nada foi gravado.")})
        payload["descricaoCompleta"] = descricao_completa(familia.get("nomeFamilia") or "", campos.get("complemento"))
        await _codigo_f_na_familia_existente(consinco, payload, familia, params)
        if campos.get("familia_de"):  # membro de um grupo de família (Lista de importação)
            await _descricao_repetida(consinco, payload["descricaoCompleta"])
    fornecedor = None
    if "dadosFamilia" in payload and impede_ncm(params) and not estruturais.iniciado(proposta.aprovada):
        # Cadastro pelo CadastrosEstruturais já começado: a família já está no Consinco; o NCM não vai de novo.
        if problema := await problema_ncm(consinco, campos.get("ncm", "")):
            raise ErroValidacao({"ncm": (
                f"{problema} Corrija o NCM ou peça o cadastro dele no Consinco e aprove de novo. Nada foi gravado.")})
    natureza_aprovada = None
    if "dadosFamilia" in payload:
        # Num cadastro pelo CadastrosEstruturais já começado, a família já existe: a natureza não é cobrada de novo.
        natureza_aprovada, erro = await natureza.aprovada(consinco, campos,
                                                         obrigatoria=not estruturais.iniciado(proposta.aprovada))
        if erro:
            raise ErroValidacao({"natureza_receita": f"{erro} Nada foi gravado."})
        cnpj = payload["dadosFamilia"]["fornecedores"][0]["cnpj"]
        fornecedor = await consinco.fornecedor_por_documento(cnpj)
        if not fornecedor:
            raise ErroValidacao({"fornecedor_cnpj": (
                f"O fornecedor {cnpj} ainda não está cadastrado no Consinco. Cadastre-o no quadro Fornecedor e aprove de novo."
            )})

    if metodo == m.ESTRUTURAIS:
        passos = estruturais.montar_passos(proposta.chave_fonte, payload, campos, params,
                                           (fornecedor or {}).get("idFornecedor"), natureza_aprovada)
        aprovada = {"campos": campos, "metodo": m.ESTRUTURAIS, "payload": estruturais.resumo_payload(passos),
                    **estruturais.aproveitar_anterior(passos, proposta.aprovada, payload)}
    else:
        payload, codigo_fornecedor = separar_codigo_fornecedor(payload)
        aprovada = {"campos": campos, "metodo": m.SMPRODUTOS, "payload": payload}
        if codigo_fornecedor:  # vai logo depois do produto (completar_familia), com idProduto e idFamilia dele
            aprovada["codigo_fornecedor"] = {"valor": codigo_fornecedor["CodigoAcesso"], "situacao": "pendente",
                                             "corpo": estruturais.corpo_do_codigo(codigo_fornecedor)}
    if preco:  # vai logo depois do produto (completar_preco)
        aprovada["preco"] = preco
    if metodo == m.SMPRODUTOS and "dadosFamilia" in payload:
        # O POST do produto não aceita estes campos: vão logo depois, na família recém-criada (AJUSTES_FAMILIA).
        aprovada["origem"] = {"valor": campos["origem"], "situacao": "pendente",
                              "id_divisao": payload["dadosFamilia"]["divisoes"][0]["numeroDivisao"]}
        ipi = str(params.get("familia_ipi_conforme_ncm") or "").strip().upper()
        if ipi:  # vazio: não mexe (o PATCH /Familia devolveu 400 nos testes de 17/11/2026)
            aprovada["ipi_ncm"] = {"valor": "S" if ipi == "S" else "N", "situacao": "pendente"}
        if natureza_aprovada:
            aprovada["natureza"] = {**natureza_aprovada, "situacao": "pendente"}
        lista = str(params.get("familia_lista_venda") or "").strip()
        status_lista = str(params.get("familia_lista_venda_status") or "").strip().upper()
        if lista and (not lista.isdigit() or status_lista not in ("A", "I")):
            raise ErroValidacao({"familia_modo": (
                "A lista de venda das famílias novas está errada em Configurações: familia_lista_venda precisa ser "
                "um número e familia_lista_venda_status, A ou I. Corrija e aprove de novo. Nada foi gravado."
            )})
        if lista:
            aprovada["lista_venda"] = {"valor": lista, "status": status_lista, "situacao": "pendente"}

    # Reserva atômica: dois cliques (ou dois operadores) não gravam o mesmo item duas vezes.
    reservado = await s.execute(
        update(m.Proposta)
        .where(m.Proposta.id == proposta.id, m.Proposta.situacao.in_(PODE_GRAVAR))
        .values(situacao=m.GRAVANDO, aprovada=aprovada, rascunho=None, atualizado_por=consinco.usuario, mensagem="")
    )
    await s.commit()
    if reservado.rowcount != 1:
        raise ErroConector("Outra pessoa já está gravando este item. Atualize a página.")
    await s.refresh(proposta)

    if metodo == m.ESTRUTURAIS:
        await gravar_pelo_estruturais(s, proposta, consinco, fonte_nome)
        await completar_preco(s, proposta, consinco)
        await marcar_na_lista(s, proposta)
        return
    try:
        resposta = await consinco.criar_produto(payload, referencia=f"{fonte_nome}:{proposta.chave_fonte}")
    except ResultadoIncerto as e:
        proposta.situacao, proposta.mensagem = m.VERIFICAR, e.mensagem
    except ErroConector as e:
        proposta.situacao, proposta.mensagem = m.FALHA, e.mensagem
        if CODIGO_REPETIDO in e.mensagem:
            proposta.situacao, proposta.mensagem = await _codigo_repetido(consinco, payload, proposta.chave_fonte)
    else:
        resposta = resposta if isinstance(resposta, dict) else {}
        proposta.situacao = m.GRAVADO
        proposta.id_consinco = resposta.get("seqProduto")
        familia = resposta.get("seqFamilia") or payload.get("seqFamilia")
        proposta.id_familia = familia
        proposta.mensagem = f"Gravado no Consinco como {no_consinco(proposta.id_consinco, familia)}."
        if resposta.get("seqFamilia"):
            proposta.aprovada = {**proposta.aprovada, "seq_familia": resposta["seqFamilia"]}
    await s.commit()
    if proposta.situacao == m.GRAVADO:
        await completar_familia(s, proposta, consinco, fonte_nome)
        await completar_preco(s, proposta, consinco)
        await marcar_na_lista(s, proposta)


def metodo_de_cadastro(proposta: m.Proposta, params: dict) -> str:
    """O do parâmetro cadastro_produto_api, salvo se um cadastro pelo CadastrosEstruturais já começou: termina por ele."""
    if estruturais.iniciado(proposta.aprovada):
        return m.ESTRUTURAIS
    metodo = str(params.get("cadastro_produto_api") or "").strip().lower()
    if metodo not in m.METODOS_CADASTRO:
        raise ErroValidacao({"familia_modo": (
            f"O parâmetro cadastro_produto_api está como “{metodo}”. Em Configurações, escolha smprodutos ou "
            "estruturais. Nada foi gravado.")})
    return metodo


async def gravar_pelo_estruturais(s: AsyncSession, proposta: m.Proposta, consinco: SessaoConsinco,
                                  fonte_nome: str) -> None:
    """Grava os passos que faltam (estruturais.executar) e atualiza a situação da proposta."""
    estado = copy.deepcopy(proposta.aprovada)

    async def salvar():
        proposta.aprovada = copy.deepcopy(estado)
        await s.commit()

    try:
        erro = await estruturais.executar(consinco, estado, proposta.chave_fonte,
                                          f"{fonte_nome}:{proposta.chave_fonte}", salvar)
    except SessaoExpirada as e:
        _situacao_pelo_estruturais(proposta, estado, e.mensagem)
        await s.commit()
        raise
    _situacao_pelo_estruturais(proposta, estado, erro)
    await s.commit()


def _situacao_pelo_estruturais(proposta: m.Proposta, estado: dict, erro: str | None) -> None:
    proposta.aprovada = copy.deepcopy(estado)
    if estado.get("id_produto"):
        # O produto existe: o que faltar é completado pelo botão, como os ajustes da família.
        proposta.situacao, proposta.id_consinco = m.GRAVADO, estado["id_produto"]
        proposta.id_familia = estado.get("seq_familia") or proposta.id_familia
        proposta.mensagem = (f"Gravado no Consinco como {no_consinco(estado['id_produto'], estado.get('seq_familia'))}"
                             " (CadastrosEstruturaisAPI).")
        if erro:
            proposta.mensagem += f" Mas falta gravar: {erro}. Abra o item e clique em Completar o cadastro."
        return
    incerto = any(p.get("situacao") == "incerto" for p in estado["passos"])
    proposta.situacao = m.VERIFICAR if incerto else m.FALHA
    proposta.mensagem = f"Não foi gravado o passo {erro}." if erro else "O produto não foi gravado."
    if estado.get("seq_familia") and any(p["parte"] == "familia" and p["situacao"] == "gravado"
                                         for p in estado["passos"]):
        proposta.mensagem += (f" A família {estado['seq_familia']} já foi criada no Consinco. Ao aprovar de novo, o "
                              "C5Facil confere no Consinco e continua de onde parou, sem enviar de novo o que já foi "
                              "gravado.")
    elif incerto:
        proposta.mensagem += " O C5Facil confere no Consinco antes de qualquer nova tentativa."


def _pendentes_do_cadastro(proposta: m.Proposta) -> dict[str, str]:
    """Ajustes (SMProdutos) ou passos (CadastrosEstruturais) que faltam depois que o produto existe."""
    if proposta.situacao != m.GRAVADO:
        return {}
    aprovada = proposta.aprovada or {}
    if aprovada.get("metodo") == m.ESTRUTURAIS:
        return estruturais.pendentes(aprovada)
    return {rotulo: aprovada[chave]["valor"] for chave, (rotulo, _, _) in AJUSTES_DO_PRODUTO.items()
            if aprovada.get(chave) and aprovada[chave].get("situacao") != "gravado"}


def _preco_pendente(proposta: m.Proposta) -> dict | None:
    preco = (proposta.aprovada or {}).get("preco")
    if proposta.situacao != m.GRAVADO or not isinstance(preco, dict) or preco.get("situacao") == "gravado":
        return None
    return preco


def ajustes_pendentes(proposta: m.Proposta) -> dict[str, str]:
    """O que ainda falta gravar depois que o produto existe: {rótulo: valor aprovado ou situação}."""
    pendentes = _pendentes_do_cadastro(proposta)
    if preco := _preco_pendente(proposta):
        pendentes["Preço de venda"] = f"R$ {formatar_preco(preco['valor'])}"
    return pendentes


def _ja_esta_na_familia(familia: dict, onde: str, campo: str, ajuste: dict) -> bool:
    if onde == "lista":
        return any(str(lista.get("idLista")) == ajuste["valor"] and lista.get("status") == ajuste["status"]
                   for lista in familia.get("listaVenda") or [])
    if onde == "natureza":
        return (natureza.numero(familia.get("codNatRec")) == natureza.numero(ajuste["valor"])
                and natureza.numero(familia.get("seqNatRec")) == natureza.numero(ajuste["id_item"]))
    if onde == "divisao":
        atual = next((d for d in familia.get("familiaDivisao") or []
                      if d.get("idDivisao") == ajuste["id_divisao"]), None) or {}
    else:
        atual = familia
    return str(atual.get(campo) or "") == ajuste["valor"]


def _ja_tem_outra_versao(familia: dict, onde: str, ajuste: dict) -> str | None:
    """A lista já ligada com outro status: o Consinco recusa um segundo POST e não há rota para trocar o status."""
    if onde != "lista":
        return None
    for lista in familia.get("listaVenda") or []:
        if str(lista.get("idLista")) == ajuste["valor"]:
            return (f"a família já tem a lista {ajuste['valor']} com status {lista.get('status')}, e não "
                    f"{ajuste['status']}; troque o Mix na tela de família do Consinco")
    return None


async def _gravar_na_familia(consinco: SessaoConsinco, seq_familia: int, onde: str, campo: str, ajuste: dict,
                             referencia: str) -> None:
    if onde == "lista":
        await consinco.incluir_lista_venda(
            {"idFamilia": seq_familia, "idLista": int(ajuste["valor"]), "status": ajuste["status"]}, referencia=referencia,
            metodo_cadastro=m.SMPRODUTOS)
        return
    operacoes = [{"op": "replace", "path": f"/{campo}", "value": ajuste["valor"]}]
    if onde == "natureza":  # codNatRec = código como número; seqNatRec = idItem da tabela auxiliar
        operacoes = [{"op": "replace", "path": "/codNatRec", "value": natureza.numero(ajuste["valor"])},
                     {"op": "replace", "path": "/seqNatRec", "value": ajuste["id_item"]}]
    if onde == "divisao":
        await consinco.alterar_divisao_da_familia(seq_familia, ajuste["id_divisao"], operacoes, referencia=referencia,
                                                  metodo_cadastro=m.SMPRODUTOS)
    else:
        await consinco.alterar_familia(seq_familia, operacoes, referencia=referencia, metodo_cadastro=m.SMPRODUTOS)


async def _ajustar(consinco: SessaoConsinco, proposta: m.Proposta, familia: dict | None, seq_familia, chave: str,
                   ajuste: dict, referencia: str) -> str | None:
    """Um ajuste depois do produto (AJUSTES_DO_PRODUTO): confere no Consinco e grava só se falta. Atualiza
    ajuste["situacao"] e devolve o motivo, se não ficou gravado."""
    _, onde, campo = AJUSTES_DO_PRODUTO[chave]
    if onde == "codigo" and not proposta.id_consinco:
        ajuste["situacao"] = "falha"
        return "não foi possível saber o número do produto no Consinco"
    if onde == "codigo":
        corpo = {**ajuste["corpo"], "idProduto": proposta.id_consinco, "idFamilia": seq_familia}
        ja_esta, conflito = await estruturais.codigo_no_consinco(consinco, corpo, proposta.id_consinco)
    elif not familia:
        ajuste["situacao"] = "falha"
        return "não foi possível encontrar a família do produto no Consinco"
    else:
        ja_esta = _ja_esta_na_familia(familia, onde, campo, ajuste)
        conflito = _ja_tem_outra_versao(familia, onde, ajuste)
    if ja_esta:
        ajuste["situacao"] = "gravado"
        return None
    if conflito:
        ajuste["situacao"] = "falha"
        return conflito
    try:
        if onde == "codigo":
            await consinco.incluir_cadastro("codigo", corpo, referencia=referencia, metodo_cadastro=m.SMPRODUTOS)
        else:
            await _gravar_na_familia(consinco, seq_familia, onde, campo, ajuste, referencia)
    except SessaoExpirada:
        raise
    except ResultadoIncerto as e:
        ajuste["situacao"] = "incerto"
        return e.mensagem
    except ErroConector as e:
        ajuste["situacao"] = "falha"
        return e.mensagem
    ajuste["situacao"] = "gravado"
    return None


async def completar_familia(s: AsyncSession, proposta: m.Proposta, consinco: SessaoConsinco, fonte_nome: str) -> None:
    """Grava depois do produto o que o POST não aceita: os ajustes da família e o código no fornecedor
    (AJUSTES_DO_PRODUTO). Consulta antes; uma tentativa para cada um. No cadastro pelo CadastrosEstruturais, grava os
    passos que faltam."""
    if not _pendentes_do_cadastro(proposta):
        return
    if (proposta.aprovada or {}).get("metodo") == m.ESTRUTURAIS:
        await gravar_pelo_estruturais(s, proposta, consinco, fonte_nome)
        return
    aprovada = dict(proposta.aprovada)
    # Propostas antigas guardavam a família só dentro da origem.
    seq_familia = aprovada.get("seq_familia") or (aprovada.get("origem") or {}).get("seq_familia")
    if not seq_familia:
        existente = await consinco.produto_por_transicao(proposta.chave_fonte) or {}
        seq_familia = existente.get("idFamilia")
    familia = await consinco.familia(seq_familia, expandir="familiaDivisao,listaVenda") if seq_familia else None
    aprovada["seq_familia"] = seq_familia
    produto = f"Gravado no Consinco como {no_consinco(proposta.id_consinco, seq_familia)}."

    erros = []
    for chave, (rotulo, _, _) in AJUSTES_DO_PRODUTO.items():
        ajuste = dict(aprovada.get(chave) or {})
        if not ajuste or ajuste.get("situacao") == "gravado":
            continue
        erro = await _ajustar(consinco, proposta, familia, seq_familia, chave, ajuste,
                              f"{fonte_nome}:{proposta.chave_fonte}")
        aprovada[chave] = ajuste
        if erro:
            erros.append(f"{rotulo} ({erro})")
    proposta.aprovada = aprovada

    gravados = " ".join(f"{AJUSTES_DO_PRODUTO[c][0]}: {aprovada[c]['valor']}." for c in AJUSTES_DO_PRODUTO
                        if (aprovada.get(c) or {}).get("situacao") == "gravado")
    proposta.mensagem = f"{produto} {gravados}".strip()
    if erros:
        proposta.mensagem += f" Mas falta gravar: {'; '.join(erros)}. Abra o item e clique em Completar o cadastro."
    await s.commit()


async def completar(s: AsyncSession, proposta: m.Proposta, consinco: SessaoConsinco, fonte_nome: str) -> None:
    """Botão “Completar o cadastro”: o que faltou da família (ou dos passos) e o preço."""
    await completar_familia(s, proposta, consinco, fonte_nome)
    await completar_preco(s, proposta, consinco)


async def completar_preco(s: AsyncSession, proposta: m.Proposta, consinco: SessaoConsinco) -> None:
    """Grava o preço aprovado, depois que o produto existe. Uma tentativa; antes, o C5Facil consulta o Consinco e os
    envios recentes (precos.gravar_preco_novo), então uma nova tentativa não repete às cegas."""
    preco = _preco_pendente(proposta)
    if not preco or not proposta.id_consinco:
        return
    preco = dict(preco)
    try:
        resultado = await precos.gravar_preco_novo(s, consinco, id_produto=proposta.id_consinco,
                                                   chave=proposta.chave_fonte, preco=preco["valor"])
    except SessaoExpirada:
        raise
    except ResultadoIncerto as e:
        preco["situacao"], texto = "incerto", (f"sem resposta ({e.mensagem}). Confira na tela do Consinco antes de "
                                               "clicar em Completar o cadastro")
    except precos.ForaDoSegmento as e:
        preco["situacao"], texto = "falha", (f"não foi gravado, porque {e.motivo}. Ative o produto nesse segmento na "
                                             "tela do Consinco; depois abra o item e clique em Completar o cadastro")
    except ErroConector as e:
        preco["situacao"], texto = "falha", f"não foi gravado ({e.mensagem}). Abra o item e clique em Completar o cadastro"
    else:
        preco["situacao"], texto = "gravado", resultado["mensagem"]
        if resultado.get("seq_log_preco"):
            preco["seq_log_preco"] = resultado["seq_log_preco"]
    proposta.aprovada = {**proposta.aprovada, "preco": preco}
    proposta.mensagem = f"{proposta.mensagem.split(MARCA_PRECO)[0]}{MARCA_PRECO}{texto.rstrip('.')}."
    await s.commit()


def gravacao_travada(proposta: m.Proposta, limite_segundos: float) -> bool:
    """Uma proposta 'gravando' há muito tempo provavelmente perdeu a resposta (queda do C5Facil)."""
    if proposta.situacao != m.GRAVANDO:
        return False
    atualizado = proposta.atualizado_em
    if atualizado.tzinfo is None:
        atualizado = atualizado.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - atualizado > timedelta(seconds=limite_segundos)


async def conferir_travada(s: AsyncSession, proposta: m.Proposta, consinco: SessaoConsinco, limite_segundos: float) -> None:
    if not gravacao_travada(proposta, limite_segundos):
        raise ErroConector("Este item ainda está sendo gravado. Aguarde um pouco e atualize a página.")
    if not await conferir_no_consinco(s, proposta, consinco, consinco.usuario):
        proposta.situacao = m.VERIFICAR
        proposta.mensagem = "Conferido: o item não está no Consinco. Revise e aprove de novo."
        await s.commit()


async def rejeitar(s: AsyncSession, proposta: m.Proposta, usuario: str) -> None:
    if proposta.situacao not in (m.PENDENTE, m.FALHA, m.INCONSISTENTE):
        raise ErroConector(f"Este item está como “{m.ROTULOS[proposta.situacao]}” e não pode ser rejeitado.")
    proposta.situacao, proposta.atualizado_por, proposta.mensagem = m.REJEITADO, usuario, "Rejeitado pelo operador."
    await s.commit()


async def reabrir(s: AsyncSession, proposta: m.Proposta, usuario: str) -> None:
    if proposta.situacao != m.REJEITADO:
        raise ErroConector("Só itens rejeitados podem ser reabertos.")
    proposta.situacao, proposta.atualizado_por, proposta.mensagem = m.PENDENTE, usuario, ""
    await s.commit()
