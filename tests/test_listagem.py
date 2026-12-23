"""Listagem de produtos e famílias: só lê do Consinco e troca a cópia local quando a leitura inteira deu certo."""

import sqlite3
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import models as m
from app.conectores import consinco as modulo_consinco
from app.listagem import servico
from app.main import criar_app
from app.web.campos_api import CAMPOS


def preencher(fake):
    """Família 46 com um produto (como no Postman) e a família 55 sem produto."""
    id_camil = fake.fornecedores[0]["idFornecedor"]
    fake.familias[46] = {
        "idFamilia": 46, "nomeFamilia": "CHOCOLATE NESTLE PRESTIGIO 33 G", "idMarca": 2, "codNbmsh": "18063110", "codCest": 1700200,
        "situacaoNfPis": "50", "situacaoNfCofins": "50", "situacaoNfPisSai": "01", "situacaoNfCofinsSai": "01",
        "codNatRec": 101,
        "familiaDivisao": [{"idFamilia": 46, "idDivisao": 1, "idTributacao": 999}],
        "familiaEmbalagem": [{"embalagem": "UN", "qtdPorEmbalagem": 1.0, "status": "A"},
                             {"embalagem": "CX", "qtdPorEmbalagem": 30.0, "status": "I"}],
        "familiaFornecedor": [{"idFornecedor": id_camil, "principal": "S"}],
    }
    fake.produtos.append({"idProduto": 6, "idFamilia": 46, "descricaoCompleta": "CHOCOLATE NESTLE PRESTIGIO 33 G",
                          "descricaoReduzida": "CHOC PRESTIGIO 33G"})
    fake.codigos += [
        {"idProduto": 6, "idFamilia": 46, "codigoAcesso": "89838", "tipoCodigo": "I", "qtdPorEmbalagem": 1.0,
         "indUtilVenda": "N"},
        {"idProduto": 6, "idFamilia": 46, "codigoAcesso": "7891000460207", "tipoCodigo": "E", "qtdPorEmbalagem": 1.0,
         "indUtilVenda": "S"},
        {"idProduto": 6, "idFamilia": 46, "codigoAcesso": "17891000460204", "tipoCodigo": "D", "qtdPorEmbalagem": 30.0,
         "indUtilVenda": "N"},
    ]
    fake.precos[6] = [
        {"IdProduto": 6, "Embalagem": 1, "PrecoVenda": 4.99, "NumeroEmpresa": 1, "NumeroSegmento": 1},
        {"IdProduto": 6, "Embalagem": 30, "PrecoVenda": 140.0, "NumeroEmpresa": 1, "NumeroSegmento": 1},
    ]
    return id_camil


async def nova_sincronizacao(fabrica) -> int:
    async with fabrica() as s:
        sinc = m.Sincronizacao(iniciado_por="fulano")
        s.add(sinc)
        await s.commit()
        return sinc.id


async def test_sincroniza_tudo_do_consinco_sem_gravar_nada(fake_consinco, sessao_consinco, fabrica, s):
    id_camil = preencher(fake_consinco)
    sinc_id = await nova_sincronizacao(fabrica)

    await servico.sincronizar(sinc_id, sessao_consinco, fabrica)

    sinc = await s.get(m.Sincronizacao, sinc_id)
    assert sinc.situacao == "pronto" and (sinc.familias, sinc.produtos) == (2, 1)
    assert fake_consinco.escritas == []
    familias = [r for r in fake_consinco.requisicoes if r.url.path.endswith("/api/v1/Familia")]
    assert familias[0].url.params["Expand"] == "familiaEmbalagem,familiaFornecedor,familiaDivisao"

    linhas = await servico.linhas(s)
    assert len(linhas) == 2
    produto, so_familia = linhas
    assert produto == {
        "familia": 46, "familia_nome": "CHOCOLATE NESTLE PRESTIGIO 33 G", "produto": 6,
        "descricao_completa": "CHOCOLATE NESTLE PRESTIGIO 33 G", "descricao_reduzida": "CHOC PRESTIGIO 33G",
        "preco": 4.99,
        "codigos": "7891000460207 (E)\n17891000460204 (D, emb. 30)\n89838 (I)",
        "embalagens": "UN 1\nCX 30 (inativa)",
        "fornecedores": f"{id_camil} CAMIL ALIMENTOS (principal)",
        "marca": "2 NESTLE", "ncm": "18063110", "cest": "1700200", "tributacao": "999 A DEFINIR", "cst_pis_entrada": "50", "cst_cofins_entrada": "50",
        "cst_pis_saida": "01", "cst_cofins_saida": "01", "natureza_receita": "101", "criticas": 1,
    }
    rodada = await s.scalar(select(m.AnaliseRodada))  # a Análise cadastral roda depois de cada sincronização
    assert rodada is not None and rodada.situacao == "pronto" and rodada.iniciado_por == "fulano"
    # A crítica do produto 6: não tem código no fornecedor, nem do principal da família (CAMIL).
    assert [a.regra for a in (await s.scalars(select(m.AnaliseAchado).where(m.AnaliseAchado.alvo_id == 6))).all()] \
        == ["codigo_fornecedor_ausente"]
    assert so_familia["familia"] == 55 and so_familia["familia_nome"] == "OLEO DE SOJA"
    assert so_familia["produto"] is None and so_familia["codigos"] == "" and so_familia["tributacao"] == ""
    assert so_familia["marca"] == ""


def test_marca_sem_nome_na_lista_de_marcas():
    assert servico._marca({"idMarca": 9}, {}) == "9"
    assert servico._marca({"idMarca": 9, "marca": {"nomeMarca": "OUTRA"}}, {}) == "9 OUTRA"


def test_tributacao_por_divisao():
    familia = {"idFamilia": 7, "familiaDivisao": [
        {"idDivisao": 2, "idTributacao": 1}, {"idDivisao": 1, "idTributacao": 999}, {"idDivisao": 3, "idTributacao": 5}]}
    tributacoes = {999: {"descricao": "A DEFINIR"}, 1: {"descricao": "TRIBUTADO 18%"}}
    dados = servico.dados_da_familia(familia, {}, tributacoes)
    assert servico._tributacoes_texto(dados["tributacoes"]) == "999 A DEFINIR (div. 1)\n1 TRIBUTADO 18% (div. 2)\n5 (div. 3)"
    assert servico._tributacoes_texto(None) == ""  # família gravada antes da coluna existir


async def test_le_todas_as_paginas(fake_consinco, sessao_consinco, fabrica, s, monkeypatch):
    monkeypatch.setattr(modulo_consinco, "TAMANHO_PAGINA", 2)
    for i in range(1, 6):
        fake_consinco.familias[100 + i] = {"idFamilia": 100 + i, "nomeFamilia": f"FAMILIA {i}"}
        fake_consinco.produtos.append({"idProduto": i, "idFamilia": 100 + i, "descricaoCompleta": f"PRODUTO {i}"})
        fake_consinco.precos[i] = [{"IdProduto": i, "Embalagem": 1, "PrecoVenda": float(i)}]

    await servico.sincronizar(await nova_sincronizacao(fabrica), sessao_consinco, fabrica)

    linhas = await servico.linhas(s)
    assert sorted(l["produto"] for l in linhas if l["produto"]) == [1, 2, 3, 4, 5]
    assert {l["produto"]: l["preco"] for l in linhas if l["produto"]} == {1: 1.0, 2: 2.0, 3: 3.0, 4: 4.0, 5: 5.0}
    # Preços vêm em lista pura (sem hasNext): lê até a página vazia.
    paginas = [r.url.params["modelo._pageNo"] for r in fake_consinco.requisicoes if r.url.path.endswith("precos-produtos")]
    assert paginas == ["1", "2", "3", "4"]


async def test_para_quando_a_api_ignora_a_pagina(fake_consinco, sessao_consinco, fabrica, s):
    fake_consinco.resposta_ler_preco = httpx.Response(200, json=[{"IdProduto": 1, "Embalagem": 1, "PrecoVenda": 2.0}])

    await servico.sincronizar(await nova_sincronizacao(fabrica), sessao_consinco, fabrica)

    paginas = [r for r in fake_consinco.requisicoes if r.url.path.endswith("precos-produtos")]
    assert len(paginas) == 2  # a 2ª página não trouxe nada novo


async def test_rele_quando_a_pagina_repete_itens(sessao_consinco, monkeypatch):
    """O Consinco não garante a ordem entre as páginas: a família 940 não veio em nenhuma (23/12/2026)."""
    monkeypatch.setattr(modulo_consinco, "TAMANHO_PAGINA", 4)
    monkeypatch.setattr(modulo_consinco, "OUTROS_TAMANHOS_PAGINA", (3, 5, 2))
    pedidas = []

    async def get(url, params=None):
        numero, tamanho = params["Page"], params["PageSize"]
        pedidas.append((tamanho, numero))
        ordem = [1, 2, 3, 4, 5, 6, 7, 940, 9]
        if tamanho == 4 and numero == 3:  # nesta página a ordem mudou: a 2 vem de novo e a 9 fica de fora
            ordem[8] = 2
        lote = [{"idFamilia": i} for i in ordem[(numero - 1) * tamanho: numero * tamanho]]
        return {"hasNext": numero * tamanho < len(ordem), "items": lote}

    monkeypatch.setattr(sessao_consinco, "_get", get)
    familias = await sessao_consinco.todas_familias()

    assert sorted(f["idFamilia"] for f in familias) == [1, 2, 3, 4, 5, 6, 7, 9, 940]
    assert {t for t, _ in pedidas} == {4, 3}  # achou na primeira releitura: não precisou das outras


async def test_familia_que_nao_veio_na_lista_e_lida_pelo_produto(fake_consinco, sessao_consinco, fabrica, s, monkeypatch):
    preencher(fake_consinco)
    todas = sessao_consinco.todas_familias

    async def sem_a_46(ao_ler=None):
        return [f for f in await todas(ao_ler) if f["idFamilia"] != 46]

    monkeypatch.setattr(sessao_consinco, "todas_familias", sem_a_46)
    await servico.sincronizar(await nova_sincronizacao(fabrica), sessao_consinco, fabrica)

    produto = (await servico.linhas(s))[0]
    assert (produto["familia"], produto["familia_nome"]) == (46, "CHOCOLATE NESTLE PRESTIGIO 33 G")
    assert produto["embalagens"] and produto["fornecedores"] and produto["tributacao"]


async def test_falha_mantem_a_listagem_anterior(fake_consinco, sessao_consinco, fabrica, s):
    preencher(fake_consinco)
    await servico.sincronizar(await nova_sincronizacao(fabrica), sessao_consinco, fabrica)
    fake_consinco.produtos.clear()
    fake_consinco.resposta_ler_preco = httpx.Response(400, json={"message": "Parâmetro inválido"})

    sinc_id = await nova_sincronizacao(fabrica)
    await servico.sincronizar(sinc_id, sessao_consinco, fabrica)

    sinc = await s.get(m.Sincronizacao, sinc_id)
    assert sinc.situacao == "erro"
    assert "Parâmetro inválido" in sinc.mensagem and "continua com os dados da sincronização anterior" in sinc.mensagem
    assert [l["produto"] for l in await servico.linhas(s)] == [6, None]


async def test_sincronizacao_interrompida_ao_reiniciar(fabrica, s):
    sinc_id = await nova_sincronizacao(fabrica)
    await servico.marcar_interrompidas(s)
    sinc = await s.get(m.Sincronizacao, sinc_id)
    await s.refresh(sinc)
    assert sinc.situacao == "erro" and "reiniciou" in sinc.mensagem


def test_toda_coluna_tem_o_icone_i():
    assert {f"lista:{chave}" for chave, _, _ in servico.COLUNAS} <= set(CAMPOS)


@pytest.fixture
def cliente(vf, consinco, database_url):
    app = criar_app(vf=vf, consinco=consinco, database_url=database_url)
    with TestClient(app) as c:
        yield c


def test_tela_e_botao_de_sincronizar(cliente, fake_consinco):
    preencher(fake_consinco)
    cliente.post("/entrar", data={"usuario": "fulano", "senha": "certa", "volta": "/"})

    r = cliente.get("/listagem")
    assert "Listagem de produtos e famílias" in r.text and "ainda está vazia" in r.text
    assert 'id="busca-rapida"' in r.text and 'data-filtro="natureza_receita"' in r.text
    assert cliente.get("/listagem/dados").json() == {"linhas": []}

    r = cliente.post("/listagem/sincronizar", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/listagem"
    for _ in range(100):
        if cliente.get("/listagem/situacao").json()["situacao"] != "andamento":
            break
        time.sleep(0.05)
    assert cliente.get("/listagem/situacao").json()["situacao"] == "pronto"
    linhas = cliente.get("/listagem/dados").json()["linhas"]
    assert [l["produto"] for l in linhas] == [6, None]
    assert "2 família(s) e 1 produto(s)" in cliente.get("/listagem").text
    assert fake_consinco.escritas == []


def test_nao_comeca_outra_sincronizacao_com_uma_em_andamento(cliente, database_url):
    cliente.post("/entrar", data={"usuario": "fulano", "senha": "certa", "volta": "/"})
    with sqlite3.connect(database_url.removeprefix("sqlite+aiosqlite:///")) as banco:
        banco.execute("INSERT INTO sincronizacao (iniciado_por, iniciado_em, situacao, etapa, mensagem, familias, produtos)"
                      " VALUES ('outro', '2026-11-28 10:00:00', 'andamento', 'Produtos: 500 lido(s)', '', 0, 0)")
    r = cliente.post("/listagem/sincronizar")
    assert "Já há uma sincronização em andamento" in r.text and "Produtos: 500 lido(s)" in r.text
    assert "disabled" in r.text


def test_sem_login_nao_ve_os_dados(cliente):
    r = cliente.get("/listagem/dados", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/entrar")


def test_codigo_no_fornecedor_guarda_o_cnpj_raiz():
    """O código F leva a raiz do CNPJ do fornecedor (o Consinco devolve sem o zero da frente), para a Análise cadastral
    conferir se o fornecedor é da família."""
    linha = servico.dados_do_produto(
        {"idProduto": 282, "idFamilia": 544},
        [{"codigoAcesso": "15895", "tipoCodigo": "F", "qtdPorEmbalagem": 20.0, "indUtilVenda": "N",
          "cgcFornecedor": "9738472"},
         {"codigoAcesso": "7896798603560", "tipoCodigo": "E", "qtdPorEmbalagem": 1.0, "indUtilVenda": "S",
          "cgcFornecedor": "0"}], [], 1)
    assert linha["codigos"] == [
        {"codigo": "7896798603560", "tipo": "E", "embalagem": "1", "venda": True},
        {"codigo": "15895", "tipo": "F", "embalagem": "20", "venda": False, "fornecedor": "9738472"},
    ]
    assert servico._codigos_texto(linha["codigos"]) == "7896798603560 (E)\n15895 (F, emb. 20, forn. 09738472)"
