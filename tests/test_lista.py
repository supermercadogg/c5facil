"""Lista de importação (docs/lista-importacao.md): adicionar, conferir, deletar, grupo de família e aprovação por linha."""

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import models as m
from app.fontes.varejofacil import FonteVarejoFacil
from app.importacao import servico as importacao
from app.lista import servico as lista
from app.main import criar_app
from tests.conftest import CNPJ_CAMIL, PARAMS_FAMILIA, configurar
from tests.test_importacao import campos_basicos, produto_vf


async def montar_lista(s, fabrica, vf, sessao_consinco, chaves) -> dict[str, m.Proposta]:
    lote = await lista.lote_da_lista(s, "varejofacil", "fulano")
    lote_id = lote.id
    await lista.adicionar(s, lote, chaves, "fulano")
    await lista.preparar(lote_id, FonteVarejoFacil(vf), sessao_consinco, fabrica, asyncio.Lock())
    s.expire_all()
    return {p.chave_fonte: p for p in await lista.propostas(s, await s.get(m.Lote, lote_id))}


def chinelos(fake_vf):
    produto_vf(fake_vf, 1, "CHINELO HAVAIANAS TOP PRETO 35/36")
    produto_vf(fake_vf, 2, "CHINELO HAVAIANAS TOP PRETO 37/38")
    produto_vf(fake_vf, 3, "CHINELO HAVAIANAS TOP PRETO 39/40")
    for id_ in ("1", "2", "3"):
        fake_vf.vinculos[id_][0]["referencia"] = f"REF{id_}"
        fake_vf.precos.append({"produtoId": int(id_), "lojaId": 1, "precoVenda1": 39.9})


def test_sugestao_do_grupo_separa_familia_e_complemento():
    nome, complementos = lista.sugestao_do_grupo({"1": "CHINELO HAVAIANAS TOP PRETO 35/36",
                                                  "2": "CHINELO HAVAIANAS TOP PRETO 37/38"})
    assert nome == "CHINELO HAVAIANAS TOP PRETO" and complementos == {"1": "35/36", "2": "37/38"}
    assert lista.sugestao_do_grupo({"1": "ARROZ", "2": "FEIJAO"}) == ("", {})


async def test_adicionar_nao_repete_e_confere_no_consinco(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    produto_vf(fake_vf, 2, "FEIJAO")
    fake_consinco.codigos.append({"idProduto": 77, "idFamilia": 8, "codigoAcesso": "2", "tipoCodigo": "I"})
    itens = await montar_lista(s, fabrica, vf, sessao_consinco, ["1", "2"])
    lote = await lista.lote_da_lista(s, "varejofacil", "fulano")
    assert await lista.adicionar(s, lote, ["1", "3"], "fulano") == (1, 1)  # o 1 já estava

    assert lista.situacao(itens["1"]) == "a_migrar" and itens["1"].lido_em is not None
    assert lista.situacao(itens["2"]) == "migrado" and itens["2"].id_familia == 8
    linhas = {l["chave"]: l for l in lista.linhas(await lista.propostas(s, lote), False)}
    assert linhas["2"]["situacao"] == "Migrado" and linhas["2"]["familia_consinco"] == 8
    assert linhas["2"]["familia"] == "" and linhas["1"]["familia"] == "nova"  # migrado: só em "Família no Consinco"
    assert linhas["1"]["descricao"] == "ARROZ" and linhas["3"]["situacao"] == "Não lido"
    assert linhas["2"]["descricao"] == "FEIJAO"  # o que já está no Consinco também mostra os dados do VF
    assert fake_consinco.escritas == []


async def test_ean_de_produto_que_ja_esta_na_lista_e_ignorado(s, fabrica, vf, fake_vf, sessao_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    fake_vf.codigos["1"] = [{"id": "07896006716112", "tipo": "EAN", "fator": 1.0, "produtoId": 1}]
    await montar_lista(s, fabrica, vf, sessao_consinco, ["1"])
    lote = await lista.lote_da_lista(s, "varejofacil", "fulano")
    assert await lista.adicionar(s, lote, ["7896006716112"], "fulano") == (1, 0)  # pelo código colado, é novo

    itens = await montar_lista(s, fabrica, vf, sessao_consinco, [])
    assert set(itens) == {"1"}  # o EAN é do 1, que já estava: saiu da lista, sem "Repetido na lista"
    lote = await lista.lote_da_lista(s, "varejofacil", "fulano")
    assert lote.total == 1 and lote.situacao == "pronto"


async def test_conferir_marca_o_que_foi_cadastrado_por_fora(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    itens = await montar_lista(s, fabrica, vf, sessao_consinco, ["1"])
    fake_consinco.codigos.append({"idProduto": 90, "idFamilia": 9, "codigoAcesso": "1", "tipoCodigo": "I"})
    tarefa = lista.Tarefa(tipo="conferir", total=1)
    await lista.atualizar([itens["1"].id], False, tarefa, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    await s.refresh(itens["1"])
    assert tarefa.situacao == "pronto" and tarefa.feitos == 1
    assert itens["1"].situacao == m.JA_CADASTRADO and itens["1"].id_consinco == 90 and itens["1"].id_familia == 9
    assert fake_consinco.escritas == []


async def test_conferir_migrado_cujo_codigo_saiu_do_consinco(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    """Caso do produto 287 (14/12/2026): o código de transição foi tirado na tela do Consinco. O item deixa de ser
    migrado; com o EAN ainda no produto de lá, fica Inconsistente (não cria o produto em dobro)."""
    produto_vf(fake_vf, 1, "BARRA BANANA")
    produto_vf(fake_vf, 2, "BARRA BANANA ZERO")
    produto_vf(fake_vf, 3, "BARRA BANANA CHOC")
    fake_vf.codigos["1"] = [{"id": "7896798603560", "tipo": "EAN", "fator": 1.0, "produtoId": 1}]
    fake_vf.codigos["2"] = [{"id": "7896798603584", "tipo": "EAN", "fator": 1.0, "produtoId": 2}]
    fake_vf.codigos["3"] = [{"id": "7896798603591", "tipo": "EAN", "fator": 1.0, "produtoId": 3}]
    for chave in ("1", "2", "3"):
        fake_consinco.codigos.append({"idProduto": 287, "idFamilia": 270, "codigoAcesso": chave, "tipoCodigo": "I"})
    fake_consinco.codigos.append({"idProduto": 287, "idFamilia": 270, "codigoAcesso": "7896798603584", "tipoCodigo": "E"})
    itens = await montar_lista(s, fabrica, vf, sessao_consinco, ["1", "2", "3"])
    assert all(p.situacao == m.JA_CADASTRADO and p.id_consinco == 287 for p in itens.values())

    # Na tela do Consinco: o 1 sai do 287, o 2 também (mas o EAN dele fica lá) e o 3 vai para o produto 300.
    fake_consinco.codigos[:] = [c for c in fake_consinco.codigos if c["codigoAcesso"] not in ("1", "2", "3")]
    fake_consinco.codigos.append({"idProduto": 300, "idFamilia": 280, "codigoAcesso": "3", "tipoCodigo": "I"})
    tarefa = lista.Tarefa(tipo="conferir", total=3)
    await lista.atualizar([p.id for p in itens.values()], False, tarefa, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    for p in itens.values():
        await s.refresh(p)
    assert tarefa.situacao == "pronto" and tarefa.feitos == 3
    assert itens["1"].situacao == m.PENDENTE and itens["1"].id_consinco is None
    assert "não está mais no Consinco (estava no produto 287, família 270)" in itens["1"].mensagem
    assert itens["2"].situacao == m.INCONSISTENTE and "7896798603584" in itens["2"].mensagem
    assert itens["3"].situacao == m.JA_CADASTRADO and (itens["3"].id_consinco, itens["3"].id_familia) == (300, 280)
    assert "agora está no Consinco no produto 300" in itens["3"].mensagem
    assert fake_consinco.escritas == []


def test_conferir_migrado_no_mesmo_produto_nao_muda_nada():
    p = m.Proposta(chave_fonte="1", situacao=m.GRAVADO, id_consinco=287, id_familia=None, mensagem="Gravado.")
    assert importacao.aplicar_conferencia_migrado(p, {"idProduto": 287, "idFamilia": 270}, "fulano")
    assert (p.situacao, p.id_familia, p.mensagem) == (m.GRAVADO, 270, "Gravado.")  # só completou a família
    assert not importacao.aplicar_conferencia_migrado(p, {"idProduto": 287, "idFamilia": 270}, "fulano")
    pendente = m.Proposta(chave_fonte="2", situacao=m.PENDENTE)
    assert not importacao.aplicar_conferencia_migrado(pendente, None, "fulano")  # só item migrado


async def test_linha_migrada_mostra_o_nome_da_familia(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    for id_, nome in ((1, "ARROZ"), (2, "FEIJAO"), (3, "MILHO")):
        produto_vf(fake_vf, id_, nome)
        fake_consinco.codigos.append({"idProduto": 70 + id_, "idFamilia": 7 + id_, "codigoAcesso": str(id_),
                                      "tipoCodigo": "I"})
    itens = await montar_lista(s, fabrica, vf, sessao_consinco, ["1", "2", "3", "4"])
    s.add(m.CatalogoFamilia(id_familia=8, nome="ARROZ TIPO 1"))  # da sincronização da Listagem
    itens["2"].situacao = m.GRAVADO  # família 9 criada depois da sincronização: o nome que o C5Facil mandou
    itens["2"].aprovada = {"campos": {"familia_modo": "nova", "familia_nome": "FEIJAO CARIOCA"}}
    await s.commit()

    todas = await lista.propostas(s, await lista.lote_da_lista(s, "varejofacil", "fulano"))
    linhas = {l["chave"]: l for l in lista.linhas(todas, False, await lista.nomes_das_familias(s, todas))}
    assert (linhas["1"]["familia_consinco"], linhas["1"]["familia_consinco_nome"]) == (8, "ARROZ TIPO 1")
    assert linhas["2"]["familia_consinco_nome"] == "FEIJAO CARIOCA"
    assert linhas["3"]["familia_consinco_nome"] == ""  # família 10: nem na cópia nem criada pelo C5Facil
    assert linhas["4"]["familia_consinco_nome"] == ""  # não migrado


async def test_reler_atualiza_os_dados_do_vf(s, fabrica, vf, fake_vf, sessao_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    itens = await montar_lista(s, fabrica, vf, sessao_consinco, ["1"])
    fake_vf.produtos["1"]["descricao"] = "ARROZ AGULHINHA"
    await lista.atualizar([itens["1"].id], True, lista.Tarefa(tipo="reler", total=1), FonteVarejoFacil(vf),
                          sessao_consinco, fabrica)
    await s.refresh(itens["1"])
    assert itens["1"].dados_fonte["descricao"] == "ARROZ AGULHINHA" and itens["1"].situacao == m.PENDENTE


async def test_importacao_manual_marca_o_item_da_lista(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "ARROZ")
    da_lista = (await montar_lista(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    lote = await importacao.criar_lote(s, fonte="varejofacil", chaves=["1"], usuario="fulano")
    await importacao.preparar_lote(lote.id, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    manual = await s.scalar(select(m.Proposta).where(m.Proposta.lote_id == lote.id))
    await importacao.aprovar_e_gravar(s, manual, campos_basicos(), sessao_consinco, "varejofacil")
    await s.refresh(da_lista)
    assert manual.situacao == m.GRAVADO
    assert da_lista.situacao == m.JA_CADASTRADO and da_lista.id_consinco == manual.id_consinco
    assert "pela Importação manual" in da_lista.mensagem


async def test_deletar_nao_tira_migrado_nem_lider_com_membros(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    chinelos(fake_vf)
    produto_vf(fake_vf, 4, "ARROZ")
    produto_vf(fake_vf, 5, "FEIJAO")
    fake_consinco.codigos.append({"idProduto": 77, "idFamilia": 8, "codigoAcesso": "5", "tipoCodigo": "I"})
    itens = await montar_lista(s, fabrica, vf, sessao_consinco, ["1", "2", "3", "4", "5"])
    lote = await lista.lote_da_lista(s, "varejofacil", "fulano")
    await lista.juntar(s, lote, [itens["1"].id, itens["2"].id], FonteVarejoFacil(vf), sessao_consinco)

    removidos, bloqueados = await lista.deletar(s, lote, [itens[c].id for c in ("1", "4", "5")])
    assert removidos == 1 and len(bloqueados) == 2
    assert any(b.startswith("5 (Migrado") for b in bloqueados) and any("escolha outro líder" in b for b in bloqueados)
    assert {p.chave_fonte for p in await lista.propostas(s, lote)} == {"1", "2", "3", "5"}
    assert lote.total == 4


async def test_juntar_sugere_familia_e_complementos(s, fabrica, vf, fake_vf, sessao_consinco):
    chinelos(fake_vf)
    itens = await montar_lista(s, fabrica, vf, sessao_consinco, ["1", "2", "3"])
    lote = await lista.lote_da_lista(s, "varejofacil", "fulano")
    texto = await lista.juntar(s, lote, [itens[c].id for c in ("1", "2", "3")], FonteVarejoFacil(vf), sessao_consinco)
    assert "O 1 cria a família" in texto
    lider, membro = itens["1"].rascunho, itens["2"].rascunho
    assert lider["familia_modo"] == "nova" and lider["familia_nome"] == "CHINELO HAVAIANAS TOP PRETO"
    assert lider["complemento"] == "35/36" and "familia_de" not in lider
    assert membro["familia_modo"] == "grupo" and membro["familia_de"] == "1" and membro["complemento"] == "37/38"
    assert lista.expandir_grupos(await lista.propostas(s, lote), [itens["3"].id]) == [itens[c].id for c in ("1", "2", "3")]

    await lista.tornar_lider(s, lote, itens["2"].id, FonteVarejoFacil(vf), sessao_consinco)
    assert itens["2"].rascunho["familia_modo"] == "nova" and itens["2"].rascunho["familia_nome"] == "CHINELO HAVAIANAS TOP PRETO"
    assert itens["1"].rascunho["familia_de"] == "2" and itens["3"].rascunho["familia_de"] == "2"

    # A planilha não manda os campos da família do membro: os dele continuam no rascunho.
    await lista.salvar_rascunho(s, itens["3"], {"descricao_reduzida": "CHINELO 39/40", "complemento": "39/40"})
    assert itens["3"].rascunho["familia_de"] == "2" and itens["3"].rascunho["ncm"] == "10063021"

    await lista.separar(s, lote, [itens["2"].id], FonteVarejoFacil(vf), sessao_consinco)  # o líder: desfaz o grupo
    assert all(not lista.lider_de(itens[c]) for c in ("1", "2", "3"))
    assert itens["3"].rascunho["familia_modo"] == "nova" and itens["3"].rascunho["ncm"] == "10063021"


async def test_grupo_grava_o_lider_e_depois_os_membros_na_familia_dele(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    chinelos(fake_vf)
    itens = await montar_lista(s, fabrica, vf, sessao_consinco, ["1", "2", "3"])
    lote = await lista.lote_da_lista(s, "varejofacil", "fulano")
    await lista.juntar(s, lote, [itens[c].id for c in ("1", "2", "3")], FonteVarejoFacil(vf), sessao_consinco)
    campos = {c: itens[c].rascunho for c in ("1", "2", "3")}

    # O membro espera o líder criar a família.
    with pytest.raises(importacao.ErroValidacao) as e:
        await lista.aprovar(s, itens["2"], campos["2"], sessao_consinco, "varejofacil")
    assert "O produto 1, que cria a família do grupo, ainda não está no Consinco" in e.value.erros["familia_modo"]
    # No grupo, o complemento é obrigatório e não se repete.
    with pytest.raises(importacao.ErroValidacao) as e:
        await lista.aprovar(s, itens["1"], {**campos["1"], "complemento": ""}, sessao_consinco, "varejofacil")
    assert "obrigatório" in e.value.erros["complemento"]
    with pytest.raises(importacao.ErroValidacao) as e:
        await lista.aprovar(s, itens["1"], {**campos["1"], "complemento": "37/38"}, sessao_consinco, "varejofacil")
    assert "O 2, do mesmo grupo, já usa o complemento" in e.value.erros["complemento"]
    assert fake_consinco.escritas == []

    await lista.aprovar(s, itens["1"], {**campos["1"], "complemento": "35/36"}, sessao_consinco, "varejofacil")
    assert itens["1"].situacao == m.GRAVADO and itens["1"].rascunho is None
    familia = itens["1"].id_familia
    assert fake_consinco.familias[familia]["nomeFamilia"] == "CHINELO HAVAIANAS TOP PRETO"

    antes = len(fake_consinco.escritas)
    await lista.aprovar(s, itens["2"], {**campos["2"], "codigo_fornecedor": "REF2"}, sessao_consinco, "varejofacil")
    produto = json.loads(fake_consinco.escritas[antes].content)
    assert produto["seqFamilia"] == familia and "dadosFamilia" not in produto
    assert produto["descricaoCompleta"] == "CHINELO HAVAIANAS TOP PRETO 37/38" and produto["complemento"] == "37/38"
    # O código no fornecedor do membro vai na família existente, porque o fornecedor é o da família.
    assert [json.loads(r.content) for r in fake_consinco.escritas[antes:] if r.url.path.endswith("produto-codigo")] == [{
        "idProduto": itens["2"].id_consinco, "idFamilia": familia, "codigoAcesso": "REF2", "tipoCodigo": "F",
        "qtdPorEmbalagem": 1, "indUtilVenda": "N", "cgcFornecedor": CNPJ_CAMIL[:8]}]
    assert itens["2"].situacao == m.GRAVADO and itens["2"].id_familia == familia
    assert itens["2"].aprovada["campos"]["familia_de"] == "1"
    assert [r.url.path.rsplit("/", 1)[-1] for r in fake_consinco.escritas[antes:]] == [
        "produto", "produto-codigo", "inclusao-preco-simples"]  # sem os ajustes da família: ela já existe


async def test_membro_com_descricao_que_ja_existe_no_consinco(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    chinelos(fake_vf)
    itens = await montar_lista(s, fabrica, vf, sessao_consinco, ["1", "2"])
    lote = await lista.lote_da_lista(s, "varejofacil", "fulano")
    await lista.juntar(s, lote, [itens["1"].id, itens["2"].id], FonteVarejoFacil(vf), sessao_consinco)
    await lista.aprovar(s, itens["1"], itens["1"].rascunho, sessao_consinco, "varejofacil")
    # Um produto de fora da lista já tem a descrição que o membro teria.
    fake_consinco.produtos.append({"idProduto": 5, "descricaoCompleta": "CHINELO HAVAIANAS TOP PRETO 37/38"})
    antes = len(fake_consinco.escritas)
    with pytest.raises(importacao.ErroValidacao) as e:
        await lista.aprovar(s, itens["2"], itens["2"].rascunho, sessao_consinco, "varejofacil")
    assert "O produto 5 do Consinco já tem a descrição" in e.value.erros["complemento"]
    assert len(fake_consinco.escritas) == antes and itens["2"].rascunho["familia_de"] == "1"


async def test_codigo_f_na_familia_existente_so_com_fornecedor_da_familia(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "OLEO")
    proposta = (await montar_lista(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    with pytest.raises(importacao.ErroValidacao) as e:  # a família 55 não tem fornecedor
        await lista.aprovar(s, proposta, campos_basicos(familia_modo="existente", seq_familia="55",
                                                        codigo_fornecedor="X1"), sessao_consinco, "varejofacil")
    assert "não é fornecedor da família 55" in e.value.erros["codigo_fornecedor"]
    assert fake_consinco.escritas == []


# --- telas ---

@pytest.fixture
def cliente(vf, consinco, database_url):
    app = criar_app(vf=vf, consinco=consinco, database_url=database_url)
    with TestClient(app) as c:
        c.post("/entrar", data={"usuario": "fulano", "senha": "certa", "volta": "/"})
        yield c


def esperar_lista(cliente):
    for _ in range(100):
        if not cliente.get("/importacao/varejo-facil/lista/situacao").json()["preparando"]:
            return
        time.sleep(0.05)


def test_menu_e_enderecos(cliente):
    tela = cliente.get("/").text
    assert "/importacao/varejo-facil/lista" in tela and "/importacao/varejo-facil/manual" in tela
    r = cliente.get("/importacao/varejo-facil", follow_redirects=False)
    assert r.headers["location"] == "/importacao/varejo-facil/manual"
    assert "Importação manual" in cliente.get("/importacao/varejo-facil/manual").text
    assert "Lista de importação" in cliente.get("/importacao/varejo-facil/lista").text


def test_tela_da_lista_e_planilha(cliente, fake_vf, fake_consinco):
    chinelos(fake_vf)
    cliente.post("/configuracoes", data=PARAMS_FAMILIA)
    r = cliente.post("/importacao/varejo-facil/lista/adicionar", data={"codigos": "1\n2\n1"})
    assert "2 código(s) adicionado(s)" in r.text
    esperar_lista(cliente)
    linhas = cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"]
    assert [(l["chave"], l["situacao"]) for l in linhas] == [("1", "A migrar"), ("2", "A migrar")]
    ids = ",".join(str(l["id"]) for l in linhas)

    r = cliente.post("/importacao/varejo-facil/lista/migrar", data={"ids": ids}, follow_redirects=False)
    planilha = r.headers["location"]
    for _ in range(100):
        tela = cliente.get(planilha).text
        if 'id="aguardando"' not in tela:
            break
        time.sleep(0.05)
    assert "Planilha de revisão" in tela and "CHINELO HAVAIANAS TOP PRETO 35/36" in tela

    r = cliente.post("/importacao/varejo-facil/lista/grupo", data={"acao": "juntar", "ids": ids})
    assert r.json()["ok"]
    tela = cliente.get(planilha).text
    assert "Cria a família de 2 produtos." in tela and "Entra na família do 1." in tela

    um, dois = (l["id"] for l in linhas)
    # A tela de um item manda o membro para a planilha.
    assert "Este produto está num grupo de família" in cliente.get(f"/importacao/propostas/{dois}").text

    lider = cliente.post(f"/importacao/varejo-facil/lista/propostas/{um}/aprovar", data={
        "descricao_reduzida": "CHINELO TOP 35/36", "complemento": "35/36", "familia_modo": "nova",
        "familia_nome": "CHINELO HAVAIANAS TOP PRETO", "pesavel": "N", "permite_decimal": "N", "embalagem_sigla": "UN",
        "fornecedor_cnpj": CNPJ_CAMIL, "ncm": "64022000", "preco": "39,90"}).json()
    assert lider["migrado"] and lider["rotulo"] in ("Migrado", "Migrado, falta completar") and lider["id_familia"]
    membro = cliente.post(f"/importacao/varejo-facil/lista/propostas/{dois}/aprovar", data={
        "descricao_reduzida": "CHINELO TOP 37/38", "complemento": "37/38", "preco": "39,90",
        "fornecedor_cnpj": CNPJ_CAMIL}).json()
    assert membro["migrado"] and membro["id_familia"] == lider["id_familia"]
    linhas = cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"]
    assert {l["familia_consinco"] for l in linhas} == {lider["id_familia"]}


def test_aprovar_linha_com_erro_guarda_o_rascunho(cliente, fake_vf, fake_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    cliente.post("/importacao/varejo-facil/lista/adicionar", data={"codigos": "1"})
    esperar_lista(cliente)
    id_ = cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"][0]["id"]
    r = cliente.post(f"/importacao/varejo-facil/lista/propostas/{id_}/aprovar",
                     data={"descricao_reduzida": "", "familia_modo": "nova", "complemento": "PCT"})
    assert r.status_code == 422 and "Informe a descrição reduzida" in r.json()["erros"]["descricao_reduzida"]
    assert fake_consinco.escritas == []
    assert 'value="PCT"' in cliente.get(f"/importacao/propostas/{id_}").text  # a tela de um item mostra o rascunho


def test_deletar_pela_tela(cliente, fake_vf):
    produto_vf(fake_vf, 1, "ARROZ")
    cliente.post("/importacao/varejo-facil/lista/adicionar", data={"codigos": "1"})
    esperar_lista(cliente)
    id_ = cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"][0]["id"]
    r = cliente.post("/importacao/varejo-facil/lista/deletar", data={"ids": str(id_)})
    assert "1 item(ns) saíram da lista" in r.text
    assert cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"] == []
