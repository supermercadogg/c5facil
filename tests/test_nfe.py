"""Dados do fornecedor pelo XML da NF-e de entrada: leitura do XML, índice da pasta e cruzamento com o VF.
Só leitura: o C5Facil não altera os XMLs e não grava nada no VF nem no Consinco a partir deles."""

import os
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import models as m
from app.conectores.erros import ErroConector
from app.fontes.base import ItemFonte
from app.fontes.varejofacil import FonteVarejoFacil, notas_por_fornecedor
from app.main import criar_app
from app.nfe import repositorio
from app.nfe.repositorio import CODIGO_BARRAS, REFERENCIA
from app.nfe.xml import ler_nfe

CHAVE = "23261104131328002141550070012345611000000015"
OUTRA = "23261004131328002141550070012300011000000019"
NORSA, ATACADAO, ESTRANHO = "04131328002141", "78922542000109", "11222333000181"


def det(n, *, cprod="1001", xprod="DEL VAL FRU CAJ 450ML", cean="7894900559019", ucom="UN", qcom="12.0000",
        ceantrib="7894900559019", utrib="UN", qtrib="12.0000", ncm="22021000", cest="1711100"):
    cest_tag = f"<CEST>{cest}</CEST>" if cest else ""
    return (f'<det nItem="{n}"><prod><cProd>{cprod}</cProd><cEAN>{cean}</cEAN><xProd>{xprod}</xProd>'
            f"<NCM>{ncm}</NCM>{cest_tag}<CFOP>5405</CFOP><uCom>{ucom}</uCom><qCom>{qcom}</qCom><vUnCom>2.99</vUnCom>"
            f"<vProd>35.84</vProd><cEANTrib>{ceantrib}</cEANTrib><uTrib>{utrib}</uTrib><qTrib>{qtrib}</qTrib>"
            f"<vUnTrib>2.99</vUnTrib><indTot>1</indTot></prod><imposto/></det>")


def nfe_xml(chave=CHAVE, *itens, protocolo=True, numero="1234561", emissao="2026-11-11", cnpj=NORSA,
            emitente="NORSA REFRIGERANTES LTDA"):
    nfe = (f'<NFe xmlns="http://www.portalfiscal.inf.br/nfe"><infNFe Id="NFe{chave}" versao="4.00">'
           f"<ide><cUF>23</cUF><nNF>{numero}</nNF><serie>7</serie><dhEmi>{emissao}T10:00:00-03:00</dhEmi></ide>"
           f"<emit><CNPJ>{cnpj}</CNPJ><xNome>{emitente}</xNome></emit>"
           f"{''.join(itens) or det(1)}</infNFe></NFe>")
    if not protocolo:
        return nfe.encode()
    return (f'<?xml version="1.0" encoding="UTF-8"?><nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">'
            f'{nfe}<protNFe versao="4.00"><infProt><chNFe>{chave}</chNFe></infProt></protNFe></nfeProc>').encode()


RESUMO = (f'<resNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="1.01"><chNFe>{CHAVE}</chNFe>'
          "<CNPJ>04131328002141</CNPJ><xNome>NORSA</xNome><dhEmi>2026-11-11T10:00:00-03:00</dhEmi></resNFe>").encode()
EVENTO = b'<procEventoNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="1.00"><evento/></procEventoNFe>'


# --- XML ---

def test_le_a_nota_e_os_itens():
    nota = ler_nfe(nfe_xml(CHAVE, det(1), det(2, cprod="77", xprod="CX DEL VALLE", cean="SEM GTIN", ucom="CX",
                                            qcom="1.0000", utrib="UN", qtrib="12.0000", cest="")))
    assert (nota.situacao, nota.chave, nota.numero, nota.serie, nota.data_emissao) == ("nota", CHAVE, "1234561", "7", "2026-11-11")
    assert (nota.emitente_documento, nota.emitente_nome) == ("04131328002141", "NORSA REFRIGERANTES LTDA")
    um, dois = nota.itens
    assert (um.n_item, um.codigo, um.ean, um.ean_tributado, um.ncm, um.cest, um.quantidade) == (
        1, "1001", "7894900559019", "7894900559019", "22021000", "1711100", 12.0)
    assert (dois.ean, dois.unidade, dois.unidade_tributada, dois.cest) == ("", "CX", "UN", "")  # SEM GTIN = vazio


def test_nota_sem_protocolo_tambem_vale():
    assert ler_nfe(nfe_xml(CHAVE, protocolo=False)).chave == CHAVE


def test_resumo_evento_e_arquivo_estragado():
    resumo = ler_nfe(RESUMO)
    assert (resumo.situacao, resumo.chave, resumo.itens) == ("resumo", CHAVE, [])
    assert ler_nfe(EVENTO).situacao == "ignorado"
    assert ler_nfe(b"<nfeProc><NFe>").situacao == "invalido"
    assert ler_nfe(b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>').situacao in ("invalido", "ignorado")


# --- pasta ---

async def ler(fabrica, pasta) -> m.LeituraNfe:
    async with fabrica() as s:
        leitura = await repositorio.iniciar_leitura(s, "fulano")
    await repositorio.ler_pasta(leitura.id, str(pasta), fabrica)
    async with fabrica() as s:
        return await s.get(m.LeituraNfe, leitura.id)


async def indice(s) -> dict[str, str]:
    s.expire_all()
    return {a.caminho: a.situacao for a in (await s.scalars(select(m.NfeArquivo))).all()}


async def test_le_a_pasta_e_as_subpastas_sem_mexer_nos_arquivos(fabrica, s, tmp_path):
    pasta = tmp_path / "nfe"
    (pasta / "2026" / "11").mkdir(parents=True)
    (pasta / "2026" / "11" / "qualquer-nome.XML").write_bytes(nfe_xml(CHAVE, det(1), det(2, cean="17894900559016")))
    (pasta / "resumo.xml").write_bytes(RESUMO.replace(CHAVE.encode(), OUTRA.encode()))
    (pasta / "evento.xml").write_bytes(EVENTO)
    (pasta / "leia-me.txt").write_text("não é XML")
    antes = {p: p.stat().st_mtime for p in pasta.rglob("*") if p.is_file()}

    leitura = await ler(fabrica, pasta)

    assert leitura.situacao == "pronto" and "3 arquivo(s) lido(s) agora" in leitura.mensagem
    assert "1 nota(s) com 2 item(ns)" in leitura.mensagem
    assert await indice(s) == {"2026/11/qualquer-nome.XML": "nota", "resumo.xml": "resumo", "evento.xml": "ignorado"}
    assert {p: p.stat().st_mtime for p in pasta.rglob("*") if p.is_file()} == antes


async def test_le_de_novo_so_o_que_mudou_e_tira_o_que_saiu(fabrica, s, tmp_path):
    a, b = tmp_path / "a.xml", tmp_path / "b.xml"
    a.write_bytes(nfe_xml(CHAVE))
    b.write_bytes(nfe_xml(OUTRA))
    await ler(fabrica, tmp_path)

    leitura = await ler(fabrica, tmp_path)
    assert "0 arquivo(s) lido(s) agora" in leitura.mensagem

    a.write_bytes(nfe_xml(CHAVE, det(1), det(2)))
    os.utime(a, (time.time() + 10, time.time() + 10))
    b.unlink()
    leitura = await ler(fabrica, tmp_path)
    assert "1 arquivo(s) lido(s) agora; 1 saíram do índice" in leitura.mensagem
    assert await indice(s) == {"a.xml": "nota"}
    assert len((await s.scalars(select(m.NfeItem))).all()) == 2


async def test_copia_repetida_passa_a_valer_quando_a_original_sai(fabrica, s, tmp_path):
    (tmp_path / "a.xml").write_bytes(nfe_xml(CHAVE))
    (tmp_path / "b.xml").write_bytes(nfe_xml(CHAVE))
    await ler(fabrica, tmp_path)
    assert await indice(s) == {"a.xml": "nota", "b.xml": "repetida"}

    (tmp_path / "a.xml").unlink()
    await ler(fabrica, tmp_path)
    assert await indice(s) == {"b.xml": "nota"}


async def test_pasta_que_nao_existe_avisa(fabrica, tmp_path):
    leitura = await ler(fabrica, tmp_path / "nao-existe")
    assert leitura.situacao == "erro" and "NFE_XML_DIR" in leitura.mensagem


async def test_leitura_interrompida_ao_reiniciar(fabrica, s):
    leitura = await repositorio.iniciar_leitura(s, "fulano")
    assert await repositorio.iniciar_leitura(s, "outro") is None  # uma por vez
    await repositorio.marcar_interrompidas(s)
    await s.refresh(leitura)
    assert leitura.situacao == "erro" and "reiniciou" in leitura.mensagem


# --- fornecedores e notas de entrada no VF ---

def nota_vf(id_, chave, *, situacao="EFETIVADA", operacao="2026-11-12T03:00:00.000+00:00", emissao="2026-11-11",
            sequencial=1, produto=401401, fornecedor=10, documento=NORSA, nome="NORSA REFRIGERANTES LTDA(COCA-COLA)"):
    return {"id": id_, "chaveDaNfe": chave, "numeroNota": "1234561", "serie": "7", "dataEmissao": emissao,
            "dataOperacao": operacao, "situacao": situacao, "tipoDeOperacao": "ENTRADA", "tipoDeDocumentoFiscal": "NFE",
            "fornecedorId": fornecedor, "descricaoDaPessoa": nome, "documentoDaPessoa": documento,
            "itens": [{"produtoId": 5, "sequencial": 1},
                      {"produtoId": produto, "sequencial": sequencial, "produtoDescricao": "DEL VAL FRU CAJ 450M",
                       "quantidade": 12.0, "unidadeDeMedida": "UN", "quantidadeDeItensNaUnidade": 1.0}]}


def chave_nova(n: int) -> str:
    return f"2326{n:040d}"


def test_notas_por_fornecedor_da_mais_recente_para_a_mais_antiga():
    notas = [nota_vf(1, OUTRA, operacao="2026-10-01T03:00:00.000+00:00"),
             nota_vf(2, CHAVE, sequencial=3),
             {**nota_vf(3, chave_nova(1), emissao="2026-11-20"), "situacao": "PENDENTE_DE_ENTREGA", "dataOperacao": None},
             nota_vf(4, "", operacao="2026-11-29T03:00:00.000+00:00"),  # sem chave (nota não eletrônica)
             nota_vf(5, chave_nova(2), fornecedor=20, documento=ATACADAO, operacao="2026-09-01T03:00:00.000+00:00")]
    escolhidas = notas_por_fornecedor(notas, "401401")
    assert [n["chave"] for n in escolhidas] == [CHAVE, OUTRA, chave_nova(2), chave_nova(1)]  # efetivadas antes
    assert escolhidas[0]["data_entrada"] == "2026-11-12" and escolhidas[0]["fornecedor_id"] == 10
    assert escolhidas[0]["item"] == {"sequencial": 3, "descricao": "DEL VAL FRU CAJ 450M", "quantidade": 12.0,
                                     "unidade": "UN", "por_unidade": 1.0}
    # Guarda só as mais recentes de cada fornecedor.
    assert [n["chave"] for n in notas_por_fornecedor(notas, "401401", limite=1)] == [CHAVE, chave_nova(2)]
    assert notas_por_fornecedor([notas[3]], "401401") == []


async def test_fonte_busca_os_fornecedores_e_as_notas_no_vf(vf, fake_vf):
    fake_vf.produtos["401401"] = {"id": 401401, "descricao": "DEL VALLE FRUT CAJU 450ML"}
    fake_vf.vinculos["401401"] = [
        {"fornecedorId": 20, "referencia": "AT-9", "unidade": "CX", "quantidade": 6.0, "nivel": "SECUNDARIO"},
        {"fornecedorId": 10, "referencia": "1001", "unidade": "CX", "quantidade": 12.0, "nivel": "PRINCIPAL"},
        {"fornecedorId": 10, "referencia": "1002", "unidade": "UN", "quantidade": 1.0, "nivel": "SECUNDARIO"}]
    fake_vf.fornecedores["10"] = {"id": 10, "nome": "NORSA REFRIGERANTES LTDA", "numeroDoDocumento": "04.131.328/0021-41"}
    fake_vf.fornecedores["20"] = {"id": 20, "nome": "ATACADAO SA", "numeroDoDocumento": "78.922.542/0001-09"}
    fake_vf.notas = [nota_vf(2, CHAVE)]
    item = await FonteVarejoFacil(vf).ler_item("401401")
    assert item.entradas["fornecedores"] == [
        {"id": 10, "documento": NORSA, "nome": "NORSA REFRIGERANTES LTDA", "principal": True,
         "referencias": [{"codigo": "1001", "unidade": "CX", "quantidade": 12.0},
                         {"codigo": "1002", "unidade": "UN", "quantidade": 1.0}]},
        {"id": 20, "documento": ATACADAO, "nome": "ATACADAO SA", "principal": False,
         "referencias": [{"codigo": "AT-9", "unidade": "CX", "quantidade": 6.0}]}]
    assert [n["chave"] for n in item.entradas["notas"]] == [CHAVE]
    assert item.fornecedor_cnpj == NORSA  # o principal continua sendo o fornecedor da proposta
    consulta = next(r for r in fake_vf.requisicoes if r.url.path.endswith("/compra/notas-fiscais"))
    assert consulta.method == "GET" and consulta.url.params["q"] == "itens.produtoId==401401;tipoDeOperacao==ENTRADA"
    assert all(r.method == "GET" for r in fake_vf.requisicoes if not r.url.path.endswith("/auth"))


async def test_notas_que_nao_vem_nao_impedem_a_proposta(vf, fake_vf, monkeypatch):
    fake_vf.produtos["401401"] = {"id": 401401, "descricao": "DEL VALLE FRUT CAJU 450ML"}

    async def recusa(_):
        raise ErroConector("O Varejo Fácil recusou a consulta das notas.")

    monkeypatch.setattr(vf, "notas_de_entrada", recusa)
    item = await FonteVarejoFacil(vf).ler_item("401401")
    assert item.entradas == {"fornecedores": [], "notas": [], "erro": "O Varejo Fácil recusou a consulta das notas."}


# --- cruzamento ---

LISTA = [{"id": 10, "documento": NORSA, "nome": "NORSA REFRIGERANTES LTDA", "principal": True, "referencias": []}]


def produto(*notas, fornecedores=None, erro=None, **extra) -> ItemFonte:
    notas = notas or (nota_vf(2, CHAVE),)
    entradas = {"fornecedores": LISTA if fornecedores is None else fornecedores,
                "notas": notas_por_fornecedor(list(notas), "401401")}
    if erro:
        entradas["erro"] = erro
    dados = {"chave": "401401", "descricao": "DEL VALLE FRUT CAJU 450ML", "eans": ["7894900559019"],
             "outros_codigos": ["17894900559016 (embalagem com 12)"], "ncm": "22021000", "cest": "1711100",
             "entradas": entradas, **extra}
    return ItemFonte(**dados)


async def um_fornecedor(s, item) -> dict:
    dados = await repositorio.dos_fornecedores(s, item)
    assert dados["estado"] == "consultado" and len(dados["fornecedores"]) == 1, dados
    return dados["fornecedores"][0]


async def test_acha_o_item_pelo_numero_e_confere_pelo_ean(fabrica, s, tmp_path):
    (tmp_path / "n.xml").write_bytes(nfe_xml(CHAVE, det(1, cean="7891000000000", ceantrib="7891000000000"),
                                             det(2, cean="17894900559016", ucom="CX", qcom="1.0000", qtrib="12.0000")))
    await ler(fabrica, tmp_path)

    b = await um_fornecedor(s, produto(nota_vf(2, CHAVE, sequencial=2)))
    assert b["estado"] == "achado" and b["arquivo"] == "n.xml" and b["na_lista"] and b["principal"]
    assert b["item"]["n_item"] == 2 and b["item"]["ean"] == "17894900559016"
    assert b["item"]["por_unidade"] == 12.0
    assert b["nota"]["no_vf"] and b["nota"]["data_entrada"] == "2026-11-12"
    assert b["como"] == "pelo número do item na nota do Varejo Fácil e pelo código de barras" and b["avisos"] == []


async def test_numero_que_nao_bate_usa_o_ean(fabrica, s, tmp_path):
    (tmp_path / "n.xml").write_bytes(nfe_xml(CHAVE, det(1, cean="7891000000000", ceantrib="7891000000000"), det(2)))
    await ler(fabrica, tmp_path)

    b = await um_fornecedor(s, produto(nota_vf(2, CHAVE, sequencial=1)))
    assert b["item"]["n_item"] == 2
    assert b["como"] == "pelo código de barras (o número do item no Varejo Fácil não bateu com o XML)"


async def test_sem_ean_vale_o_numero_e_avisa_diferencas(fabrica, s, tmp_path):
    (tmp_path / "n.xml").write_bytes(nfe_xml(CHAVE, det(1, cprod="555", cean="SEM GTIN", ceantrib="7890000000017",
                                                        ncm="22029900", cest="0300700")))
    await ler(fabrica, tmp_path)
    lista = [{**LISTA[0], "referencias": [{"codigo": "1001", "unidade": "CX", "quantidade": 12.0}]}]

    b = await um_fornecedor(s, produto(fornecedores=lista))
    assert b["estado"] == "achado" and b["como"] == "pelo número do item na nota do Varejo Fácil"
    assert b["avisos"] == [
        "O NCM da nota (22029900) é diferente do NCM do Varejo Fácil (22021000).",
        "O CEST da nota (0300700) é diferente do CEST do Varejo Fácil (1711100).",
        "O código de barras 7890000000017 da nota não está no cadastro do produto no Varejo Fácil.",
        "O código do produto na nota (555) é diferente da referência deste fornecedor no Varejo Fácil (1001).",
    ]


async def test_cada_fornecedor_tem_a_sua_nota_mais_recente_em_todos_os_xmls(fabrica, s, tmp_path):
    # NORSA: a entrada do VF é de outubro, mas há uma nota mais nova na pasta, achada pela referência (sem EAN).
    (tmp_path / "out.xml").write_bytes(nfe_xml(OUTRA, det(1), emissao="2026-10-01"))
    (tmp_path / "nov.xml").write_bytes(nfe_xml(chave_nova(1), det(1, cprod="00777", cean="SEM GTIN",
                                                                  ceantrib="SEM GTIN"), numero="9500000", emissao="2026-11-20"))
    # ATACADÃO: na lista, sem entrada no VF; achado pelo código de barras de caixa.
    (tmp_path / "at.xml").write_bytes(nfe_xml(chave_nova(2), det(4, cprod="AT-9", cean="17894900559016", ucom="CX",
                                                                 qcom="1.0000"), cnpj=ATACADAO, emitente="ATACADAO SA",
                                              numero="123", emissao="2026-11-05"))
    # Fornecedor fora da lista do VF, achado pelo código de barras; e outra nota dele sem o produto.
    (tmp_path / "x.xml").write_bytes(nfe_xml(chave_nova(3), det(7), cnpj=ESTRANHO, emitente="DISTRIBUIDORA X",
                                             numero="55", emissao="2026-11-25"))
    (tmp_path / "y.xml").write_bytes(nfe_xml(chave_nova(4), det(1, cean="7891000000000", ceantrib="7891000000000"),
                                             cnpj=ESTRANHO, emissao="2026-11-28"))
    await ler(fabrica, tmp_path)
    lista = [{**LISTA[0], "referencias": [{"codigo": "777", "unidade": "CX", "quantidade": 12.0}]},
             {"id": 20, "documento": ATACADAO, "nome": "ATACADAO SA", "principal": False,
              "referencias": [{"codigo": "AT-9", "unidade": "CX", "quantidade": 6.0}]},
             {"id": 30, "documento": "99888777000166", "nome": "SEM NOTA LTDA", "principal": False, "referencias": []}]

    dados = await repositorio.dos_fornecedores(s, produto(nota_vf(1, OUTRA, emissao="2026-10-01"), fornecedores=lista))
    # A nota mais recente primeiro, seja qual for o fornecedor; sem nota, por último.
    estranho, norsa, atacadao, sem_nota = dados["fornecedores"]
    assert [(b["nota"] or {}).get("data_emissao") for b in dados["fornecedores"]] == [
        "2026-11-25", "2026-11-20", "2026-11-05", None]

    assert (norsa["arquivo"], norsa["item"]["codigo"], norsa["como"]) == ("nov.xml", "00777", REFERENCIA)
    assert norsa["nota"]["numero"] == "9500000" and not norsa["nota"]["no_vf"] and norsa["nota"]["fora_do_vf"]
    assert norsa["avisos"] == []  # 00777 = 777 (referência sem os zeros da frente)
    assert (atacadao["arquivo"], atacadao["como"]) == ("at.xml", f"{REFERENCIA} e {CODIGO_BARRAS}")
    assert atacadao["item"]["n_item"] == 4 and atacadao["nota"]["fora_do_vf"]
    assert sem_nota["estado"] == "sem_nota" and "Nenhum XML da pasta deste fornecedor tem o produto" in sem_nota["mensagem"]
    assert estranho["na_lista"] is False and estranho["nome"] == "DISTRIBUIDORA X"
    assert (estranho["arquivo"], estranho["como"]) == ("x.xml", CODIGO_BARRAS)


async def test_ultima_entrada_sem_xml_mostra_a_anterior_da_pasta(fabrica, s, tmp_path):
    (tmp_path / "out.xml").write_bytes(nfe_xml(OUTRA, det(1), numero="1230001", emissao="2026-10-01"))
    await ler(fabrica, tmp_path)
    item = produto(nota_vf(2, CHAVE), nota_vf(1, OUTRA, operacao="2026-10-02T03:00:00.000+00:00", emissao="2026-10-01"))

    b = await um_fornecedor(s, item)
    assert b["arquivo"] == "out.xml" and b["nota"]["no_vf"] and b["nota"]["data_entrada"] == "2026-10-02"
    assert b["avisos"][0] == ("Na última entrada deste fornecedor no Varejo Fácil (NF-e 1234561, emitida em "
                              "11/11/2026), o XML desta nota não está na pasta. Os dados abaixo são da nota anterior "
                              "mais recente que está na pasta.")


async def test_quando_nao_da_para_achar(fabrica, s, tmp_path):
    b = await um_fornecedor(s, produto())
    assert b["estado"] == "sem_xml" and b["nota"]["numero"] == "1234561"
    assert b["mensagem"].startswith("O XML desta nota não está na pasta. Nenhuma outra nota deste fornecedor")
    (tmp_path / "r.xml").write_bytes(RESUMO)
    await ler(fabrica, tmp_path)
    assert (await um_fornecedor(s, produto()))["estado"] == "resumo"

    (tmp_path / "n.xml").write_bytes(nfe_xml(CHAVE, det(1, cean="7891000000000", ceantrib="7891000000000")))
    await ler(fabrica, tmp_path)
    b = await um_fornecedor(s, produto(nota_vf(2, CHAVE, sequencial=5)))
    assert b["estado"] == "sem_item" and "o item 5 do Varejo Fácil não existe no XML" in b["mensagem"]

    assert (await repositorio.dos_fornecedores(s, produto(entradas={})))["estado"] == "sem_consulta"
    vazio = await repositorio.dos_fornecedores(s, produto(entradas={"fornecedores": [], "notas": []}))
    assert vazio["fornecedores"] == [] and "não tem fornecedor na lista do Varejo Fácil" in vazio["mensagem"]
    sem_vf = await repositorio.dos_fornecedores(s, produto(entradas={"fornecedores": LISTA, "notas": [], "erro": "caiu"}))
    assert sem_vf["mensagem"].startswith("Não foi possível buscar as notas de entrada no Varejo Fácil: caiu")
    assert sem_vf["fornecedores"][0]["estado"] == "sem_nota"


# --- telas ---

@pytest.fixture
def cliente(vf, consinco, database_url, tmp_path):
    app = criar_app(vf=vf, consinco=consinco, database_url=database_url, pasta_nfe=str(tmp_path))
    with TestClient(app) as c:
        c.post("/entrar", data={"usuario": "fulano", "senha": "certa", "volta": "/"})
        yield c


def esperar(cliente, url, texto):
    for _ in range(100):
        r = cliente.get(url)
        if texto not in r.text:
            return r
        time.sleep(0.05)
    raise AssertionError(f"{url} continua com {texto!r}")


def test_proposta_mostra_os_dados_do_fornecedor(cliente, fake_vf, fake_consinco, tmp_path):
    (tmp_path / "nota.xml").write_bytes(nfe_xml(CHAVE, det(1, cprod="DV450", xprod="SUCO DEL VALLE CAJU 450ML")))
    fake_vf.produtos["401401"] = {"id": 401401, "descricao": "DEL VALLE FRUT CAJU 450ML", "ncmId": "22021000",
                                  "cest": 1711100, "unidadeDeVenda": "UN"}
    fake_vf.codigos["401401"] = [{"id": "07894900559019", "tipo": "EAN", "fator": 1.0, "produtoId": 401401}]
    fake_vf.vinculos["401401"] = [{"fornecedorId": 10, "referencia": "DV450", "unidade": "CX", "quantidade": 12.0,
                                   "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["10"] = {"id": 10, "nome": "NORSA REFRIGERANTES LTDA", "numeroDoDocumento": NORSA}
    fake_vf.notas = [nota_vf(2, CHAVE)]

    r = cliente.post("/importacao/varejo-facil", data={"codigos": "401401"}, follow_redirects=False)
    esperar(cliente, r.headers["location"], "Preparando")
    esperar(cliente, "/importacao/varejo-facil/lista", 'id="situacao-nfe"')  # a pasta foi lida junto com a lista
    proposta = cliente.get(r.headers["location"]).text.split('href="/importacao/propostas/')[1].split('"')[0]

    tela = cliente.get(f"/importacao/propostas/{proposta}").text
    assert "Nas notas dos fornecedores" in tela and "SUCO DEL VALLE CAJU 450ML" in tela and "DV450" in tela
    assert "Fornecedor principal do produto no Varejo Fácil, referência DV450." in tela
    assert "NF-e 1234561, série 7, emitida em 11/11/2026, entrada no Varejo Fácil em 12/11/2026." in tela
    assert 'Arquivo: <span class="quebra">nota.xml</span>' in tela
    assert ("achado pelo número do item na nota do Varejo Fácil, pela referência do fornecedor no Varejo Fácil e "
            "pelo código de barras") in tela
    assert fake_consinco.escritas == []
    assert all(req.method == "GET" for req in fake_vf.requisicoes)


def test_tela_de_importacao_le_a_pasta(cliente, tmp_path):
    (tmp_path / "nota.xml").write_bytes(nfe_xml(CHAVE))
    (tmp_path / "estragado.xml").write_bytes(b"<x>")
    assert "A pasta ainda não foi lida" in cliente.get("/importacao/varejo-facil/lista").text

    r = cliente.post("/importacao/nfe/ler", follow_redirects=False)
    assert r.status_code == 303
    tela = esperar(cliente, "/importacao/varejo-facil/lista", 'id="situacao-nfe"').text
    assert "1 nota(s) no índice, de 2 arquivo(s)" in tela and "estragado.xml" in tela and "Não é um XML válido" in tela


# --- fornecedor sugerido na proposta: o da nota mais recente ---

async def test_proposta_sugere_o_fornecedor_da_nota_mais_recente(fabrica, s, tmp_path):
    from app.importacao.servico import fornecedor_proposto
    from app.parametros import carregar

    params = await carregar(s)
    principal = {"fornecedor_cnpj": NORSA, "codigo_fornecedor": "777"}  # o principal do VF, como era antes
    (tmp_path / "nov.xml").write_bytes(nfe_xml(chave_nova(1), det(1, cprod="00777"), emissao="2026-11-20"))
    (tmp_path / "x.xml").write_bytes(nfe_xml(chave_nova(3), det(7, cprod="X-55"), cnpj=ESTRANHO,
                                             emitente="DISTRIBUIDORA X", emissao="2026-11-25"))
    await ler(fabrica, tmp_path)
    lista = [{**LISTA[0], "referencias": [{"codigo": "777", "unidade": "CX", "quantidade": 12.0}]}]

    # A nota mais recente é a da DISTRIBUIDORA X, que nem está na lista do VF: o código é o do produto na nota.
    item = produto(nota_vf(1, OUTRA, emissao="2026-10-01"), fornecedores=lista, **principal)
    assert await fornecedor_proposto(s, item, params) == {"fornecedor_cnpj": ESTRANHO, "codigo_fornecedor": "X-55"}

    # Nota mais recente no VF sem o XML na pasta: o CNPJ dela e a referência do fornecedor na embalagem de compra.
    lista_at = [*lista, {"id": 20, "documento": ATACADAO, "nome": "ATACADAO SA", "principal": False,
                         "referencias": [{"codigo": "AT-1", "unidade": "UN", "quantidade": 1.0},
                                         {"codigo": "AT-6", "unidade": "CX", "quantidade": 6.0}]}]
    item = produto(nota_vf(9, chave_nova(9), fornecedor=20, documento=ATACADAO, emissao="2026-12-01"),
                   fornecedores=lista_at, qtd_compra=6.0, **principal)
    assert await fornecedor_proposto(s, item, params) == {"fornecedor_cnpj": ATACADAO, "codigo_fornecedor": "AT-6"}

    # Sem nota nenhuma (nem no VF nem na pasta): o fornecedor principal do VF.
    item = ItemFonte(chave="5", descricao="OUTRO", eans=["7890000000005"], entradas={"fornecedores": LISTA, "notas": []},
                     **principal)
    assert await fornecedor_proposto(s, item, params) == principal
