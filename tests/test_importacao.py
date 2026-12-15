import json

import httpx
import pytest
from sqlalchemy import select

from app import models as m
from app.fontes.varejofacil import FonteVarejoFacil
from app.importacao import servico
from app.parametros import carregar
from tests.conftest import FORNECEDOR_NESTLE_VF, PARAMS_FAMILIA, configurar


def produto_vf(fake_vf, id_, descricao, **extra):
    fake_vf.produtos[str(id_)] = {"id": id_, "descricao": descricao, "descricaoReduzida": descricao[:20],
                                  "unidadeDeVenda": "UN", "ncmId": "1006.30.21", **extra}
    fake_vf.vinculos[str(id_)] = [{"fornecedorId": 3, "produtoId": id_, "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["3"] = {"id": 3, "nome": "CAMIL", "numeroDoDocumento": "67.074.924/0001-03"}


def campos_basicos(**extra):
    return {"descricao_reduzida": "ARROZ T1 5KG", "eans": "7896006716112",
            "familia_modo": "nova", "familia_nome": "ARROZ T1", "pesavel": "N", "permite_decimal": "N",
            "ncm": "10063021", "cest": "", "origem": "0", "id_marca": "1", "embalagem_sigla": "UN", "fornecedor_cnpj": "67074924000103",
            "preco": "5,49", **extra}


def test_ler_chaves_aceita_colagem_de_planilha():
    assert servico.ler_chaves("123\n\n 456\t ARROZ\n123\n789;x\n") == ["123", "456", "789"]


async def test_payload_familia_nova_usa_tributacao_999_e_codigo_de_transicao(s):
    await configurar(s, **PARAMS_FAMILIA)
    payload = servico.montar_payload("123", campos_basicos(), await carregar(s))
    assert payload["codigos"][0] == {"TipoCodigo": "I", "CodigoAcesso": "123", "QtdEmbalagem": 1, "IndUtilVenda": "N"}
    assert payload["codigos"][1]["TipoCodigo"] == "E"
    divisao = payload["dadosFamilia"]["divisoes"][0]
    assert divisao["numeroTributacao"] == 999 and divisao["numeroDivisao"] == 1 and divisao["idComprador"] == 7
    assert payload["dadosFamilia"]["fornecedores"] == [{"cnpj": "67074924000103", "fornecedorPrincipal": "S"}]
    assert payload["descricaoCompleta"] == "ARROZ T1"  # nome da família + complemento, como o Consinco monta
    assert "seqFamilia" not in payload


async def test_payload_familia_existente(s):
    payload = servico.montar_payload("123", campos_basicos(familia_modo="existente", seq_familia="55"), await carregar(s))
    assert payload["seqFamilia"] == 55 and "dadosFamilia" not in payload


async def test_payload_explica_o_que_falta(s):
    await configurar(s, divisao_padrao="")
    with pytest.raises(servico.ErroValidacao) as e:
        servico.montar_payload("123", campos_basicos(fornecedor_cnpj="123", eans="78A", id_marca=""), await carregar(s))
    assert "divisão" in e.value.erros["familia_modo"] and "Configurações" in e.value.erros["familia_modo"]
    assert "fornecedor_cnpj" in e.value.erros and "eans" in e.value.erros
    assert "marca_padrao" in e.value.erros["familia_modo"] and "SEM MARCA" in e.value.erros["familia_modo"]


async def test_descricao_reduzida_tem_no_maximo_24_caracteres(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    # Sem descrição reduzida no VF, a proposta usa a completa cortada em 24.
    produto_vf(fake_vf, 1, "CHOCOLATE NESTLE PRESTIGIO MORANGO 33G", descricaoReduzida="")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    campos = await servico.montar_campos(s, proposta, FonteVarejoFacil(vf), sessao_consinco)
    assert campos["descricao_reduzida"] == "CHOCOLATE NESTLE PRESTIG"

    with pytest.raises(servico.ErroValidacao) as e:
        servico.montar_payload("1", campos_basicos(descricao_reduzida="CHOCOLATE NESTLE PRESTIGIO"), await carregar(s))
    assert "tem 26 caracteres" in e.value.erros["descricao_reduzida"] and "no máximo 24" in e.value.erros["descricao_reduzida"]
    payload = servico.montar_payload("1", campos_basicos(descricao_reduzida="CHOCOLATE NESTLE PRESTIG"), await carregar(s))
    assert payload["descricaoReduzida"] == "CHOCOLATE NESTLE PRESTIG"


async def test_complemento_vai_no_produto_com_ate_15_caracteres(s):
    params = await carregar(s)
    assert "complemento" not in servico.montar_payload("1", campos_basicos(), params)  # vazio não vai
    assert "complemento" not in servico.montar_payload("1", campos_basicos(complemento="  "), params)
    payload = servico.montar_payload("1", campos_basicos(complemento="Pct c/ 10"), params)
    assert payload["complemento"] == "PCT C/ 10" and "complemento" not in payload["dadosFamilia"]
    assert servico.montar_payload("1", campos_basicos(familia_modo="existente", seq_familia="55",
                                                      complemento="LATA"), params)["complemento"] == "LATA"
    with pytest.raises(servico.ErroValidacao) as e:
        servico.montar_payload("1", campos_basicos(complemento="EMBALAGEM ECONOMICA"), params)
    assert "tem 19 caracteres" in e.value.erros["complemento"] and "no máximo 15" in e.value.erros["complemento"]


async def test_nome_da_familia_tem_no_maximo_35_caracteres(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    # O nome da família nova vem da descrição completa, cortada em 35; e o limite vale também no SMProdutos.
    produto_vf(fake_vf, 1, "AZEITE EXTRA VIRGEM GALLO GARRAFA 500ML")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    campos = await servico.montar_campos(s, proposta, FonteVarejoFacil(vf), sessao_consinco)
    assert campos["familia_nome"] == "AZEITE EXTRA VIRGEM GALLO GARRAFA 5"
    assert "descricao_completa" not in campos and campos["complemento"] == ""

    with pytest.raises(servico.ErroValidacao) as e:
        await servico.aprovar_e_gravar(s, proposta, campos_basicos(familia_nome="AZEITE EXTRA VIRGEM GALLO GARRAFA 500ML"),
                                       sessao_consinco, "varejofacil")
    assert "tem 39 caracteres" in e.value.erros["familia_nome"] and "no máximo 35" in e.value.erros["familia_nome"]
    assert fake_consinco.escritas == []
    # Família existente: o nome da família nova não importa.
    servico.montar_payload("1", campos_basicos(familia_modo="existente", seq_familia="55", familia_nome="X" * 40),
                           await carregar(s))


def test_descricao_completa_e_o_nome_da_familia_mais_o_complemento():
    assert servico.descricao_completa("Arroz T1", "pct 5kg") == "ARROZ T1 PCT 5KG"
    assert servico.descricao_completa("ARROZ T1", "  ") == "ARROZ T1"
    assert servico.descricao_completa("A" * 35, "B" * 15) == "A" * 35 + " " + "B" * 14  # até 50


async def test_familia_existente_le_o_nome_no_consinco_para_a_descricao(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "OLEO")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(familia_modo="existente", seq_familia="55",
                                                               complemento="900ml"), sessao_consinco, "varejofacil")
    enviado = json.loads(fake_consinco.escritas[0].content)
    assert enviado["descricaoCompleta"] == "OLEO DE SOJA 900ML" and enviado["seqFamilia"] == 55


async def test_familia_existente_que_nao_existe_no_consinco(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "OLEO")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    with pytest.raises(servico.ErroValidacao) as e:
        await servico.aprovar_e_gravar(s, proposta, campos_basicos(familia_modo="existente", seq_familia="999"),
                                       sessao_consinco, "varejofacil")
    assert "A família 999 não existe no Consinco" in e.value.erros["seq_familia"]
    assert fake_consinco.escritas == []


def imposto_vf(id_, tipo, entrada, saida, **extra):
    """Como no Postman de 20/11/2026: só a tabela Geral vem preenchida (aqui com um presumido a mais, para o teste)."""
    return {"id": id_, "descricao": f"{tipo} NORMAL", "retencao": 0.0, "observacao": "0", "tipoImposto": tipo,
            "impostoFederalGeral": {"id": 3, "cstEntrada": entrada, "cstSaida": saida, "aliquotaEntrada": 7.6,
                                    "aliquotaSaida": 7.6, "cstEntradaPresumido": "70", "cstSaidaPresumido": "04"},
            "impostoFederalAtacado": {"id": 3}, "impostoFederalVarejo": {"id": 3}, "impostoFederalSimples": {"id": 3},
            **extra}


async def test_cst_de_pis_e_cofins_vem_do_imposto_federal_do_vf(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "AZEITE", itensImpostosFederais=[{"id": "03"}, {"id": "16"}, {"id": "99"}])
    fake_vf.impostos["03"] = imposto_vf("03", "PIS", "50", "01")
    fake_vf.impostos["16"] = imposto_vf("16", "COFINS", "50", "01")
    fake_vf.impostos["99"] = {"id": "99", "tipoImposto": "IRPJ"}
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    campos = await servico.montar_campos(s, proposta, FonteVarejoFacil(vf), sessao_consinco)
    assert {k: campos[k] for k in servico.CSTS_PIS_COFINS} == {
        "cst_pis_entrada": "50", "cst_pis_saida": "01", "cst_cofins_entrada": "50", "cst_cofins_saida": "01"}

    await servico.aprovar_e_gravar(s, proposta, {**campos_basicos(), **{k: campos[k] for k in servico.CSTS_PIS_COFINS}},
                                   sessao_consinco, "varejofacil")
    familia = json.loads(fake_consinco.escritas[0].content)["dadosFamilia"]
    assert {k: familia[k] for k in ("cstPISEntrada", "cstPISSaida", "cstCOFINSEntrada", "cstCOFINSSaida")} == {
        "cstPISEntrada": "50", "cstPISSaida": "01", "cstCOFINSEntrada": "50", "cstCOFINSSaida": "01"}

    # Outro regime em Configurações: muda o campo lido no VF.
    await configurar(s, pis_cofins_regime_vf="Presumido")
    item = servico.item_de(proposta.dados_fonte)
    assert servico.csts_da_fonte(item, await carregar(s))["cst_pis_entrada"] == "70"


async def test_cst_de_pis_e_cofins_invalido_ou_vazio(s):
    params = await carregar(s)
    with pytest.raises(servico.ErroValidacao) as e:
        servico.montar_payload("1", campos_basicos(cst_pis_saida="1"), {**params, **PARAMS_FAMILIA})
    assert "2 números" in e.value.erros["cst_pis_saida"]
    payload = servico.montar_payload("1", campos_basicos(), {**params, **PARAMS_FAMILIA})
    assert not any(k.startswith("cst") and k != "cestCodigo" for k in payload["dadosFamilia"])  # vazio: não vai


def test_mensagem_do_consinco_traz_produto_e_familia():
    assert servico.no_consinco(16, 102) == "produto 16, família 102"
    assert servico.no_consinco(16) == "produto 16"
    assert servico.no_consinco(None) == "produto (número não informado)"


async def test_ja_cadastrado_mostra_a_familia(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    fake_consinco.codigos.append({"idProduto": 16, "idFamilia": 102, "codigoAcesso": "122", "tipoCodigo": "I"})
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["122"]))["122"]
    assert proposta.situacao == m.JA_CADASTRADO
    assert proposta.mensagem == "Já existe no Consinco como produto 16, família 102."


async def test_payload_igual_ao_post_que_funcionou_no_postman(s):
    """Corpo do POST /api/v4/produtos/produto que o Consinco aceitou (201) no teste de 01/11/2026."""
    await configurar(s, categoria_padrao="1358")
    campos = {"descricao_reduzida": "PRESTIGIO MORANGO/CH",
              "eans": "7891000364918", "familia_modo": "nova", "familia_nome": "PRESTIGIO MORANGO/CHOCOLATE 33G",
              "pesavel": "N", "permite_decimal": "N", "ncm": "18063110", "cest": "1700200", "origem": "0", "id_marca": "1",
              "embalagem_sigla": "UN", "embalagem_compra_sigla": "CX", "embalagem_compra_qtd": "30",
              "fornecedor_cnpj": "68306674048783"}
    payload = servico.montar_payload("7681", campos, await carregar(s))
    assert payload["dadosFamilia"] == {
        "familia": "PRESTIGIO MORANGO/CHOCOLATE 33G", "idMarca": 1, "pesavel": "N", "permiteDecimal": "N",
        "permiteMultiplicacao": "N", "IndicadorVasilhame": "N", "codigoNBMSH": "18063110", "cestCodigo": "1700200",
        "embalagem": [{"QtdEmbalagem": 1, "SiglaEmbalagem": "UN", "Status": "A", "QtdUnitEmbalagem": 1},
                      {"QtdEmbalagem": 30, "SiglaEmbalagem": "CX", "Status": "A", "QtdUnitEmbalagem": 30}],
        "fornecedores": [{"cnpj": "68306674048783", "fornecedorPrincipal": "S"}],
        "divisoes": [{"numeroDivisao": 1, "embalagemCompraPadrao": 30, "idComprador": 1, "numeroTributacao": 999,
                      "finalidadeFamilia": "R", "formaAbastecimento": "L", "idCategoria": 1358}],
    }
    assert sorted(payload["codigos"], key=lambda c: c["TipoCodigo"]) == [
        {"TipoCodigo": "E", "CodigoAcesso": "7891000364918", "QtdEmbalagem": 1, "IndUtilVenda": "S"},
        {"TipoCodigo": "I", "CodigoAcesso": "7681", "QtdEmbalagem": 1, "IndUtilVenda": "N"},
    ]



async def test_sem_codigo_de_barras_o_codigo_interno_vende_no_caixa(s):
    payload = servico.montar_payload("25630", campos_basicos(eans=""), await carregar(s))
    assert payload["codigos"] == [
        {"TipoCodigo": "I", "CodigoAcesso": "25630", "QtdEmbalagem": 1, "IndUtilVenda": "N"},
        {"TipoCodigo": "B", "CodigoAcesso": "25630", "QtdEmbalagem": 1, "IndUtilVenda": "S"},
    ]
    await configurar(s, codigo_interno_tipo="E")
    assert servico.montar_payload("25630", campos_basicos(eans=""), await carregar(s))["codigos"][1]["TipoCodigo"] == "E"
    await configurar(s, codigo_interno_tipo="")
    with pytest.raises(servico.ErroValidacao) as e:
        servico.montar_payload("25630", campos_basicos(eans=""), await carregar(s))
    assert "codigo_interno_tipo" in e.value.erros["eans"]


async def test_com_codigo_de_barras_todos_vendem_e_o_interno_nao_vai(s):
    payload = servico.montar_payload("7681", campos_basicos(eans="7891000364918\n7891000364925"), await carregar(s))
    assert [(c["TipoCodigo"], c["CodigoAcesso"], c["IndUtilVenda"]) for c in payload["codigos"]] == [
        ("I", "7681", "N"), ("E", "7891000364918", "S"), ("E", "7891000364925", "S")]

async def test_codigo_no_fornecedor_vai_como_tipo_f_na_embalagem_de_compra(s):
    params = await carregar(s)
    payload = servico.montar_payload("7681", campos_basicos(codigo_fornecedor=" 12520233 ", embalagem_compra_sigla="CX",
                                                            embalagem_compra_qtd="30"), params)
    assert payload["codigos"][-1] == {"TipoCodigo": "F", "CodigoAcesso": "12520233", "QtdEmbalagem": 30,
                                      "IndUtilVenda": "N", "CNPJFornecedor": "67074924000103"}
    sem_compra = servico.montar_payload("7681", campos_basicos(codigo_fornecedor="12520233"), params)
    assert sem_compra["codigos"][-1]["QtdEmbalagem"] == 1  # sem embalagem de compra, a de venda
    assert "F" not in [c["TipoCodigo"] for c in servico.montar_payload("7681", campos_basicos(), params)["codigos"]]
    # Na família existente (e no membro de um grupo, 10/12/2026) também vai; a embalagem é lida na família ao aprovar.
    existente = servico.montar_payload("7681", campos_basicos(codigo_fornecedor="12520233", familia_modo="existente",
                                                              seq_familia="55"), params)
    assert existente["codigos"][-1] == {"TipoCodigo": "F", "CodigoAcesso": "12520233", "QtdEmbalagem": 1,
                                        "IndUtilVenda": "N", "CNPJFornecedor": "67074924000103"}
    with pytest.raises(servico.ErroValidacao) as e:
        servico.montar_payload("7681", campos_basicos(codigo_fornecedor="12520233", familia_modo="existente",
                                                      seq_familia="55", fornecedor_cnpj=""), params)
    assert "CNPJ" in e.value.erros["codigo_fornecedor"]


async def test_codigo_no_fornecedor_so_com_cnpj_e_ate_60_caracteres(s):
    params = await carregar(s)
    with pytest.raises(servico.ErroValidacao) as e:
        servico.montar_payload("1", campos_basicos(codigo_fornecedor="ABC", fornecedor_cnpj="123.456.789-09"), params)
    assert "CPF" in e.value.erros["codigo_fornecedor"]
    with pytest.raises(servico.ErroValidacao) as e:
        servico.montar_payload("1", campos_basicos(codigo_fornecedor="X" * 61), params)
    assert "60" in e.value.erros["codigo_fornecedor"]
    servico.montar_payload("1", campos_basicos(codigo_fornecedor="", fornecedor_cnpj="123.456.789-09"), params)


async def test_codigo_no_fornecedor_vem_da_referencia_do_principal(s, fabrica, vf, fake_vf, sessao_consinco):
    produto_vf(fake_vf, 1, "CHOCOLATE", unidadeDeCompra="CX", itensEmbalagem=30.0)
    fake_vf.vinculos["1"] = [
        {"fornecedorId": 9, "referencia": "999", "unidade": "CX", "quantidade": 30.0, "nivel": "SECUNDARIO"},
        {"fornecedorId": 3, "referencia": "4403", "unidade": "UN", "quantidade": 1.0, "nivel": "PRINCIPAL"},
        {"fornecedorId": 3, "referencia": "12520233", "unidade": "CX", "quantidade": 30.0, "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["9"] = {"id": 9, "nome": "OUTRO", "numeroDoDocumento": "11.222.333/0001-81"}
    produto_vf(fake_vf, 2, "ALFACE")
    fake_vf.vinculos["2"] = [{"fornecedorId": 5, "referencia": "77", "quantidade": 1.0, "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["5"] = {"id": 5, "nome": "JOSE DA HORTA", "numeroDoDocumento": "123.456.789-09"}
    propostas = await preparar(s, fabrica, vf, sessao_consinco, ["1", "2"])
    fonte = FonteVarejoFacil(vf)

    campos = await servico.montar_campos(s, propostas["1"], fonte, sessao_consinco)
    assert campos["codigo_fornecedor"] == "12520233"  # a referência da embalagem de compra (CX 30)
    assert propostas["1"].dados_fonte["detalhes"]["referencia no fornecedor"] == "12520233"
    # Fornecedor com CPF: o código F só vale para CNPJ.
    assert (await servico.montar_campos(s, propostas["2"], fonte, sessao_consinco))["codigo_fornecedor"] == ""

    # Proposta preparada antes de 30/11/2026: a referência só está nos detalhes.
    antiga = {k: v for k, v in propostas["1"].dados_fonte.items() if k != "codigo_fornecedor"}
    propostas["1"].dados_fonte = {**antiga, "detalhes": {"referencia no fornecedor": "555"}}
    assert (await servico.montar_campos(s, propostas["1"], fonte, sessao_consinco))["codigo_fornecedor"] == "555"


def codigos_f_enviados(fake_consinco) -> list[dict]:
    return [json.loads(r.content) for r in fake_consinco.escritas if r.url.path.endswith("produto-codigo")]


async def test_codigo_no_fornecedor_vai_depois_do_produto_pelo_produto_codigo(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    campos = campos_basicos(codigo_fornecedor="12520233", embalagem_compra_sigla="CX", embalagem_compra_qtd="12")
    await servico.aprovar_e_gravar(s, proposta, campos, sessao_consinco, "varejofacil")

    # O SMProdutos grava a raiz do CNPJ com o zero da frente e a tela não acha o fornecedor: o F não vai no POST dele.
    produto = json.loads(fake_consinco.escritas[0].content)
    assert [c["TipoCodigo"] for c in produto["codigos"]] == ["I", "E"]
    seq_familia = proposta.aprovada["seq_familia"]
    assert codigos_f_enviados(fake_consinco) == [{
        "idProduto": proposta.id_consinco, "idFamilia": seq_familia, "codigoAcesso": "12520233", "tipoCodigo": "F",
        "qtdPorEmbalagem": 12, "indUtilVenda": "N", "cgcFornecedor": "67074924"}]
    # Depois dos ajustes da família e antes do preço.
    assert [r.url.path.rsplit("/", 1)[-1] for r in fake_consinco.escritas] == [
        "produto", "divisao", "Familia", "lista-venda", "produto-codigo", "inclusao-preco-simples"]
    assert proposta.situacao == m.GRAVADO and not servico.ajustes_pendentes(proposta)
    assert "Código no fornecedor: 12520233." in proposta.mensagem
    assert "F" not in [c["TipoCodigo"] for c in proposta.aprovada["payload"]["codigos"]]
    registro = (await s.execute(select(m.Auditoria).where(m.Auditoria.rota.like("%produto-codigo")))).scalar_one()
    assert registro.metodo_cadastro == "smprodutos" and registro.referencia == "varejofacil:1"


async def test_codigo_no_fornecedor_sem_resposta_e_conferido_antes_de_repetir(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.uma_vez["Produto/produto-codigo"] = httpx.ReadTimeout("lento")
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(codigo_fornecedor="12520233"), sessao_consinco,
                                   "varejofacil")
    assert proposta.situacao == m.GRAVADO
    assert servico.ajustes_pendentes(proposta) == {"Código no fornecedor": "12520233"}
    assert "Mas falta gravar: Código no fornecedor (" in proposta.mensagem
    assert "Preço de venda:" in proposta.mensagem  # o preço não espera pelo código

    # Na verdade tinha gravado (o Consinco devolve a raiz sem o zero da frente): a nova tentativa não envia de novo.
    fake_consinco.codigos.append({"idProduto": proposta.id_consinco, "idFamilia": proposta.aprovada["seq_familia"],
                                  "codigoAcesso": "12520233", "tipoCodigo": "F", "cgcFornecedor": "67074924"})
    await servico.completar(s, proposta, sessao_consinco, "varejofacil")
    assert not servico.ajustes_pendentes(proposta) and len(codigos_f_enviados(fake_consinco)) == 1
    assert "Código no fornecedor: 12520233." in proposta.mensagem


async def test_codigo_no_fornecedor_que_ja_e_de_outro_produto_nao_e_enviado(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.codigos += [
        {"idProduto": 77, "idFamilia": 8, "codigoAcesso": "12520233", "tipoCodigo": "F", "cgcFornecedor": "67074924"},
        # O mesmo código em outro fornecedor é de outro produto e não atrapalha.
        {"idProduto": 78, "idFamilia": 9, "codigoAcesso": "12520233", "tipoCodigo": "F", "cgcFornecedor": "9876543"}]
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(codigo_fornecedor="12520233"), sessao_consinco,
                                   "varejofacil")
    assert proposta.situacao == m.GRAVADO and not codigos_f_enviados(fake_consinco)
    assert servico.ajustes_pendentes(proposta) == {"Código no fornecedor": "12520233"}
    assert "o código 12520233 (F) já é do produto 77 no Consinco" in proposta.mensagem


async def test_sem_categoria_configurada_nao_envia_categoria(s):
    payload = servico.montar_payload("123", campos_basicos(), await carregar(s))
    assert "idCategoria" not in payload["dadosFamilia"]["divisoes"][0]
    assert payload["dadosFamilia"]["idMarca"] == 1
    assert len(payload["dadosFamilia"]["embalagem"]) == 1


async def test_le_do_vf_fornecedor_ean_e_embalagem_de_compra(vf, fake_vf):
    """Formatos reais do produto 7681 do VF (Postman)."""
    produto_vf(fake_vf, 7681, "PRESTIGIO MORANGO/CHOCOLATE 33G", unidadeDeCompra="CX", itensEmbalagem=30.000)
    fake_vf.codigos["7681"] = [{"id": "07891000364918", "tipo": "EAN", "fator": 1.000},
                               {"id": "17891000364915", "tipo": "EAN", "fator": 30.000}]
    fake_vf.vinculos["7681"] = [{"fornecedorId": 9, "nivel": "SECUNDARIO"},
                                {"fornecedorId": 246, "referencia": "12520233", "nivel": "PRINCIPAL"}]
    fake_vf.fornecedores["246"] = FORNECEDOR_NESTLE_VF

    item = await FonteVarejoFacil(vf).ler_item("7681")

    assert item.eans == ["7891000364918"]  # sem o zero à esquerda
    assert item.outros_codigos == ["17891000364915 (embalagem com 30)"]
    assert (item.unidade_compra, item.qtd_compra) == ("CX", 30)
    assert item.fornecedor_cnpj == "68306674048783" and item.fornecedor_nome == "NESTLE BRASIL LTDA (GAROTO)"
    assert item.fornecedor_dados["cidade"] == "AQUIRAZ" and item.fornecedor_dados["inscricao_estadual"] == "000000000"
    assert item.detalhes["referencia no fornecedor"] == "12520233"



async def test_todos_os_codigos_auxiliares_da_unidade_viram_codigo_de_venda(vf, fake_vf):
    produto_vf(fake_vf, 1, "BALA")
    fake_vf.codigos["1"] = [{"id": "07891000364918", "tipo": "EAN", "fator": 1.0},
                            {"id": "78912345", "tipo": "EAN", "fator": 1.0},
                            {"id": "2001", "tipo": "LITERAL", "fator": 1.0},
                            {"id": "AB12", "tipo": "LITERAL", "fator": 1.0},
                            {"id": "17891000364915", "tipo": "EAN", "fator": 30.0}]
    item = await FonteVarejoFacil(vf).ler_item("1")
    assert item.eans == ["7891000364918", "78912345", "2001"]
    assert item.outros_codigos == ["AB12 (tem letras)", "17891000364915 (embalagem com 30)"]

async def test_campos_trazem_a_embalagem_de_compra_sem_origem_nem_marca(s, fabrica, vf, fake_vf, sessao_consinco):
    produto_vf(fake_vf, 1, "CHOCOLATE", unidadeDeCompra="CX", itensEmbalagem=30.0, marcaId=7)
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    campos = await servico.montar_campos(s, proposta, FonteVarejoFacil(vf), sessao_consinco)
    assert "id_marca" not in campos and "origem" not in campos  # não estão na tela: valem os parâmetros
    assert (campos["embalagem_compra_sigla"], campos["embalagem_compra_qtd"]) == ("CX", "30")


async def test_origem_e_marca_sao_sempre_os_parametros(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "AZEITE", tabelaA="IMPORTACAO_DIRETA", marcaId=7)  # o tabelaA e a marca do VF não são usados
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    # Mesmo que o formulário mande outra coisa, valem origem_padrao (0) e marca_padrao (1).
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(origem="5", id_marca="7"), sessao_consinco, "varejofacil")
    produto, origem = (json.loads(r.content) for r in fake_consinco.escritas[:2])
    assert produto["dadosFamilia"]["idMarca"] == 1
    assert origem == [{"op": "replace", "path": "/codOrigemTrib", "value": "0"}]
    assert proposta.aprovada["campos"]["origem"] == "0" and proposta.aprovada["campos"]["id_marca"] == "1"


async def test_payload_exige_origem_valida(s):
    with pytest.raises(servico.ErroValidacao) as e:
        servico.montar_payload("123", campos_basicos(origem="9"), await carregar(s))
    assert set(e.value.erros) == {"familia_modo"} and "origem_padrao" in e.value.erros["familia_modo"]
    assert "origem" not in json.dumps(servico.montar_payload("123", campos_basicos(), await carregar(s))).lower()


async def test_origem_que_falha_fica_pendente_e_e_conferida_antes_de_repetir(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **{**PARAMS_FAMILIA, "origem_padrao": "1"})
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]

    fake_consinco.resposta_patch = httpx.ReadTimeout("lento")
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO and servico.ajustes_pendentes(proposta) == {"Origem da mercadoria": "1"}
    assert "Mas falta gravar: Origem da mercadoria" in proposta.mensagem
    assert "IPI conforme NCM: N." in proposta.mensagem and len(fake_consinco.escritas) == 5  # produto, origem, IPI, lista, preço

    # Na verdade tinha gravado: a nova tentativa confere e não envia de novo.
    fake_consinco.resposta_patch = None
    fake_consinco.familias[proposta.aprovada["seq_familia"]]["familiaDivisao"][0]["codOrigemTrib"] = "1"
    await servico.completar_familia(s, proposta, sessao_consinco, "varejofacil")
    assert not servico.ajustes_pendentes(proposta) and len(fake_consinco.escritas) == 5



async def test_ipi_conforme_ncm_que_falha_e_conferido_antes_de_repetir(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]

    fake_consinco.resposta_patch_familia = httpx.Response(400, json={"message": "Campo inválido"})
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert servico.ajustes_pendentes(proposta) == {"IPI conforme NCM": "N"}
    assert "falta gravar: IPI conforme NCM (" in proposta.mensagem and "Campo inválido" in proposta.mensagem

    fake_consinco.resposta_patch_familia = None
    await servico.completar_familia(s, proposta, sessao_consinco, "varejofacil")
    assert not servico.ajustes_pendentes(proposta)
    assert [e.method for e in fake_consinco.escritas] == ["POST", "PATCH", "PATCH", "POST", "POST", "PATCH"]  # só o IPI de novo
    assert fake_consinco.familias[proposta.aprovada["seq_familia"]]["atualizNcmIpi"] == "N"


async def test_proposta_antiga_com_familia_dentro_da_origem(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.resposta_patch = httpx.ReadTimeout("lento")
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    # Como ficava gravado antes do IPI: sem seq_familia no topo e sem ipi_ncm.
    aprovada = {k: v for k, v in proposta.aprovada.items() if k not in ("seq_familia", "ipi_ncm")}
    aprovada["origem"] = {**aprovada["origem"], "seq_familia": proposta.aprovada["seq_familia"]}
    proposta.aprovada = aprovada
    await s.commit()

    fake_consinco.resposta_patch = None
    await servico.completar_familia(s, proposta, sessao_consinco, "varejofacil")
    assert not servico.ajustes_pendentes(proposta) and "Origem da mercadoria: 0." in proposta.mensagem


async def test_lista_de_venda_sem_resposta_e_conferida_antes_de_repetir(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]

    fake_consinco.resposta_lista = httpx.ReadTimeout("lento")
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert servico.ajustes_pendentes(proposta) == {"Lista de venda": "1"}

    # Na verdade tinha gravado: só aparece no GET com Expand=listaVenda, e a nova tentativa não envia de novo.
    fake_consinco.resposta_lista = None
    seq = proposta.aprovada["seq_familia"]
    fake_consinco.familias[seq]["listaVenda"] = [{"idFamilia": seq, "idLista": 1, "status": "A"}]
    await servico.completar_familia(s, proposta, sessao_consinco, "varejofacil")
    assert not servico.ajustes_pendentes(proposta) and len(fake_consinco.escritas) == 5


async def test_lista_de_venda_com_outro_status_nao_reenvia(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.resposta_lista = httpx.ReadTimeout("lento")
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")

    # A lista ficou ligada com o Mix desmarcado (I): um 2º POST seria recusado, e não há rota para trocar o status.
    fake_consinco.resposta_lista = None
    seq = proposta.aprovada["seq_familia"]
    fake_consinco.familias[seq]["listaVenda"] = [{"idFamilia": seq, "idLista": 1, "status": "I"}]
    await servico.completar_familia(s, proposta, sessao_consinco, "varejofacil")
    assert servico.ajustes_pendentes(proposta) == {"Lista de venda": "1"} and len(fake_consinco.escritas) == 5
    assert "lista 1 com status I" in proposta.mensagem and "troque o Mix" in proposta.mensagem


async def test_lista_de_venda_repetida_e_recusada_pelo_consinco(sessao_consinco, fake_consinco):
    fake_consinco.familias[7] = {"idFamilia": 7, "listaVenda": [{"idFamilia": 7, "idLista": 1, "status": "A"}]}
    with pytest.raises(servico.ErroConector) as e:
        await sessao_consinco.incluir_lista_venda({"idFamilia": 7, "idLista": 1, "status": "A"}, referencia="t")
    assert "Existe família com lista venda relacionada" in e.value.mensagem


async def test_ipi_conforme_ncm_vazio_nao_altera_a_familia(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA, familia_ipi_conforme_ncm="")
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert not servico.ajustes_pendentes(proposta) and "IPI" not in proposta.mensagem
    assert [e.method for e in fake_consinco.escritas] == ["POST", "PATCH", "POST", "POST"]  # produto, origem, lista, preço


async def test_lista_de_venda_errada_na_configuracao_nao_grava_nada(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA, familia_lista_venda="LISTA 1")
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    with pytest.raises(servico.ErroValidacao) as e:
        await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert "familia_lista_venda" in e.value.erros["familia_modo"] and fake_consinco.escritas == []

    await configurar(s, familia_lista_venda="")  # vazio: não vincula lista
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert not servico.ajustes_pendentes(proposta) and len(fake_consinco.escritas) == 4  # produto, origem, IPI, preço

async def test_familia_existente_nao_mexe_na_origem(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(familia_modo="existente", seq_familia="55"),
                                   sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO and len(fake_consinco.escritas) == 2  # produto e preço
    assert not servico.ajustes_pendentes(proposta)


async def test_familia_nova_exige_fornecedor_no_consinco(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    with pytest.raises(servico.ErroValidacao) as e:
        await servico.aprovar_e_gravar(s, proposta, campos_basicos(fornecedor_cnpj="68306674048783"),
                                       sessao_consinco, "varejofacil")
    assert "ainda não está cadastrado" in e.value.erros["fornecedor_cnpj"]
    assert fake_consinco.escritas == [] and proposta.situacao == m.PENDENTE


async def preparar(s, fabrica, vf, sessao_consinco, chaves):
    lote = await servico.criar_lote(s, fonte="varejofacil", chaves=chaves, usuario="fulano")
    lote_id = lote.id
    await servico.preparar_lote(lote_id, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    s.expire_all()
    return {p.chave_fonte: p for p in (await s.scalars(select(m.Proposta).where(m.Proposta.lote_id == lote_id))).all()}


async def test_preparar_separa_o_que_ja_existe_e_o_que_nao_existe(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    produto_vf(fake_vf, 2, "FEIJAO")
    fake_vf.codigos["1"] = [{"id": "7896006716112", "tipo": "EAN"}, {"id": "ABC", "tipo": "LITERAL"}]
    fake_consinco.codigos.append({"idProduto": 77, "idFamilia": 8, "codigoAcesso": "2", "tipoCodigo": "I"})

    propostas = await preparar(s, fabrica, vf, sessao_consinco, ["1", "2", "3"])

    assert propostas["1"].situacao == m.PENDENTE
    assert propostas["1"].dados_fonte["eans"] == ["7896006716112"]
    assert propostas["1"].dados_fonte["fornecedor_cnpj"] == "67074924000103"
    assert propostas["2"].situacao == m.JA_CADASTRADO and propostas["2"].id_consinco == 77
    assert propostas["2"].dados_fonte["descricao"] == "FEIJAO"  # já no Consinco: a origem também é lida, para a tela
    assert propostas["3"].situacao == m.NAO_ENCONTRADO
    assert (await s.get(m.Lote, propostas["1"].lote_id)).situacao == "pronto"
    assert fake_consinco.escritas == []  # preparar nunca grava


async def test_migrado_sem_dados_da_origem_le_ao_abrir(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    """Proposta preparada antes de 15/12/2026 na Importação manual: o que já estava no Consinco ficou sem os dados
    do VF. Ao abrir, lê (proposta 13975)."""
    produto_vf(fake_vf, 13086, "BISCOITO")
    fake_consinco.codigos.append({"idProduto": 343, "idFamilia": 321, "codigoAcesso": "13086", "tipoCodigo": "I"})
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["13086"]))["13086"]
    proposta.dados_fonte, proposta.resumo = None, ""
    await s.commit()
    assert await servico.ler_dados_do_migrado(s, proposta, FonteVarejoFacil(vf)) == ""
    assert proposta.dados_fonte["descricao"] == "BISCOITO" and proposta.resumo == "BISCOITO"
    assert proposta.situacao == m.JA_CADASTRADO and fake_consinco.escritas == []
    del fake_vf.produtos["13086"]
    proposta.dados_fonte = None
    await s.commit()
    assert "não abriu" in await servico.ler_dados_do_migrado(s, proposta, FonteVarejoFacil(vf))


async def test_aprovar_grava_exatamente_a_versao_aprovada(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]

    campos = campos_basicos(familia_nome="Arroz editado pelo operador", complemento="pct")
    await servico.aprovar_e_gravar(s, proposta, campos, sessao_consinco, "varejofacil")

    assert proposta.situacao == m.GRAVADO and proposta.id_consinco == 1001
    escrita, origem, ipi, lista, preco = fake_consinco.escritas
    enviado = json.loads(escrita.content)
    assert enviado == proposta.aprovada["payload"]
    assert enviado["descricaoCompleta"] == "ARROZ EDITADO PELO OPERADOR PCT"
    assert enviado["dadosFamilia"]["familia"] == "ARROZ EDITADO PELO OPERADOR" and enviado["complemento"] == "PCT"
    assert origem.method == "PATCH" and json.loads(origem.content) == [
        {"op": "replace", "path": "/codOrigemTrib", "value": "0"}]
    assert ipi.method == "PATCH" and ipi.url.path.endswith("/api/v1/Familia") and json.loads(ipi.content) == [
        {"op": "replace", "path": "/atualizNcmIpi", "value": "N"}]
    assert lista.url.path.endswith("/api/v1/Familia/lista-venda") and json.loads(lista.content) == {
        "idFamilia": proposta.aprovada["seq_familia"], "idLista": 1, "status": "A"}
    assert preco.url.path.endswith("/Preco/inclusao-preco-simples") and json.loads(preco.content) == [
        {"nroLinha": 1, "nroEmpresa": 1, "nroSegmento": 1, "seqProduto": 1001, "qtdEmbalagem": 1.0, "preco": 5.49,
         "motivoAltManual": "SINCRONIZACAO C5FACIL"}]
    assert "Origem da mercadoria: 0. IPI conforme NCM: N. Lista de venda: 1. Preço de venda: Preço base R$ 5,49" in proposta.mensagem
    assert proposta.aprovada["preco"] == {"valor": 5.49, "situacao": "gravado", "seq_log_preco": 501}
    assert not servico.ajustes_pendentes(proposta)
    auditorias = (await s.scalars(select(m.Auditoria).order_by(m.Auditoria.id))).all()
    assert auditorias[0].payload == enviado
    assert [a.referencia for a in auditorias] == ["varejofacil:1"] * 4 + ["preco:1"]


async def test_nao_grava_se_o_consinco_ja_tem(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    # outra pessoa cadastrou direto no Consinco depois da preparação
    fake_consinco.codigos.append({"idProduto": 50, "idFamilia": 5, "codigoAcesso": "1", "tipoCodigo": "I"})

    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")

    assert proposta.situacao == m.JA_CADASTRADO and proposta.id_consinco == 50
    assert fake_consinco.escritas == []


async def test_depois_de_falha_incerta_consulta_antes_de_tentar_de_novo(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]

    fake_consinco.resposta_post = httpx.ReadTimeout("lento")
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.VERIFICAR

    # na verdade tinha gravado: a segunda tentativa encontra e não envia de novo
    fake_consinco.codigos.append({"idProduto": 1001, "idFamilia": 6001, "codigoAcesso": "1", "tipoCodigo": "I"})
    fake_consinco.resposta_post = None
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")

    assert proposta.situacao == m.GRAVADO and proposta.id_consinco == 1001
    assert len(fake_consinco.escritas) == 1
    # A família e o preço não são completados sozinhos: o operador clica em Completar o cadastro.
    assert "Preço de venda" in servico.ajustes_pendentes(proposta)


async def test_recusa_vira_falha_e_permite_corrigir(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]

    fake_consinco.resposta_post = httpx.Response(400, json={"message": "NCM inexistente"})
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.FALHA and "NCM inexistente" in proposta.mensagem

    campos = await servico.montar_campos(s, proposta, FonteVarejoFacil(vf), sessao_consinco)
    assert campos["descricao_reduzida"] == "ARROZ T1 5KG"  # volta com o que o operador tinha aprovado

    fake_consinco.resposta_post = None
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(ncm="10063011"), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO and len(fake_consinco.escritas) == 6  # recusado, produto, origem, IPI, lista, preço


async def test_item_gravado_nao_grava_de_novo(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    with pytest.raises(servico.ErroConector, match="não pode ser gravado"):
        await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert len(fake_consinco.escritas) == 5  # produto, origem, IPI, lista e preço, uma vez só


async def test_familia_do_vf_e_ignorada_e_o_nome_e_a_descricao(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 298520, "SAZON CALDO LEV CARNE 37,5G", familiaId=78)
    fake_consinco.codigos.append({"idProduto": 90, "idFamilia": 300, "codigoAcesso": "298537", "tipoCodigo": "I"})
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["298520"]))["298520"]

    campos = await servico.montar_campos(s, proposta, FonteVarejoFacil(vf), sessao_consinco)

    assert campos["familia_modo"] == "nova" and campos["seq_familia"] == ""
    assert campos["familia_nome"] == "SAZON CALDO LEV CARNE 37,5G"
    assert "familia_nome" not in proposta.dados_fonte
    assert not any("/familias/" in r.url.path for r in fake_vf.requisicoes)  # nem consulta a família do VF


async def test_proposta_antiga_com_familia_do_vf_ainda_abre(s, fabrica, vf, fake_vf, sessao_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    proposta.dados_fonte = {**proposta.dados_fonte, "familia_fonte": "7", "familia_nome": "ARROZES", "familia_irmaos": ["2"]}
    await s.commit()
    campos = await servico.montar_campos(s, proposta, FonteVarejoFacil(vf), sessao_consinco)
    assert campos["familia_nome"] == "ARROZ"


async def test_equivalencia_de_unidade_vem_da_configuracao(s, fabrica, vf, fake_vf, sessao_consinco):
    produto_vf(fake_vf, 1, "QUEIJO", unidadeDeVenda="KG", enviaBalanca=True)
    s.add(m.Equivalencia(tipo="unidade", fonte="varejofacil", valor_fonte="KG", valor_consinco="KG1"))
    await s.commit()
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    campos = await servico.montar_campos(s, proposta, FonteVarejoFacil(vf), sessao_consinco)
    assert campos["embalagem_sigla"] == "KG1" and campos["pesavel"] == "S"


async def test_429_sem_fim_para_a_lista_e_continua_depois(s, fabrica, vf, fake_vf, sessao_consinco):
    produto_vf(fake_vf, 1, "ARROZ T1 5KG")
    fake_vf.limite_antes = 1000
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    lote_id = proposta.lote_id
    lote = await s.get(m.Lote, lote_id)
    assert proposta.dados_fonte is None and proposta.mensagem == ""  # o item não leva o erro: a lista inteira para
    assert lote.situacao == "erro" and "erro 429" in lote.mensagem and "Continuar preparação" in lote.mensagem

    fake_vf.limite_antes = 0
    await servico.preparar_lote(lote_id, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    s.expire_all()
    [proposta] = (await s.scalars(select(m.Proposta).where(m.Proposta.lote_id == lote_id))).all()
    assert proposta.dados_fonte and (await s.get(m.Lote, lote_id)).situacao == "pronto"


async def test_fornecedor_repetido_e_lido_uma_vez(s, fabrica, vf, fake_vf, sessao_consinco):
    for id_ in (1, 2, 3):
        produto_vf(fake_vf, id_, f"PRODUTO {id_}")
    await preparar(s, fabrica, vf, sessao_consinco, ["1", "2", "3"])
    caminhos = [r.url.path for r in fake_vf.requisicoes]
    assert caminhos.count("/api/v1/pessoa/fornecedores/3") == 1


async def test_ncm_que_nao_existe_impede_familia_nova(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.ncms = {"10063021": "A", "10063099": "I"}

    for ncm, motivo in (("10063011", "não existe no cadastro de NCM"), ("10063099", "está inativo")):
        with pytest.raises(servico.ErroValidacao) as e:
            await servico.aprovar_e_gravar(s, proposta, campos_basicos(ncm=ncm), sessao_consinco, "varejofacil")
        assert motivo in e.value.erros["ncm"] and "Nada foi gravado" in e.value.erros["ncm"]
    assert fake_consinco.escritas == [] and proposta.situacao == m.PENDENTE

    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO


async def test_ncm_que_nao_existe_so_avisa_se_configurado(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA, ncm_inexistente="avisar")
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.ncms = {}
    assert "O Consinco grava assim mesmo" in await servico.aviso_ncm(sessao_consinco, "10063011", await carregar(s))
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(ncm="10063011"), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO


async def test_ncm_nao_importa_em_familia_existente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.ncms = {}
    campos = campos_basicos(ncm="10063011", familia_modo="existente", seq_familia="55")
    await servico.aprovar_e_gravar(s, proposta, campos, sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO
    assert not any(r.url.path.endswith("/Ncm") for r in fake_consinco.requisicoes)


async def test_semear_atualiza_a_explicacao_e_mantem_o_valor(s):
    from app.parametros import PADROES, semear
    p = await s.get(m.Parametro, "categoria_padrao")
    p.valor, p.descricao = "661", "explicação antiga"
    await s.commit()
    await semear(s)
    await s.refresh(p)
    assert p.valor == "661" and p.descricao == PADROES["categoria_padrao"][1]


async def test_codigo_que_nao_e_do_produto_e_procurado_como_codigo_auxiliar(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 7681, "PRESTIGIO 33G")
    fake_vf.codigos["7681"] = [{"id": "07891000364918", "tipo": "EAN", "fator": 1.0, "produtoId": 7681}]
    produto_vf(fake_vf, 50, "TOMATE KG")
    # Como no VF (docs/testes-postman): o LITERAL também fica com zeros à esquerda até 14 dígitos.
    fake_vf.codigos["50"] = [{"id": "00000000002233", "tipo": "LITERAL", "fator": 1.0, "produtoId": 50}]
    produto_vf(fake_vf, 60, "LEITE 1L")
    fake_vf.codigos["60"] = [{"id": "07890000000017", "tipo": "EAN", "fator": 1.0, "produtoId": 60}]
    fake_consinco.codigos.append({"idProduto": 9, "idFamilia": 4, "codigoAcesso": "60", "tipoCodigo": "I"})

    # EAN-13 digitado sem o zero que o VF guarda; LITERAL digitado sem os zeros; EAN de produto já no Consinco;
    # código que não existe.
    propostas = await preparar(s, fabrica, vf, sessao_consinco, ["7891000364918", "2233", "7890000000017", "999999"])

    p = propostas["7681"]
    assert p.situacao == m.PENDENTE and p.dados_fonte["chave"] == "7681"
    assert "Achado pelo código auxiliar 7891000364918: é o produto 7681" in p.mensagem
    assert propostas["50"].situacao == m.PENDENTE
    assert propostas["60"].situacao == m.JA_CADASTRADO and "produto 9, família 4" in propostas["60"].mensagem
    assert propostas["999999"].situacao == m.NAO_ENCONTRADO
    assert "nem como código do produto nem como código auxiliar" in propostas["999999"].mensagem


async def test_codigo_auxiliar_de_produto_que_ja_esta_na_lista_e_ignorado(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 7681, "PRESTIGIO 33G")
    produto_vf(fake_vf, 50, "BIS 126G")
    fake_vf.codigos["7681"] = [{"id": "07891000364918", "tipo": "EAN", "fator": 1.0, "produtoId": 7681}]
    propostas = await preparar(s, fabrica, vf, sessao_consinco, ["7891000364918", "7681", "50"])
    # O EAN é do 7681, que já está na lista: sai dela, e a preparação segue com os outros.
    assert set(propostas) == {"7681", "50"}
    assert propostas["7681"].situacao == m.PENDENTE and propostas["50"].situacao == m.PENDENTE
    lote = await s.get(m.Lote, propostas["7681"].lote_id)
    assert lote.situacao == "pronto" and lote.total == 2 and lote.processados == 2


async def test_codigo_auxiliar_de_mais_de_um_produto_pede_o_codigo_do_produto(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    for id_ in (1, 2):
        produto_vf(fake_vf, id_, f"PRODUTO {id_}")
        fake_vf.codigos[str(id_)] = [{"id": "12345", "tipo": "LITERAL", "fator": 1.0, "produtoId": id_}]
    p = (await preparar(s, fabrica, vf, sessao_consinco, ["12345"]))["12345"]
    assert p.situacao == m.NAO_ENCONTRADO and "mais de um produto" in p.mensagem and "(1, 2)" in p.mensagem


# --- código do produto com zeros na frente, como sai no relatório do VF ---

async def test_codigo_com_zeros_vira_o_id_do_vf(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 245722, "CHA CAVALINHA 15G")
    produto_vf(fake_vf, 29554, "SUCO UVA 1L")
    fake_consinco.codigos.append({"idProduto": 20, "idFamilia": 122, "codigoAcesso": "29554", "tipoCodigo": "I"})

    propostas = await preparar(s, fabrica, vf, sessao_consinco, ["00000000245722", "00000000029554", "0245722"])

    nova = propostas["245722"]  # a proposta passa a usar o id do VF
    assert nova.situacao == m.PENDENTE and "O código 00000000245722 é o produto 245722" in nova.mensagem
    assert propostas["29554"].situacao == m.JA_CADASTRADO  # já migrado com o código 29554
    assert propostas["29554"].id_consinco == 20 and "00000000029554 é o produto 29554" in propostas["29554"].mensagem
    assert set(propostas) == {"245722", "29554"}  # o 0245722 é o mesmo 245722: saiu da lista

    await servico.aprovar_e_gravar(s, nova, campos_basicos(), sessao_consinco, "varejofacil")
    produto = json.loads(fake_consinco.escritas[0].content)
    assert produto["codigos"][0] == {"TipoCodigo": "I", "CodigoAcesso": "245722", "QtdEmbalagem": 1, "IndUtilVenda": "N"}


async def test_proposta_antiga_com_zeros_confere_pelo_id_e_nao_duplica(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    """Antes de 25/11/2026 a proposta guardava o código digitado; o produto já estava no Consinco pelo id."""
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 29554, "SUCO UVA 1L")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["29554"]))["29554"]
    proposta.chave_fonte = "00000000029554"  # como ficavam as propostas antigas
    await s.commit()
    fake_consinco.codigos.append({"idProduto": 20, "idFamilia": 122, "codigoAcesso": "29554", "tipoCodigo": "I"})

    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")

    assert proposta.chave_fonte == "29554" and proposta.situacao == m.JA_CADASTRADO and proposta.id_consinco == 20
    assert fake_consinco.escritas == []


async def test_item_que_se_mostra_repetido_ao_abrir_sai_da_lista(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    """A preparação não leu o item (queda de conexão) e, ao abrir, ele é de um produto que já está na lista."""
    produto_vf(fake_vf, 7681, "PRESTIGIO 33G")
    fake_vf.codigos["7681"] = [{"id": "07891000364918", "tipo": "EAN", "fator": 1.0, "produtoId": 7681}]
    fica = (await preparar(s, fabrica, vf, sessao_consinco, ["7681"]))["7681"]
    lote = await s.get(m.Lote, fica.lote_id)
    nao_lido = m.Proposta(lote_id=lote.id, chave_fonte="7891000364918")
    s.add(nao_lido)
    lote.total += 1
    await s.commit()
    lote_id, fica_id, nao_lido_id, dados = lote.id, fica.id, nao_lido.id, dict(fica.dados_fonte)

    with pytest.raises(servico.JaNaLista) as e:
        await servico.montar_campos(s, nao_lido, FonteVarejoFacil(vf), sessao_consinco)
    assert e.value.outra == fica_id and "7891000364918 é do produto 7681, que já está nesta lista" in e.value.mensagem
    s.expire_all()
    assert await s.get(m.Proposta, nao_lido_id) is None and (await s.get(m.Lote, lote_id)).total == 1

    # Proposta antiga (código digitado com zeros) do mesmo produto: sai da lista ao aprovar, sem gravar nada.
    antiga = m.Proposta(lote_id=lote_id, chave_fonte="00000000007681", dados_fonte=dados)
    s.add(antiga)
    await s.commit()
    antiga_id = antiga.id
    with pytest.raises(servico.JaNaLista):
        await servico.aprovar_e_gravar(s, antiga, campos_basicos(), sessao_consinco, "varejofacil")
    s.expire_all()
    assert await s.get(m.Proposta, antiga_id) is None and fake_consinco.escritas == []


async def test_produto_gravado_antes_com_zeros_e_achado(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    """O produto 23 ficou no Consinco com o código de transição 00000000245722 (24/11/2026): não pode ser duplicado."""
    produto_vf(fake_vf, 245722, "CHA CAVALINHA 15G")
    fake_consinco.codigos.append({"idProduto": 23, "idFamilia": 124, "codigoAcesso": "00000000245722", "tipoCodigo": "I"})
    propostas = await preparar(s, fabrica, vf, sessao_consinco, ["245722"])
    assert propostas["245722"].situacao == m.JA_CADASTRADO and propostas["245722"].id_consinco == 23


# --- preço de venda na importação ---

async def test_proposta_traz_o_preco_do_vf(s, fabrica, vf, fake_vf, sessao_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    fake_vf.precos = [{"produtoId": 1, "lojaId": 1, "precoVenda1": 7.5}, {"produtoId": 1, "lojaId": 2, "precoVenda1": 9.0}]
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    assert proposta.dados_fonte["preco"] == 7.5
    assert (await servico.montar_campos(s, proposta, FonteVarejoFacil(vf), sessao_consinco))["preco"] == "7,50"


async def test_sem_preco_nao_grava_nada(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    for preco in ("", "0", "abc"):
        with pytest.raises(servico.ErroValidacao) as e:
            await servico.aprovar_e_gravar(s, proposta, campos_basicos(preco=preco), sessao_consinco, "varejofacil")
        assert "preço de venda" in e.value.erros["preco"]
    assert fake_consinco.escritas == [] and proposta.situacao == m.PENDENTE


async def test_gravacao_de_preco_desligada_grava_so_o_produto(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, precos_gravacao="indisponivel")
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(familia_modo="existente", seq_familia="55", preco=""),
                                   sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO and "preco" not in proposta.aprovada
    assert len(fake_consinco.escritas) == 1 and not servico.ajustes_pendentes(proposta)


async def test_preco_recusado_fica_pendente_e_o_botao_completa(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.resposta_preco = httpx.Response(400, json={"details": [{"message": "Produto sem embalagem 1."}]})
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(familia_modo="existente", seq_familia="55",
                                                               preco="7,49"), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO and proposta.id_consinco == 1001
    assert servico.ajustes_pendentes(proposta) == {"Preço de venda": "R$ 7,49"}
    assert "Preço de venda: não foi gravado (" in proposta.mensagem and "Produto sem embalagem 1" in proposta.mensagem

    fake_consinco.resposta_preco = None
    await servico.completar(s, proposta, sessao_consinco, "varejofacil")
    assert not servico.ajustes_pendentes(proposta)
    assert proposta.mensagem.count("Preço de venda:") == 1 and "Preço base R$ 7,49 gravado" in proposta.mensagem
    precos = [json.loads(e.content)[0]["preco"] for e in fake_consinco.escritas if e.url.path.endswith("preco-simples")]
    assert precos == [7.49, 7.49]  # o recusado e o que valeu


async def test_preco_recusado_por_segmento_explica_o_que_fazer(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.resposta_preco = httpx.Response(400, json={
        "code": "x", "message": "Erro ao salvar '/api/v1/Preco/inclusao-preco-simples'", "details": [{"code": "400",
        "message": "Produto escolhido não tem vínculo com a empresa/segmento escolhida ou está inativa para venda"}]})
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(familia_modo="existente", seq_familia="55",
                                                               preco="7,49"), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO and servico.ajustes_pendentes(proposta) == {"Preço de venda": "R$ 7,49"}
    assert proposta.mensagem.endswith(
        "Preço de venda: não foi gravado, porque o produto 1001 não está ativo para venda na empresa 1, segmento 1 do "
        "Consinco. Ative o produto nesse segmento na tela do Consinco; depois abra o item e clique em Completar o "
        "cadastro.")
    assert "Corrija os campos" not in proposta.mensagem


async def test_preco_que_ja_esta_no_consinco_nao_vai(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    produto_vf(fake_vf, 1, "ARROZ")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.precos[1001] = [{"IdProduto": 1001, "Embalagem": 1, "PrecoVenda": 7.49}]  # alguém já pôs pela tela
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(familia_modo="existente", seq_familia="55",
                                                               preco="7,49"), sessao_consinco, "varejofacil")
    assert len(fake_consinco.escritas) == 1 and not servico.ajustes_pendentes(proposta)
    assert "O preço de venda no Consinco já é R$ 7,49" in proposta.mensagem
