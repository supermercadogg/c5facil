"""Lista de importação (docs/lista-importacao.md): adicionar, conferir, deletar e gerar lote com os marcados."""

import asyncio
import re
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import models as m
from app.fontes.varejofacil import FonteVarejoFacil
from app.importacao import servico as importacao
from app.lista import servico as lista
from app.main import criar_app
from tests.conftest import PARAMS_FAMILIA, configurar
from tests.test_importacao import campos_basicos, produto_vf


async def montar_lista(s, fabrica, vf, sessao_consinco, chaves) -> dict[str, m.Proposta]:
    lote = await lista.lote_da_lista(s, "varejofacil", "fulano")
    lote_id = lote.id
    await lista.adicionar(s, lote, chaves, "fulano")
    await lista.preparar(lote_id, FonteVarejoFacil(vf), sessao_consinco, fabrica, asyncio.Lock())
    s.expire_all()
    return {p.chave_fonte: p for p in await lista.propostas(s, await s.get(m.Lote, lote_id))}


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
    assert da_lista.mensagem.startswith(f"Gravado pelo lote {lote.id}: produto")


async def test_lote_que_acha_o_produto_no_consinco_marca_o_item_da_lista(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    da_lista = (await montar_lista(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.codigos.append({"idProduto": 77, "idFamilia": 8, "codigoAcesso": "1", "tipoCodigo": "I"})  # por fora
    lote = await importacao.criar_lote(s, fonte="varejofacil", chaves=["1"], usuario="fulano")
    await importacao.preparar_lote(lote.id, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    await s.refresh(da_lista)
    assert da_lista.situacao == m.JA_CADASTRADO and (da_lista.id_consinco, da_lista.id_familia) == (77, 8)
    assert da_lista.mensagem == f"Já estava no Consinco, conferido pelo lote {lote.id}: produto 77, família 8."


def test_para_o_lote_deixa_de_fora_o_que_nao_pode_ser_aprovado_de_novo():
    def item(id_, situacao, aprovada=None):
        return m.Proposta(id=id_, chave_fonte=str(id_), situacao=situacao, aprovada=aprovada)
    todas = [item(1, m.PENDENTE), item(2, m.FALHA), item(3, m.NAO_ENCONTRADO), item(4, m.INCONSISTENTE),
             item(5, m.GRAVADO), item(6, m.JA_CADASTRADO), item(7, m.GRAVANDO), item(8, m.VERIFICAR),
             item(9, m.REJEITADO), item(10, m.PENDENTE),
             item(11, m.FALHA, {"metodo": m.ESTRUTURAIS, "passos": [{"parte": "familia", "situacao": "gravado"}]})]
    chaves, fora = lista.para_o_lote(todas, [i for i in range(1, 12) if i != 10])  # o 10 não foi marcado
    assert chaves == ["1", "2", "3", "4"]
    assert [f.split(" ")[0] for f in fora] == ["5", "6", "7", "8", "9", "11"]


async def test_deletar_nao_tira_migrado(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 4, "ARROZ")
    produto_vf(fake_vf, 5, "FEIJAO")
    fake_consinco.codigos.append({"idProduto": 77, "idFamilia": 8, "codigoAcesso": "5", "tipoCodigo": "I"})
    itens = await montar_lista(s, fabrica, vf, sessao_consinco, ["4", "5"])
    lote = await lista.lote_da_lista(s, "varejofacil", "fulano")

    removidos, bloqueados = await lista.deletar(s, lote, [itens[c].id for c in ("4", "5")])
    assert removidos == 1 and len(bloqueados) == 1 and bloqueados[0].startswith("5 (Migrado")
    assert {p.chave_fonte for p in await lista.propostas(s, lote)} == {"5"}
    assert lote.total == 1


async def test_codigo_f_na_familia_existente_so_com_fornecedor_da_familia(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "OLEO")
    proposta = (await montar_lista(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    with pytest.raises(importacao.ErroValidacao) as e:  # a família 55 não tem fornecedor
        await importacao.aprovar_e_gravar(s, proposta, campos_basicos(
            familia_modo="existente", seq_familia="55", codigo_fornecedor="X1"), sessao_consinco, "varejofacil")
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


def test_marcados_da_lista_viram_um_lote_de_importacao(cliente, fake_vf, fake_consinco):
    for id_, nome in ((1, "ARROZ"), (2, "FEIJAO"), (3, "MILHO"), (4, "SAL")):
        produto_vf(fake_vf, id_, nome)
        fake_vf.precos.append({"produtoId": id_, "lojaId": 1, "precoVenda1": 39.9})
    fake_consinco.codigos.append({"idProduto": 77, "idFamilia": 8, "codigoAcesso": "3", "tipoCodigo": "I"})
    cliente.post("/configuracoes", data=PARAMS_FAMILIA)
    r = cliente.post("/importacao/varejo-facil/lista/adicionar", data={"codigos": "1\n2\n3\n4\n1"})
    assert "4 código(s) adicionado(s)" in r.text
    esperar_lista(cliente)
    tela = cliente.get("/importacao/varejo-facil/lista").text
    assert "Gerar lote de importação" in tela and "Migrar marcados" not in tela
    linhas = {l["chave"]: l for l in cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"]}
    fake_vf.produtos["1"]["descricao"] = "ARROZ AGULHINHA"  # mudou no VF depois de entrar na lista

    r = cliente.post("/importacao/varejo-facil/lista/lote",
                     data={"ids": ",".join(str(linhas[c]["id"]) for c in ("1", "2", "3"))}, follow_redirects=False)
    url = r.headers["location"]
    assert url.startswith("/importacao/lotes/")
    tela = cliente.get(url).text
    assert "Lote de importação gerado com 2 item(ns)" in tela and "3 (Migrado)" in tela  # o 3 já está no Consinco
    for _ in range(100):
        tela = cliente.get(url).text
        if "Preparando:" not in tela:
            break
        time.sleep(0.05)
    assert "ARROZ AGULHINHA" in tela and "FEIJAO" in tela and "SAL" not in tela and "MILHO" not in tela
    assert url in cliente.get("/importacao/varejo-facil/manual").text  # aparece nos lotes anteriores
    assert fake_consinco.escritas == []

    # Cada item é aprovado na proposta dele, como na Importação manual, e a lista fica em dia.
    proposta = re.search(r'/importacao/propostas/\d+(?=">1</a>)', tela).group()
    r = cliente.post(f"{proposta}/aprovar", data={**campos_basicos(), "preco": "39,90"}, follow_redirects=False)
    assert r.status_code == 303
    linhas = {l["chave"]: l for l in cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"]}
    assert linhas["1"]["situacao"] == "Migrado" and linhas["1"]["produto_consinco"]
    assert linhas["2"]["situacao"] == "A migrar" and linhas["4"]["situacao"] == "A migrar"


def test_lote_so_com_migrados_ou_grande_demais_nao_e_gerado(cliente, fake_vf, fake_consinco, monkeypatch):
    produto_vf(fake_vf, 1, "ARROZ")
    produto_vf(fake_vf, 2, "FEIJAO")
    produto_vf(fake_vf, 3, "MILHO")
    fake_consinco.codigos.append({"idProduto": 77, "idFamilia": 8, "codigoAcesso": "1", "tipoCodigo": "I"})
    cliente.post("/importacao/varejo-facil/lista/adicionar", data={"codigos": "1\n2\n3"})
    esperar_lista(cliente)
    ids = {l["chave"]: str(l["id"]) for l in cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"]}
    endereco = "/importacao/varejo-facil/lista/lote"
    assert "Nenhum lote foi gerado. 1 marcado(s) não entraram: 1 (Migrado)." in cliente.post(
        endereco, data={"ids": ids["1"]}).text
    assert "Marque os itens que quer migrar" in cliente.post(endereco, data={"ids": ""}).text
    monkeypatch.setattr(lista, "MAX_LOTE", 1)
    assert "Um lote tem no máximo 1 itens, e os marcados são 2" in cliente.post(
        endereco, data={"ids": f"{ids['2']},{ids['3']}"}).text
    assert "/importacao/lotes/" not in cliente.get("/importacao/varejo-facil/manual").text


def test_planilha_de_revisao_foi_desativada(cliente):
    base = "/importacao/varejo-facil/lista"
    assert cliente.get(f"{base}/revisao").status_code == 404
    for rota in ("migrar", "grupo", "propostas/1/aprovar", "propostas/1/rascunho"):
        assert cliente.post(f"{base}/{rota}").status_code == 404


def test_deletar_pela_tela(cliente, fake_vf):
    produto_vf(fake_vf, 1, "ARROZ")
    cliente.post("/importacao/varejo-facil/lista/adicionar", data={"codigos": "1"})
    esperar_lista(cliente)
    id_ = cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"][0]["id"]
    r = cliente.post("/importacao/varejo-facil/lista/deletar", data={"ids": str(id_)})
    assert "1 item(ns) saíram da lista" in r.text
    assert cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"] == []
