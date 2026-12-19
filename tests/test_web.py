import json
from urllib.parse import urlencode
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import models as m
from app.main import criar_app
from tests.conftest import FORNECEDOR_NESTLE_VF, PARAMS_FAMILIA


@pytest.fixture
def cliente(vf, consinco, database_url):
    app = criar_app(vf=vf, consinco=consinco, database_url=database_url)
    with TestClient(app) as c:
        yield c


def entrar(cliente):
    r = cliente.post("/entrar", data={"usuario": "fulano", "senha": "certa", "volta": "/"}, follow_redirects=False)
    assert r.status_code == 303


def test_sem_login_vai_para_entrar(cliente):
    r = cliente.get("/importacao/varejo-facil", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/entrar")


def test_senha_errada_mostra_mensagem(cliente):
    r = cliente.post("/entrar", data={"usuario": "fulano", "senha": "x"})
    assert r.status_code == 401 and "incorretos" in r.text


def test_fluxo_completo_de_importacao(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["1"] = {"id": 1, "descricao": "ARROZ T1 5KG", "unidadeDeVenda": "UN"}
    fake_vf.vinculos["1"] = [{"fornecedorId": 3, "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["3"] = {"numeroDoDocumento": "67074924000103", "nome": "CAMIL"}
    fake_vf.codigos["1"] = [{"id": "7896006716112"}]
    entrar(cliente)

    r = cliente.post("/configuracoes", data=PARAMS_FAMILIA)
    assert "Configurações salvas" in r.text

    r = cliente.post("/importacao/varejo-facil", data={"codigos": "1\n2"}, follow_redirects=False)
    url_lote = r.headers["location"]
    for _ in range(50):
        pagina = cliente.get(url_lote).text
        if "Preparando" not in pagina:
            break
        time.sleep(0.05)
    assert "ARROZ T1 5KG" in pagina and "Não encontrado na origem" in pagina

    r = cliente.get(url_lote.replace("lotes", "propostas"))  # primeira proposta tem o mesmo id do lote neste banco novo
    assert "Como vai ficar no Consinco" in r.text and "7896006716112" in r.text
    assert "já é fornecedor no Consinco" in r.text
    assert fake_consinco.escritas == []  # abrir a proposta não grava nada

    form = {"descricao_reduzida": "ARROZ 5KG", "eans": "7896006716112",
            "familia_modo": "nova", "familia_nome": "ARROZ", "pesavel": "N", "permite_decimal": "N",
            "embalagem_sigla": "UN", "fornecedor_cnpj": "67074924000103", "preco": "5,49"}
    r = cliente.post("/importacao/propostas/1/aprovar", data=form)
    assert "Gravado no Consinco como produto 1001" in r.text and "Origem da mercadoria: 0" in r.text
    escrita, _origem, _ipi, _lista, _preco = fake_consinco.escritas
    assert json.loads(escrita.content)["codigos"][0] == {"TipoCodigo": "I", "CodigoAcesso": "1", "QtdEmbalagem": 1, "IndUtilVenda": "N"}

    r = cliente.get("/auditoria")
    assert "varejofacil:1" in r.text and "fulano" in r.text


def test_formulario_com_erro_mostra_o_que_corrigir(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["1"] = {"id": 1, "descricao": "ARROZ"}
    entrar(cliente)
    cliente.post("/importacao/varejo-facil", data={"codigos": "1"})
    time.sleep(0.2)
    r = cliente.post("/importacao/propostas/1/aprovar", data={"descricao_reduzida": "", "familia_modo": "nova"})
    assert r.status_code == 422 and "Informe a descrição reduzida" in r.text and "Configurações" in r.text
    assert fake_consinco.escritas == []


def preparar_um(cliente, codigo="1"):
    r = cliente.post("/importacao/varejo-facil", data={"codigos": codigo}, follow_redirects=False)
    for _ in range(50):
        if "Preparando" not in cliente.get(r.headers["location"]).text:
            return
        time.sleep(0.05)


def test_cadastra_fornecedor_que_nao_existe_no_consinco(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["7681"] = {"id": 7681, "descricao": "PRESTIGIO 33G", "unidadeDeVenda": "UN"}
    fake_vf.vinculos["7681"] = [{"fornecedorId": 246, "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["246"] = FORNECEDOR_NESTLE_VF
    entrar(cliente)
    preparar_um(cliente, "7681")

    r = cliente.get("/importacao/propostas/1")
    assert "ainda não está no Consinco" in r.text and "NESTLE BRASIL LTDA (GAROTO)" in r.text
    assert fake_consinco.escritas == []

    form = {f"forn_{k}": v for k, v in {
        "documento": "68306674048783", "razao_social": "NESTLE BRASIL LTDA.", "fantasia": "NESTLE BRASIL",
        "tipo": "D", "cidade": "AQUIRAZ", "uf": "CE", "bairro": "CAMARA", "tipo_logradouro": "R",
        "logradouro": "116, KM 23", "contribuinte_icms": "S"}.items()}
    r = cliente.post("/importacao/propostas/1/fornecedor", data=form)
    assert "Fornecedor gravado no Consinco" in r.text and "já é fornecedor no Consinco" in r.text
    [escrita] = fake_consinco.escritas
    assert json.loads(escrita.content)["pessoa"]["nomeLogradouro"] == "116, KM 23"


def test_pessoa_que_nao_e_fornecedor_fica_para_o_operador_decidir(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["7681"] = {"id": 7681, "descricao": "PRESTIGIO 33G", "unidadeDeVenda": "UN"}
    fake_vf.vinculos["7681"] = [{"fornecedorId": 246, "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["246"] = FORNECEDOR_NESTLE_VF
    fake_consinco.adicionar_pessoa("68306674048783", "NESTLE BRASIL LTDA.", fornecedor=False)
    entrar(cliente)
    preparar_um(cliente, "7681")

    r = cliente.get("/importacao/propostas/1")
    assert "mas ela não é fornecedor" in r.text and "Cadastrar fornecedor no Consinco" not in r.text
    r = cliente.post("/importacao/propostas/1/fornecedor", data={"forn_documento": "68306674048783"})
    assert r.status_code == 422
    assert fake_consinco.escritas == []


def test_origem_que_nao_gravou_tem_botao_para_tentar_de_novo(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["1"] = {"id": 1, "descricao": "AZEITE 500ML", "unidadeDeVenda": "UN", "tabelaA": "IMPORTACAO_DIRETA"}
    fake_vf.vinculos["1"] = [{"fornecedorId": 3, "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["3"] = {"numeroDoDocumento": "67074924000103", "nome": "CAMIL"}
    entrar(cliente)
    preparar_um(cliente, "1")
    html = cliente.get("/importacao/propostas/1").text
    assert 'name="origem"' not in html and 'name="id_marca"' not in html  # sempre os parâmetros
    assert "Origem da mercadoria: 0 (Nacional)" in html and "Marca: 1 (SEM MARCA)" in html

    fake_consinco.resposta_patch = httpx.Response(400, json={"message": "Origem inválida"})
    form = {"descricao_reduzida": "AZEITE", "familia_modo": "nova",
            "familia_nome": "AZEITE", "embalagem_sigla": "UN",
            "fornecedor_cnpj": "67074924000103", "preco": "5,49"}
    r = cliente.post("/importacao/propostas/1/aprovar", data=form)
    assert "Origem inválida" in r.text and "Completar o cadastro" in r.text

    fake_consinco.resposta_patch = None
    r = cliente.post("/importacao/propostas/1/familia")
    assert "Origem da mercadoria: 0" in r.text and "Completar o cadastro" not in r.text
    # IPI, lista e preço na 1ª vez; só a origem de novo
    assert [e.method for e in fake_consinco.escritas] == ["POST", "PATCH", "PATCH", "POST", "POST", "PATCH"]


def test_codigo_no_fornecedor_que_nao_gravou_tem_botao_para_tentar_de_novo(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["1"] = {"id": 1, "descricao": "AZEITE 500ML", "unidadeDeVenda": "UN"}
    fake_vf.vinculos["1"] = [{"fornecedorId": 3, "referencia": "4403", "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["3"] = {"numeroDoDocumento": "67074924000103", "nome": "CAMIL"}
    entrar(cliente)
    preparar_um(cliente, "1")

    fake_consinco.uma_vez["Produto/produto-codigo"] = httpx.Response(400, json={"message": "Embalagem inválida"})
    form = {"descricao_reduzida": "AZEITE", "familia_modo": "nova", "familia_nome": "AZEITE", "embalagem_sigla": "UN",
            "fornecedor_cnpj": "67074924000103", "codigo_fornecedor": "4403", "preco": "5,49"}
    r = cliente.post("/importacao/propostas/1/aprovar", data=form)
    botao = 'action="/importacao/propostas/1/familia"'  # Completar o cadastro
    assert "Embalagem inválida" in r.text and "Código no fornecedor (4403)" in r.text and botao in r.text
    html = cliente.get("/importacao/propostas/1").text
    assert "api/v1/Produto/produto-codigo" in html and '"cgcFornecedor": "67074924"' in html

    r = cliente.post("/importacao/propostas/1/familia")
    assert "Código no fornecedor: 4403." in r.text and botao not in r.text
    assert [r.url.path.rsplit("/", 1)[-1] for r in fake_consinco.escritas].count("produto-codigo") == 2


def test_telas_abrem(cliente):
    entrar(cliente)
    for url in ("/", "/importacao/varejo-facil", "/precos", "/configuracoes", "/auditoria"):
        assert cliente.get(url).status_code == 200, url
    assert m.ROTULOS


def test_comparar_precos_sem_chave_do_vf_para_com_aviso(fake_vf, consinco, fake_consinco, database_url):
    from app.conectores.varejofacil import VarejoFacil
    from tests.conftest import VF_URL

    fake_consinco.codigos.append({"idProduto": 11, "idFamilia": 1, "codigoAcesso": "2", "tipoCodigo": "I"})
    sem_chave = VarejoFacil(VF_URL, transport=httpx.MockTransport(fake_vf), espera=0)
    with TestClient(criar_app(vf=sem_chave, consinco=consinco, database_url=database_url)) as cliente:
        entrar(cliente)
        url = cliente.post("/precos", data={"codigos": "2"}, follow_redirects=False).headers["location"]
        for _ in range(100):
            pagina = cliente.get(url)
            assert pagina.status_code == 200
            if "Comparando:" not in pagina.text:
                break
            time.sleep(0.05)
        assert "VF_API_KEY" in pagina.text and "Comparar de novo os que faltam (1)" in pagina.text
        assert 'name="marcado"' not in pagina.text  # o item fica sem comparação, sem o mesmo erro nele


def test_item_com_erro_na_comparacao_abre_sem_preco():
    from app.web.base import templates

    html = templates.env.from_string("{{ x.preco | reais }} {{ y | reais }} {{ 1234.5 | reais }}").render(x={}, y=None)
    assert html == "— — R$ 1.234,50"


def test_tela_da_proposta_mostra_os_campos_das_apis(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["7681"] = {"id": 7681, "descricao": "PRESTIGIO 33G", "unidadeDeVenda": "UN", "tabelaA": "NACIONAL",
                                "codigoInterno": "7681", "secaoId": 19, "pesoBruto": 0.033, "marcaId": 7}
    fake_vf.vinculos["7681"] = [{"fornecedorId": 246, "referencia": "12520233", "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["246"] = FORNECEDOR_NESTLE_VF
    entrar(cliente)
    preparar_um(cliente, "7681")
    html = cliente.get("/importacao/propostas/1").text
    assert html.count('class="info"') > 30
    assert 'name="codigo_fornecedor" value="12520233"' in html and "tipoCodigo = F" in html
    assert "<code>descricaoReduzida</code>" in html and "GET /v1/produto/produtos/{id}" in html
    assert "<code>pessoa.nomeRazaoSocial</code>" in html  # quadro do fornecedor
    assert "<code>codigoInterno</code>" in html  # detalhes do VF
    # Fora do cartão do VF: marca, tabelaA, seção/grupo/subgrupo e pesos.
    assert "<dt>Marca" not in html and "<dt>tabelaA" not in html and "<dt>secaoId" not in html
    assert "<dt>pesoBruto" not in html
    assert not any("/marcas/" in r.url.path for r in fake_vf.requisicoes)  # a marca do VF não é lida

    async def como_proposta_antiga():  # preparada antes de 30/11/2026, com a marca e os detalhes que saíram
        async with cliente.app.state.fabrica() as s:
            p = await s.get(m.Proposta, 1)
            p.dados_fonte = {**p.dados_fonte, "marca_nome": "NESTLE", "marca_fonte": "7",
                             "detalhes": {**p.dados_fonte["detalhes"], "tabelaA": "NACIONAL", "pesoLiquido": 0.033}}
            await s.commit()

    cliente.portal.call(como_proposta_antiga)
    html = cliente.get("/importacao/propostas/1").text
    assert "<dt>codigoInterno" in html and "<dt>tabelaA" not in html and "<dt>pesoLiquido" not in html
    assert "<dt>Marca" not in html and "(código 7)" not in html
    assert "não vem do Varejo Fácil" in html  # origem da mercadoria


def test_cadastro_pelo_cadastros_estruturais_mostra_o_metodo(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["1"] = {"id": 1, "descricao": "ARROZ T1 5KG", "unidadeDeVenda": "UN"}
    fake_vf.vinculos["1"] = [{"fornecedorId": 3, "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["3"] = {"numeroDoDocumento": "67074924000103", "nome": "CAMIL"}
    entrar(cliente)
    cliente.post("/configuracoes", data={**PARAMS_FAMILIA, "cadastro_produto_api": "estruturais"})
    preparar_um(cliente, "1")
    assert "pelo CadastrosEstruturaisAPI" in cliente.get("/importacao/propostas/1").text

    form = {"descricao_reduzida": "ARROZ 5KG", "familia_modo": "nova",
            "familia_nome": "ARROZ", "pesavel": "N", "permite_decimal": "N", "embalagem_sigla": "UN", 
            "fornecedor_cnpj": "67074924000103", "preco": "5,49"}
    r = cliente.post("/importacao/propostas/1/aprovar", data=form)
    assert "Gravado no Consinco como produto 1001" in r.text and "(CadastrosEstruturaisAPI)" in r.text
    assert len(fake_consinco.escritas) == 9  # família, embalagem, divisão, fornecedor, lista, produto, códigos I e B, preço

    r = cliente.get("/importacao/propostas/1")
    assert "Gravado pelo CadastrosEstruturaisAPI" in r.text and "Completar o cadastro" not in r.text
    assert cliente.get("/auditoria").text.count("<td>CadastrosEstruturaisAPI</td>") == 8


def test_ncm_que_nao_existe_no_consinco_mostra_aviso(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["1"] = {"id": 1, "descricao": "ARROZ T1 5KG", "unidadeDeVenda": "UN", "ncmId": "1006.30.21"}
    fake_vf.produtos["2"] = {"id": 2, "descricao": "FEIJAO 1KG", "unidadeDeVenda": "UN", "ncmId": "0713.33.19"}
    fake_vf.produtos["3"] = {"id": 3, "descricao": "SAL 1KG", "unidadeDeVenda": "UN", "ncmId": "2501.00.20"}
    fake_consinco.ncms = {"10063021": "A", "25010020": "I"}
    entrar(cliente)
    preparar_um(cliente, "1\n2\n3")

    assert "O NCM 10063021" not in cliente.get("/importacao/propostas/1").text  # existe: nada a dizer
    html = cliente.get("/importacao/propostas/2").text
    assert "O NCM 07133319 não existe no cadastro de NCM do Consinco" in html and "família nova não é aprovada" in html
    assert "O NCM 25010020 está inativo no Consinco" in cliente.get("/importacao/propostas/3").text
    consultas = {r.url.params.get("CodNcm") for r in fake_consinco.requisicoes if r.url.path.endswith("/Ncm")}
    assert consultas == {"10063021", "07133319", "25010020"}  # só com os dígitos, como o Consinco guarda


def test_ncm_corrigido_na_tela_e_conferido_de_novo(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["2"] = {"id": 2, "descricao": "FEIJAO 1KG", "unidadeDeVenda": "UN", "ncmId": "0713.33.19"}
    fake_consinco.ncms = {"07133399": "A"}
    entrar(cliente)
    preparar_um(cliente, "2")
    form = {"descricao_reduzida": "FEIJAO 1KG", "familia_modo": "nova",
            "familia_nome": "", "pesavel": "N", "permite_decimal": "N", "embalagem_sigla": "UN", 
            "fornecedor_cnpj": "", "ncm": "07133399", "preco": "5,49"}
    r = cliente.post("/importacao/propostas/1/aprovar", data=form)  # recusado por outro motivo (nome vazio)
    assert r.status_code == 422 and "O NCM 07133399" not in r.text and 'value="07133399"' in r.text


def test_ncm_que_nao_existe_impede_aprovar_na_tela(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["2"] = {"id": 2, "descricao": "FEIJAO 1KG", "unidadeDeVenda": "UN", "ncmId": "0713.33.19"}
    fake_vf.vinculos["2"] = [{"fornecedorId": 3, "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["3"] = {"numeroDoDocumento": "67074924000103", "nome": "CAMIL"}
    fake_consinco.ncms = {}
    entrar(cliente)
    cliente.post("/configuracoes", data=PARAMS_FAMILIA)
    preparar_um(cliente, "2")
    form = {"descricao_reduzida": "FEIJAO 1KG", "familia_modo": "nova",
            "familia_nome": "FEIJAO", "pesavel": "N", "permite_decimal": "N", "embalagem_sigla": "UN", 
            "fornecedor_cnpj": "67074924000103", "ncm": "07133319", "preco": "5,49"}
    r = cliente.post("/importacao/propostas/1/aprovar", data=form)
    assert r.status_code == 422 and "Nada foi gravado" in r.text and fake_consinco.escritas == []


def test_procura_familia_pelo_nome(cliente, fake_consinco, monkeypatch):
    monkeypatch.setattr("app.conectores.consinco.TAMANHO_PAGINA", 2)  # força ler várias páginas
    for id_, nome in ((10, "ARROZ TIPO 1 5KG"), (11, "FEIJÃO CARIOCA 1KG"), (12, "ARROZ INTEGRAL 1KG"),
                      (13, "AÇÚCAR REFINADO 5KG"), (14, "arroz parboilizado 5kg")):
        fake_consinco.familias[id_] = {"idFamilia": id_, "nomeFamilia": nome}
    entrar(cliente)

    html = cliente.get("/importacao/familias", params={"q": "arroz 5kg"}).text
    assert "10 — ARROZ TIPO 1 5KG" in html and "14 — arroz parboilizado 5kg" in html
    assert "12 —" not in html and "2 família(s)" in html
    assert 'data-familia="10"' in html
    assert "13 — AÇÚCAR REFINADO 5KG" in cliente.get("/importacao/familias", params={"q": "acucar"}).text  # sem acento
    assert "Nenhuma família" in cliente.get("/importacao/familias", params={"q": "macarrao"}).text
    assert "pelo menos 3 letras" in cliente.get("/importacao/familias", params={"q": "ar"}).text
    assert fake_consinco.escritas == []


def test_procura_familia_mostra_no_maximo_30(cliente, fake_consinco):
    for id_ in range(1, 41):
        fake_consinco.familias[id_] = {"idFamilia": id_, "nomeFamilia": f"BISCOITO {id_:02d}"}
    entrar(cliente)
    html = cliente.get("/importacao/familias", params={"q": "biscoito"}).text
    assert "Mostrando 30 de 40" in html and html.count("data-familia=") == 30


def test_abrir_proposta_migrada_confere_de_novo_no_consinco(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["7681"] = {"id": 7681, "descricao": "PRESTIGIO 33G", "unidadeDeVenda": "UN"}
    fake_consinco.codigos.append({"idProduto": 287, "idFamilia": 270, "codigoAcesso": "7681", "tipoCodigo": "I"})
    entrar(cliente)
    preparar_um(cliente, "7681")
    html = cliente.get("/importacao/propostas/1").text
    assert "produto 287" in html  # migrado: continua
    assert "PRESTIGIO 33G" in html  # e mostra como está no VF, como o item que o C5Facil gravou
    fake_consinco.codigos.clear()  # o código de transição saiu do 287 na tela do Consinco
    html = cliente.get("/importacao/propostas/1").text
    assert "não está mais no Consinco (estava no produto 287, família 270)" in html
    assert 'name="descricao_reduzida"' in html  # voltou a ser uma proposta para aprovar
    assert fake_consinco.escritas == []


def test_proposta_tem_a_busca_de_familia(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["1"] = {"id": 1, "descricao": "ARROZ T1 5KG", "unidadeDeVenda": "UN"}
    entrar(cliente)
    preparar_um(cliente, "1")
    html = cliente.get("/importacao/propostas/1").text
    assert 'id="busca-familia"' in html and "/importacao/familias?q=" in html
    assert '<dialog id="modal-familia"' in html and 'id="abrir-busca-familia"' in html
    assert html.index('<dialog id="modal-familia"') > html.index("</form>", html.index('action="/importacao/propostas/1/aprovar"'))


def test_proposta_tem_o_preco_e_o_nome_da_familia_igual_a_descricao(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["1"] = {"id": 1, "descricao": "ARROZ T1 5KG", "unidadeDeVenda": "UN", "familiaId": 9}
    fake_vf.precos = [{"produtoId": 1, "lojaId": 1, "precoVenda1": 21.9}]
    entrar(cliente)
    preparar_um(cliente, "1")
    html = cliente.get("/importacao/propostas/1").text
    assert 'name="preco" value="21,90"' in html and "R$ 21,90" in html
    assert 'name="familia_nome" value="ARROZ T1 5KG" maxlength="35"' in html
    assert 'name="complemento" value="" maxlength="15"' in html
    assert 'type="checkbox" name="pesavel" value="S"' in html and 'type="checkbox" name="permite_decimal" value="S"' in html
    assert 'name="descricao_completa"' not in html
    assert '<strong id="descricao-previa">ARROZ T1 5KG</strong>' in html


def test_sincronizacao_de_precos_por_lista_de_codigos(cliente, fake_vf, fake_consinco):
    fake_consinco.codigos.append({"idProduto": 11, "idFamilia": 1, "codigoAcesso": "2", "tipoCodigo": "I"})
    fake_consinco.precos[11] = [{"IdProduto": 11, "DescCompleta": "PRODUTO 11", "Embalagem": 1, "PrecoVenda": 5.0}]
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}]
    entrar(cliente)
    assert 'name="codigos"' in cliente.get("/precos").text

    r = cliente.post("/precos", data={"codigos": ""}, follow_redirects=True)
    assert "Cole pelo menos um código" in r.text

    url = cliente.post("/precos", data={"codigos": "2\n404"}, follow_redirects=False).headers["location"]
    for _ in range(50):
        pagina = cliente.get(url).text
        if "Comparando:" not in pagina:
            break
        time.sleep(0.05)
    assert "PRODUTO 11" in pagina and 'name="preco_1" value="5,49"' in pagina
    assert "Não encontrado na origem" in pagina  # o 404

    assert "Última gravação: 1 preço(s) gravado(s)." in gravar_e_esperar(cliente, url, {"marcado": "1", "preco_1": "5,49"})
    [escrita] = fake_consinco.escritas
    assert json.loads(escrita.content)[0]["seqProduto"] == 11

    # Preço inválido: nada vai, e o operador corrige.
    r = cliente.post(url + "/gravar", data={"marcado": "1", "preco_1": "cinco"})
    assert "Nada foi gravado. Corrija o preço" in r.text and len(fake_consinco.escritas) == 1


def gravar_e_esperar(cliente, url, dados) -> str:
    """A gravação dos marcados roda em segundo plano; a tela da comparação mostra o andamento e, no fim, o resultado."""
    r = cliente.post(url + "/gravar", data=dados, follow_redirects=False)
    assert r.status_code == 303
    for _ in range(100):
        pagina = cliente.get(r.headers["location"]).text
        if "Gravando no Consinco" not in pagina:
            return pagina
        time.sleep(0.05)
    raise AssertionError("a gravação não terminou")


def test_gravar_com_mais_de_mil_campos(cliente, fake_vf, fake_consinco):
    """Sincronização de todos os produtos com 633 preços diferentes (18/12/2026): a caixa e o preço de cada linha passam
    de mil campos, o limite padrão do formulário."""
    fake_consinco.codigos.append({"idProduto": 11, "idFamilia": 1, "codigoAcesso": "2", "tipoCodigo": "I"})
    fake_consinco.precos[11] = [{"IdProduto": 11, "DescCompleta": "PRODUTO 11", "Embalagem": 1, "PrecoVenda": 5.0}]
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}]
    entrar(cliente)
    url = cliente.post("/precos", data={"codigos": "2"}, follow_redirects=False).headers["location"]
    for _ in range(50):
        if "Comparando:" not in cliente.get(url).text:
            break
        time.sleep(0.05)
    dados = [("marcado", "1"), ("preco_1", "5,49")] + [(f"preco_{i}", "1,00") for i in range(1000, 2200)]
    r = cliente.post(url + "/gravar", content=urlencode(dados),
                     headers={"Content-Type": "application/x-www-form-urlencoded"}, follow_redirects=False)
    assert r.status_code == 303
    for _ in range(100):
        if "Gravando no Consinco" not in cliente.get(url).text:
            break
        time.sleep(0.05)
    assert len(fake_consinco.escritas) == 1  # só o marcado


def test_sincronizacao_de_precos_de_todos_os_produtos(cliente, fake_vf, fake_consinco):
    for id_produto, codigo, preco in ((11, "2", 5.0), (12, "3", 7.0)):
        fake_consinco.codigos.append({"idProduto": id_produto, "idFamilia": id_produto + 30, "codigoAcesso": codigo,
                                      "tipoCodigo": "I"})
        fake_consinco.precos[id_produto] = [{"IdProduto": id_produto, "DescCompleta": f"PRODUTO {id_produto}",
                                             "Embalagem": 1, "PrecoVenda": preco}]
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}, {"produtoId": 3, "lojaId": 1, "precoVenda1": 7.0}]
    entrar(cliente)
    menu = cliente.get("/").text
    assert 'href="/precos/sincronizacao">Sincronização de preços</a>' in menu
    assert 'href="/precos">Sincronização manual</a>' in menu
    assert "Sincronização manual" in cliente.get("/precos").text
    assert "Sincronizar todos os produtos" in cliente.get("/precos/sincronizacao").text

    url = cliente.post("/precos/sincronizacao", follow_redirects=False).headers["location"]
    for _ in range(50):
        pagina = cliente.get(url).text
        if "A página atualiza sozinha" not in pagina:
            break
        time.sleep(0.05)
    assert "Sincronização 1" in pagina and "1 com preço diferente, 1 com preço igual." in pagina
    assert "Aguardando revisão (1)" in pagina and "Preço igual (1)" in pagina
    so_diferentes = cliente.get(url + "?situacao=pendente").text
    assert "PRODUTO 11" in so_diferentes and "PRODUTO 12" not in so_diferentes
    assert 'id="marcar-todos"' in so_diferentes
    # Uma coluna "Código VF" só, e o produto e a família do Consinco em colunas próprias (18/12/2026).
    assert so_diferentes.count("<th>Código VF") == 1 and "Código digitado" not in so_diferentes
    assert "<th>Produto no Consinco" in so_diferentes and "<th>Família no Consinco" in so_diferentes
    assert "<td>2</td>\n        <td>PRODUTO 11</td>\n        <td>11</td>\n        <td>41</td>" in so_diferentes
    assert "Sincronização 1" in cliente.get("/precos/sincronizacao").text  # sincronizações anteriores
    assert "Sincronização 1" not in cliente.get("/precos").text  # a manual lista só as dela

    pagina = gravar_e_esperar(cliente, url, {"marcado": "1", "preco_1": "5,49", "situacao": "pendente"})
    assert "Última gravação: 1 preço(s) gravado(s)." in pagina and "PRODUTO 12" not in pagina  # volta ao filtro
    [escrita] = fake_consinco.escritas
    assert json.loads(escrita.content)[0]["seqProduto"] == 11


def test_proposta_mostra_a_natureza_da_receita_e_cobra_ao_aprovar(cliente, fake_vf, fake_consinco):
    fake_vf.produtos["1"] = {"id": 1, "descricao": "CERV EISENBAHN PIL 355ML LN", "unidadeDeVenda": "UN",
                             "ncmId": "22030000", "naturezaDeImpostoFederalId": 918,
                             "itensImpostosFederais": [{"id": "08"}, {"id": "09"}]}
    fake_vf.vinculos["1"] = [{"fornecedorId": 3, "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["3"] = {"numeroDoDocumento": "67074924000103", "nome": "CAMIL"}
    for id_, tipo in (("08", "PIS"), ("09", "COFINS")):
        fake_vf.impostos[id_] = {"id": id_, "tipoImposto": tipo, "impostoFederalGeral": {"cstEntrada": "70", "cstSaida": "06"}}
    entrar(cliente)
    cliente.post("/configuracoes", data=PARAMS_FAMILIA)
    preparar_um(cliente, "1")

    html = cliente.get("/importacao/propostas/1").text
    assert '<optgroup label="4.3.13 · Produtos Sujeitos à Alíquota Zero' in html
    assert 'value="530" title="Receita decorrente' in html and "selected>918 · Receita decorrente" in html

    form = {"descricao_reduzida": "CERV EISENBAHN", "familia_modo": "nova", "familia_nome": "CERV EISENBAHN PIL 355ML",
            "embalagem_sigla": "UN", "fornecedor_cnpj": "67074924000103", "ncm": "22030000", "cst_pis_entrada": "70",
            "cst_pis_saida": "06", "cst_cofins_entrada": "70", "cst_cofins_saida": "06", "preco": "7,99"}
    r = cliente.post("/importacao/propostas/1/aprovar", data={**form, "natureza_receita": ""})
    assert r.status_code == 422 and "O CST de saída 06 pede a natureza da receita" in r.text
    assert fake_consinco.escritas == []

    r = cliente.post("/importacao/propostas/1/aprovar", data={**form, "natureza_receita": "530"})
    assert "Natureza da receita: 918." in r.text


def test_datas_das_telas_vem_no_fuso_do_host(monkeypatch):
    """O banco grava em UTC; as telas mostram no fuso do servidor, que é o do host (docker-compose.yml)."""
    import time
    from datetime import datetime, timezone

    from app.web.base import templates

    monkeypatch.setenv("TZ", "America/Fortaleza")
    time.tzset()
    try:
        data_hora = templates.env.filters["data_hora"]
        assert data_hora(datetime(2026, 12, 3, 22, 15, tzinfo=timezone.utc)) == "03/12/2026 19:15"
        assert data_hora(datetime(2026, 12, 4, 1, 5, 9), "%d/%m/%Y %H:%M:%S") == "03/12/2026 22:05:09"  # SQLite: sem fuso
        assert data_hora(None) == "—"
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
