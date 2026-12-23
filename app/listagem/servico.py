"""Listagem de produtos e famílias do Consinco.

A sincronização só lê do Consinco (famílias, produtos, códigos, fornecedores, marcas, tributações e
preços, página por página) e troca a
cópia local (tabelas catalogo_*) de uma vez, só quando a leitura inteira deu certo. Se parar no meio, a listagem
continua com a cópia anterior. A cópia serve só para a tela: importação e preços continuam consultando o Consinco."""

import logging
from collections import defaultdict

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import models as m
from app.conectores.consinco import EXPANDIR_FAMILIA, SessaoConsinco, documento_da_pessoa
from app.conectores.erros import ErroConector, SessaoExpirada
from app.models import agora
from app.parametros import carregar
from app.precos.servico import configuracao, preco_da_embalagem

log = logging.getLogger(__name__)

ANDAMENTO, PRONTO, ERRO = "andamento", "pronto", "erro"

# Colunas da tabela: (chave, título, tipo). tipo "numero" ordena como número; "texto" em ordem alfabética, com os
# números dentro do texto em ordem numérica.
COLUNAS = [
    ("familia", "Família", "numero"),
    ("familia_nome", "Nome da família", "texto"),
    ("produto", "Produto", "numero"),
    ("descricao_completa", "Descrição completa", "texto"),
    ("descricao_reduzida", "Descrição reduzida", "texto"),
    ("preco", "Preço", "numero"),
    ("codigos", "Códigos de acesso", "texto"),
    ("embalagens", "Embalagens", "texto"),
    ("fornecedores", "Fornecedores", "texto"),
    ("marca", "Marca", "texto"),
    ("ncm", "NCM", "texto"),
    ("cest", "CEST", "texto"),
    ("tributacao", "Tributação", "texto"),
    ("cst_pis_entrada", "CST PIS entrada", "texto"),
    ("cst_cofins_entrada", "CST COFINS entrada", "texto"),
    ("cst_pis_saida", "CST PIS saída", "texto"),
    ("cst_cofins_saida", "CST COFINS saída", "texto"),
    ("natureza_receita", "Natureza da receita", "texto"),
    ("criticas", "Críticas abertas", "numero"),
]


def _texto(valor, digitos: int = 0) -> str:
    """Valor do Consinco como texto. Número inteiro volta sem ",0"; `digitos` completa com zeros (CST 1 -> 01)."""
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    texto = str(valor).strip()
    return texto.zfill(digitos) if digitos and texto.isdigit() else texto


def _quantidade(valor) -> str:
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return _texto(valor)
    return str(int(numero)) if numero.is_integer() else f"{numero:g}".replace(".", ",")


def _marca(familia: dict, marcas: dict) -> str:
    """"1 SEM MARCA": o idMarca da família com o nome do GET /api/v1/Marca."""
    id_marca = familia.get("idMarca")
    if id_marca is None:
        return ""
    marca = marcas.get(id_marca) or familia.get("marca")
    nome = marca.get("nomeMarca") if isinstance(marca, dict) else None
    return f"{_texto(id_marca)} {_texto(nome)}".strip()


def dados_da_familia(familia: dict, fornecedores: dict[int, dict], tributacoes: dict | None = None,
                     marcas: dict | None = None) -> dict:
    """Linha de catalogo_familia a partir do GET /api/v1/Familia com Expand=familiaEmbalagem,familiaFornecedor,
    familiaDivisao. A tributação fica na divisão da família; o nome dela vem do GET /api/v1/Tributacao."""
    tributacoes = tributacoes or {}
    por_divisao = [{"divisao": d.get("idDivisao"), "id": d.get("idTributacao"),
                    "descricao": _texto((tributacoes.get(d.get("idTributacao")) or {}).get("descricao"))}
                   for d in familia.get("familiaDivisao") or [] if d.get("idTributacao") is not None]
    por_divisao.sort(key=lambda t: (t["divisao"] is None, t["divisao"] or 0))
    embalagens = [{"embalagem": _texto(e.get("embalagem")), "qtd": _quantidade(e.get("qtdPorEmbalagem")),
                   "ativa": e.get("status") in (None, "A")}
                  for e in familia.get("familiaEmbalagem") or []]
    vinculos = []
    for v in familia.get("familiaFornecedor") or []:
        forn = fornecedores.get(v.get("idFornecedor")) or {}
        pessoa = forn.get("pessoa") or {}
        vinculos.append({"id": v.get("idFornecedor"), "principal": v.get("principal") == "S",
                         "nome": forn.get("fornecedor") or pessoa.get("nomeRazaoSocial") or "",
                         "documento": documento_da_pessoa(pessoa) if pessoa else ""})
    vinculos.sort(key=lambda v: (not v["principal"], v["nome"]))
    return {
        "id_familia": familia["idFamilia"],
        "nome": _texto(familia.get("nomeFamilia")),
        "ncm": _texto(familia.get("codNbmsh")),
        "cest": _texto(familia.get("codCest"), 7),
        "cst_pis_entrada": _texto(familia.get("situacaoNfPis"), 2),
        "cst_cofins_entrada": _texto(familia.get("situacaoNfCofins"), 2),
        "cst_pis_saida": _texto(familia.get("situacaoNfPisSai"), 2),
        "cst_cofins_saida": _texto(familia.get("situacaoNfCofinsSai"), 2),
        "natureza_receita": _texto(familia.get("codNatRec")),
        "tributacoes": por_divisao,
        "marca": _marca(familia, marcas or {}),
        "embalagens": embalagens,
        "fornecedores": vinculos,
    }


def dados_do_produto(produto: dict, codigos: list[dict], precos: list[dict], embalagem: float) -> dict:
    """Linha de catalogo_produto: GET /api/v1/Produto, os códigos do produto-codigo e o preço de venda do
    precos-produtos na embalagem do parâmetro precos_embalagem_consinco."""
    lista = [{"codigo": _texto(c.get("codigoAcesso")), "tipo": _texto(c.get("tipoCodigo")),
              "embalagem": _quantidade(c.get("qtdPorEmbalagem") or 1), "venda": c.get("indUtilVenda") == "S"}
             | ({"fornecedor": _texto(c.get("cgcFornecedor"))} if _texto(c.get("tipoCodigo")) == "F" else {})
             for c in codigos]
    lista.sort(key=lambda c: (c["tipo"] != "E", c["tipo"], c["codigo"]))
    preco, _ = preco_da_embalagem(precos, embalagem)
    return {
        "id_produto": produto["idProduto"],
        "id_familia": produto.get("idFamilia"),
        "descricao_completa": _texto(produto.get("descricaoCompleta")),
        "descricao_reduzida": _texto(produto.get("descricaoReduzida")),
        "preco": preco,
        "codigos": lista,
    }


async def _atualizar(fabrica: async_sessionmaker[AsyncSession], sinc_id: int, **campos) -> None:
    async with fabrica() as s:
        await s.execute(update(m.Sincronizacao).where(m.Sincronizacao.id == sinc_id).values(**campos))
        await s.commit()


async def sincronizar(sinc_id: int, consinco: SessaoConsinco, fabrica: async_sessionmaker[AsyncSession]) -> None:
    """Lê tudo do Consinco e troca a cópia local. Só leitura no Consinco: nada é gravado lá."""

    def andamento(texto: str):
        async def ao_ler(total: int):
            await _atualizar(fabrica, sinc_id, etapa=f"{texto}: {total} lido(s)")
        return ao_ler

    try:
        async with fabrica() as s:
            cfg = configuracao(await carregar(s))
        familias = await consinco.todas_familias(andamento("Famílias"))
        produtos = await consinco.todos_produtos(andamento("Produtos"))
        # Família de um produto que não veio na lista (página repetida ou cadastro feito durante a leitura): lê uma a uma.
        lidas = {f.get("idFamilia") for f in familias}
        for id_familia in sorted({p["idFamilia"] for p in produtos if p.get("idFamilia") is not None} - lidas):
            if familia := await consinco.familia(id_familia, expandir=EXPANDIR_FAMILIA):
                familias.append(familia)
        codigos = await consinco.todos_codigos(andamento("Códigos de acesso"))
        fornecedores = await consinco.todos_fornecedores(andamento("Fornecedores"))
        tributacoes = await consinco.todas_tributacoes(andamento("Tributações"))
        marcas = await consinco.todas_marcas(andamento("Marcas"))
        precos = await consinco.todos_precos(cfg["empresa"], cfg["segmento"], andamento("Preços"))
        await _atualizar(fabrica, sinc_id, etapa="Gravando a listagem no C5Facil")

        por_fornecedor = {f.get("idFornecedor"): f for f in fornecedores}
        por_tributacao = {t.get("idTributacao"): t for t in tributacoes}
        por_marca = {mc.get("idMarca"): mc for mc in marcas}
        codigos_do_produto, precos_do_produto = defaultdict(list), defaultdict(list)
        for c in codigos:
            codigos_do_produto[c.get("idProduto")].append(c)
        for p in precos:
            precos_do_produto[p.get("IdProduto")].append(p)
        linhas_familia = [dados_da_familia(f, por_fornecedor, por_tributacao, por_marca) for f in familias if f.get("idFamilia") is not None]
        linhas_produto = [dados_do_produto(p, codigos_do_produto[p["idProduto"]], precos_do_produto[p["idProduto"]],
                                           cfg["embalagem"])
                          for p in produtos if p.get("idProduto") is not None]

        # Troca a cópia local inteira numa transação só (são tabelas do C5Facil; no Consinco nada é apagado).
        async with fabrica() as s:
            await s.execute(delete(m.CatalogoProduto))
            await s.execute(delete(m.CatalogoFamilia))
            s.add_all([m.CatalogoFamilia(**d) for d in linhas_familia])
            s.add_all([m.CatalogoProduto(**d) for d in linhas_produto])
            sinc = await s.get(m.Sincronizacao, sinc_id)
            sinc.situacao, sinc.concluido_em, sinc.etapa = PRONTO, agora(), ""
            sinc.familias, sinc.produtos = len(linhas_familia), len(linhas_produto)
            sinc.mensagem = f"{len(linhas_familia)} família(s) e {len(linhas_produto)} produto(s) lidos do Consinco."
            await s.commit()
            iniciado_por = sinc.iniciado_por
        await _analisar_depois(fabrica, iniciado_por)
    except (ErroConector, SessaoExpirada) as e:
        await _atualizar(fabrica, sinc_id, situacao=ERRO, concluido_em=agora(), etapa="",
                         mensagem=f"A sincronização parou: {e.mensagem} A listagem continua com os dados da "
                                  "sincronização anterior.")
    except Exception:
        log.exception("sincronização da listagem %s", sinc_id)
        await _atualizar(fabrica, sinc_id, situacao=ERRO, concluido_em=agora(), etapa="",
                         mensagem="A sincronização parou por um erro inesperado do C5Facil. A listagem continua com os "
                                  "dados da sincronização anterior. Tente de novo; se repetir, avise o suporte.")


async def _analisar_depois(fabrica: async_sessionmaker[AsyncSession], usuario: str) -> None:
    """Depois de cada sincronização, a Análise cadastral roda sobre a cópia nova: as críticas corrigidas na tela do
    Consinco fecham sozinhas. Um erro dela não estraga a sincronização, que já terminou."""
    from app.analise import servico as analise

    try:
        await analise.analisar(fabrica, usuario)
    except Exception:
        log.exception("análise cadastral depois da sincronização")


async def em_andamento(s: AsyncSession) -> m.Sincronizacao | None:
    return await s.scalar(select(m.Sincronizacao).where(m.Sincronizacao.situacao == ANDAMENTO)
                          .order_by(m.Sincronizacao.id.desc()).limit(1))


async def ultima(s: AsyncSession) -> m.Sincronizacao | None:
    return await s.scalar(select(m.Sincronizacao).order_by(m.Sincronizacao.id.desc()).limit(1))


async def ultima_concluida(s: AsyncSession) -> m.Sincronizacao | None:
    return await s.scalar(select(m.Sincronizacao).where(m.Sincronizacao.situacao == PRONTO)
                          .order_by(m.Sincronizacao.id.desc()).limit(1))


async def marcar_interrompidas(s: AsyncSession) -> None:
    """Ao subir o C5Facil: a leitura que estava em andamento morreu com o processo."""
    await s.execute(update(m.Sincronizacao).where(m.Sincronizacao.situacao == ANDAMENTO).values(
        situacao=ERRO, concluido_em=agora(), etapa="",
        mensagem="A sincronização foi interrompida porque o C5Facil reiniciou. Clique em Sincronizar de novo."))
    await s.commit()


def _codigos_texto(codigos: list[dict]) -> str:
    partes = []
    for c in codigos or []:
        extra = [c["tipo"]] + ([f"emb. {c['embalagem']}"] if c.get("embalagem") not in ("", "1") else [])
        if c.get("fornecedor"):  # código no fornecedor: a raiz do CNPJ, como o Consinco guarda (sem o zero da frente)
            extra.append(f"forn. {c['fornecedor'].zfill(8)}")
        partes.append(f"{c['codigo']} ({', '.join(e for e in extra if e)})")
    return "\n".join(partes)


def _embalagens_texto(embalagens: list[dict]) -> str:
    return "\n".join(f"{e['embalagem']} {e['qtd']}" + ("" if e.get("ativa", True) else " (inativa)")
                     for e in embalagens or [])


def _fornecedores_texto(fornecedores: list[dict]) -> str:
    return "\n".join(f"{f['id']} {f['nome']}".strip() + (" (principal)" if f.get("principal") else "")
                     for f in fornecedores or [])


def _tributacoes_texto(tributacoes: list[dict] | None) -> str:
    """"999 A DEFINIR". Família em mais de uma divisão mostra uma linha por divisão: "999 A DEFINIR (div. 1)"."""
    varias = len(tributacoes or []) > 1
    return "\n".join(f"{_texto(t['id'])} {t.get('descricao') or ''}".strip()
                     + (f" (div. {t['divisao']})" if varias and t.get("divisao") is not None else "")
                     for t in tributacoes or [])


async def linhas(s: AsyncSession) -> list[dict]:
    """Uma linha por produto, com os dados da família dele. Família sem produto aparece numa linha só dela."""
    from app.analise import servico as analise

    abertas = await analise.abertas_por_alvo(s)
    familias = {f.id_familia: f for f in (await s.scalars(select(m.CatalogoFamilia).order_by(m.CatalogoFamilia.id_familia))).all()}
    produtos = (await s.scalars(select(m.CatalogoProduto).order_by(m.CatalogoProduto.id_familia,
                                                                   m.CatalogoProduto.id_produto))).all()
    vazia = m.CatalogoFamilia(nome="", ncm="", cest="", cst_pis_entrada="", cst_cofins_entrada="", cst_pis_saida="",
                              cst_cofins_saida="", natureza_receita="", tributacoes=[], marca="", embalagens=[], fornecedores=[])

    def linha(familia: m.CatalogoFamilia, id_familia, produto: m.CatalogoProduto | None) -> dict:
        return {
            "familia": id_familia,
            "familia_nome": familia.nome,
            "produto": produto.id_produto if produto else None,
            "descricao_completa": produto.descricao_completa if produto else "",
            "descricao_reduzida": produto.descricao_reduzida if produto else "",
            "preco": produto.preco if produto else None,
            "codigos": _codigos_texto(produto.codigos) if produto else "",
            "embalagens": _embalagens_texto(familia.embalagens),
            "fornecedores": _fornecedores_texto(familia.fornecedores),
            "marca": familia.marca or "", "ncm": familia.ncm, "cest": familia.cest, "tributacao": _tributacoes_texto(familia.tributacoes),
            "cst_pis_entrada": familia.cst_pis_entrada, "cst_cofins_entrada": familia.cst_cofins_entrada,
            "cst_pis_saida": familia.cst_pis_saida, "cst_cofins_saida": familia.cst_cofins_saida,
            "natureza_receita": familia.natureza_receita,
            "criticas": abertas.get(("familia", id_familia), 0)
                        + (abertas.get(("produto", produto.id_produto), 0) if produto else 0),
        }

    resultado, com_produto = [], set()
    for p in produtos:
        resultado.append(linha(familias.get(p.id_familia, vazia), p.id_familia, p))
        com_produto.add(p.id_familia)
    resultado += [linha(f, f.id_familia, None) for f in familias.values() if f.id_familia not in com_produto]
    return resultado
