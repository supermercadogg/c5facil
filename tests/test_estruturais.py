"""Cadastro do produto pelo CadastrosEstruturaisAPI (cadastro_produto_api = estruturais)."""

import json

import httpx
import pytest
from sqlalchemy import select, text

from app import db
from app import models as m
from app.importacao import estruturais, servico
from tests.conftest import PARAMS_FAMILIA, configurar
from tests.test_importacao import campos_basicos, preparar, produto_vf

ESTRUTURAIS = {**PARAMS_FAMILIA, "cadastro_produto_api": "estruturais"}


def rotas(fake_consinco):
    return [f"{r.method} {r.url.path.split('/api/v1/')[-1]}" for r in fake_consinco.escritas]


def corpo(fake_consinco, rota):
    return next(json.loads(r.content) for r in fake_consinco.escritas if str(r.url).endswith(f"/api/v1/{rota}"))


async def auditoria(s):
    s.expire_all()
    return (await s.scalars(select(m.Auditoria).order_by(m.Auditoria.id))).all()


async def test_familia_nova_vai_em_um_post_por_parte_com_tudo_no_primeiro_envio(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **ESTRUTURAIS)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]

    campos = campos_basicos(cest="1234567", cst_pis_entrada="50", cst_pis_saida="01", cst_cofins_entrada="50",
                            cst_cofins_saida="01", embalagem_compra_sigla="CX", embalagem_compra_qtd="12",
                            complemento="garrafa")
    await servico.aprovar_e_gravar(s, proposta, campos, sessao_consinco, "varejofacil")

    assert rotas(fake_consinco) == [
        "POST Familia", "POST Familia/embalagem", "POST Familia/embalagem", "POST Familia/divisao",
        "POST Familia/vinculo-fornecedor", "POST Familia/lista-venda", "POST Produto",
        "POST Produto/produto-codigo", "POST Produto/produto-codigo", "POST Preco/inclusao-preco-simples"]
    familia = corpo(fake_consinco, "Familia")
    assert "idFamilia" not in familia  # o Consinco tira da sequência
    assert {k: familia[k] for k in ("nomeFamilia", "atualizNcmIpi", "indVasilhame", "checaPeso", "idMarca", "codCest",
                                    "situacaoNfPis", "situacaoNfPisSai", "situacaoNfCofins", "situacaoNfCofinsSai",
                                    "idFamiliaImportacaoERP")} == {
        "nomeFamilia": "ARROZ T1", "atualizNcmIpi": "N", "indVasilhame": "N", "checaPeso": "S", "idMarca": 1,
        "codCest": 1234567, "situacaoNfPis": "50", "situacaoNfPisSai": "01", "situacaoNfCofins": "50",
        "situacaoNfCofinsSai": "01", "idFamiliaImportacaoERP": 1}
    id_familia = fake_consinco.proxima_familia
    divisao = corpo(fake_consinco, "Familia/divisao")
    assert divisao == {"idFamilia": id_familia, "idDivisao": 1, "padraoEmbCompra": 12, "idComprador": 7,
                       "idTributacao": 999, "finalidadeFamilia": "R", "formaAbastecimento": "C", "codOrigemTrib": "0",
                       "fatorAtendimento": 1, "margemLucroDivisao": 0.0}
    embalagens = fake_consinco.familias[id_familia]["familiaEmbalagem"]
    assert [(e["embalagem"], e["qtdPorEmbalagem"]) for e in embalagens] == [("UN", 1), ("CX", 12)]
    assert corpo(fake_consinco, "Familia/vinculo-fornecedor") == {"idFamilia": id_familia, "idFornecedor": 1301,
                                                                 "principal": "S"}
    assert corpo(fake_consinco, "Produto") == {
        "idFamilia": id_familia, "descricaoCompleta": "ARROZ T1 GARRAFA", "descricaoGenerica": "ARROZ T1 GARRAFA",
        "descricaoReduzida": "ARROZ T1 5KG",
        "processoFabricacao": "S", "complemento": "GARRAFA", "idProdutoImportacaoERP": 1}
    codigos = [json.loads(r.content) for r in fake_consinco.escritas if r.url.path.endswith("produto-codigo")]
    assert [(c["tipoCodigo"], c["indUtilVenda"], c["idProduto"]) for c in codigos] == [
        ("I", "N", fake_consinco.proximo_produto), ("E", "S", fake_consinco.proximo_produto)]

    assert proposta.situacao == m.GRAVADO and proposta.id_consinco == fake_consinco.proximo_produto
    assert f"família {id_familia}" in proposta.mensagem and "CadastrosEstruturaisAPI" in proposta.mensagem
    assert not servico.ajustes_pendentes(proposta)
    registros = await auditoria(s)
    assert {r.metodo_cadastro for r in registros if r.referencia == "varejofacil:1"} == {"estruturais"}
    assert registros[-1].referencia == "preco:1" and registros[-1].metodo_cadastro is None  # o preço não é cadastro


async def test_smprodutos_continua_sendo_o_padrao_e_fica_na_auditoria(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.aprovada["metodo"] == "smprodutos"
    registros = await auditoria(s)
    assert registros[0].rota.endswith("/api/v4/produtos/produto")
    assert {r.metodo_cadastro for r in registros if r.referencia == "varejofacil:1"} == {"smprodutos"}  # o POST e os ajustes da família


async def test_familia_existente_so_cria_produto_e_codigos(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, cadastro_produto_api="estruturais")
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(familia_modo="existente", seq_familia="55", eans=""),
                                   sessao_consinco, "varejofacil")
    assert rotas(fake_consinco) == ["POST Produto", "POST Produto/produto-codigo", "POST Produto/produto-codigo",
                                    "POST Preco/inclusao-preco-simples"]
    assert corpo(fake_consinco, "Produto")["idFamilia"] == 55
    assert [(c["tipoCodigo"], c["codigoAcesso"]) for c in fake_consinco.codigos] == [("I", "1"), ("B", "1")]
    assert proposta.situacao == m.GRAVADO


async def test_falha_antes_do_produto_continua_de_onde_parou(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **ESTRUTURAIS)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]

    fake_consinco.uma_vez["Familia/divisao"] = httpx.Response(400, json={"details": [{"message": "Comprador inválido."}]})
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    id_familia = fake_consinco.proxima_familia
    assert proposta.situacao == m.FALHA
    assert "Divisão 1" in proposta.mensagem and "Comprador inválido" in proposta.mensagem
    assert f"A família {id_familia} já foi criada" in proposta.mensagem
    assert rotas(fake_consinco) == ["POST Familia", "POST Familia/embalagem", "POST Familia/divisao"]

    # Mesmo trocando o parâmetro, o cadastro começado pelo CadastrosEstruturais termina por ele.
    await configurar(s, cadastro_produto_api="smprodutos")
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO
    assert rotas(fake_consinco)[3:] == [
        "POST Familia/divisao", "POST Familia/vinculo-fornecedor", "POST Familia/lista-venda", "POST Produto",
        "POST Produto/produto-codigo", "POST Produto/produto-codigo",
        "POST Preco/inclusao-preco-simples"]  # família e embalagem não vão de novo
    assert corpo(fake_consinco, "Produto")["idFamilia"] == id_familia


async def test_familia_sem_resposta_e_conferida_pelo_id_da_origem(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **ESTRUTURAIS)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]

    fake_consinco.uma_vez["Familia"] = httpx.ReadTimeout("lento")
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.VERIFICAR and "confere no Consinco" in proposta.mensagem

    # Na verdade o Consinco criou a família: a nova tentativa acha pelo idFamiliaImportacaoErp e não cria outra.
    fake_consinco.familias[900] = {"idFamilia": 900, "idFamiliaImportacaoErp": 1, "familiaEmbalagem": [],
                                   "familiaDivisao": [], "listaVenda": []}
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO and proposta.aprovada["seq_familia"] == 900
    assert rotas(fake_consinco).count("POST Familia") == 1
    assert corpo(fake_consinco, "Produto")["idFamilia"] == 900


async def test_produto_sem_resposta_e_conferido_pelo_id_da_origem(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **ESTRUTURAIS)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.uma_vez["Produto"] = httpx.ReadTimeout("lento")
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.VERIFICAR

    fake_consinco.produtos.append({"idProduto": 4321, "idProdutoImportacaoERP": 1})
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO and proposta.id_consinco == 4321
    assert rotas(fake_consinco).count("POST Produto") == 1
    assert [c["idProduto"] for c in fake_consinco.codigos] == [4321, 4321]


async def test_codigo_que_falha_depois_do_produto_e_completado_pelo_botao(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **ESTRUTURAIS)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.uma_vez["Produto/produto-codigo"] = httpx.ReadTimeout("lento")
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO
    assert servico.ajustes_pendentes(proposta) == {
        "Código I 1": "sem resposta; o C5Facil confere antes", "Código E 7896006716112": "a gravar"}
    assert "Completar o cadastro" in proposta.mensagem

    # O I tinha sido gravado: o botão confere, não repete, e grava só o E.
    fake_consinco.codigos.append({"idProduto": proposta.id_consinco, "idFamilia": 1, "codigoAcesso": "1",
                                  "tipoCodigo": "I"})
    escritas = len(fake_consinco.escritas)
    await servico.completar_familia(s, proposta, sessao_consinco, "varejofacil")
    assert not servico.ajustes_pendentes(proposta)
    assert rotas(fake_consinco)[escritas:] == ["POST Produto/produto-codigo"]


async def test_codigo_de_outro_produto_nao_e_enviado(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **ESTRUTURAIS)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    do_77 = {"idProduto": 77, "idFamilia": 8, "codigoAcesso": "7896006716112", "tipoCodigo": "E"}
    fake_consinco.codigos.append(do_77)
    # Antes de começar, a aprovação confere os EANs: nem a família é criada (docs/pendencias.md, EAN de outro produto).
    with pytest.raises(servico.ErroValidacao) as erro:
        await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert "produto 77" in erro.value.erros["eans"] and fake_consinco.escritas == []

    # Cadastro já começado (a família foi criada; o produto ficou sem resposta) e o EAN apareceu em outro produto
    # depois: cada código é conferido antes do POST dele, e o de outro produto não vai.
    fake_consinco.codigos.remove(do_77)
    fake_consinco.uma_vez["Produto"] = httpx.ReadTimeout("lento")
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.VERIFICAR
    fake_consinco.codigos.append(do_77)
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    assert proposta.situacao == m.GRAVADO
    assert "já é do produto 77" in proposta.mensagem
    assert rotas(fake_consinco).count("POST Produto/produto-codigo") == 1  # só o I


async def test_codigo_no_fornecedor_vai_com_a_raiz_do_cnpj(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **ESTRUTURAIS)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    # O mesmo código em outro fornecedor é de outro produto e não atrapalha.
    fake_consinco.codigos.append({"idProduto": 77, "idFamilia": 8, "codigoAcesso": "12520233", "tipoCodigo": "F",
                                  "cgcFornecedor": "68306674"})
    campos = campos_basicos(codigo_fornecedor="12520233", embalagem_compra_sigla="CX", embalagem_compra_qtd="12")
    await servico.aprovar_e_gravar(s, proposta, campos, sessao_consinco, "varejofacil")

    assert proposta.situacao == m.GRAVADO and "já é do produto" not in (proposta.mensagem or "")
    codigos = [json.loads(r.content) for r in fake_consinco.escritas if r.url.path.endswith("produto-codigo")]
    assert [c["tipoCodigo"] for c in codigos] == ["I", "E", "F"]
    assert {k: codigos[-1][k] for k in ("codigoAcesso", "cgcFornecedor", "qtdPorEmbalagem", "indUtilVenda")} == {
        "codigoAcesso": "12520233", "cgcFornecedor": "67074924", "qtdPorEmbalagem": 12, "indUtilVenda": "N"}
    assert "Código F 12520233" in [p["rotulo"] for p in proposta.aprovada["passos"]]


async def test_codigo_no_fornecedor_de_outro_produto_no_mesmo_fornecedor(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **ESTRUTURAIS)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    fake_consinco.codigos.append({"idProduto": 77, "idFamilia": 8, "codigoAcesso": "12520233", "tipoCodigo": "F",
                                  "cgcFornecedor": "67074924"})
    await servico.aprovar_e_gravar(s, proposta, campos_basicos(codigo_fornecedor="12520233"), sessao_consinco,
                                   "varejofacil")
    assert "o código 12520233 (F) já é do produto 77" in proposta.mensagem
    assert rotas(fake_consinco).count("POST Produto/produto-codigo") == 2  # o I e o E


def test_descricao_generica_e_a_descricao_completa_ate_120_caracteres():
    payload = {"seqFamilia": 55, "descricaoCompleta": "A" * 130, "descricaoReduzida": "A", "codigos": []}
    passos = estruturais.montar_passos("1", payload, {}, {"produto_processo_fabricacao": "S"}, None)
    produto = next(p["corpo"] for p in passos if p["parte"] == "produto")
    assert produto["descricaoGenerica"] == "A" * 120 and produto["descricaoCompleta"] == "A" * 130


def test_raiz_do_cnpj_com_zeros_na_frente():
    from app.importacao.estruturais import _mesma_raiz, raiz_cnpj
    assert raiz_cnpj("08.799.547/0001-00") == "08799547"
    assert _mesma_raiz("8799547", "08799547") and not _mesma_raiz("8799547", "67074924")


async def test_validacoes_proprias_do_metodo(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **ESTRUTURAIS)
    produto_vf(fake_vf, 1, "AZEITE")
    proposta = (await preparar(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    nome = "AZEITE EXTRA VIRGEM GALLO GARRAFA 500ML"  # 39 caracteres
    try:
        await servico.aprovar_e_gravar(s, proposta, campos_basicos(familia_nome=nome), sessao_consinco, "varejofacil")
    except servico.ErroValidacao as e:
        assert "tem 39 caracteres" in e.erros["familia_nome"] and "35" in e.erros["familia_nome"]
    else:
        raise AssertionError("devia recusar o nome da família")

    await configurar(s, cadastro_produto_api="outro")
    try:
        await servico.aprovar_e_gravar(s, proposta, campos_basicos(), sessao_consinco, "varejofacil")
    except servico.ErroValidacao as e:
        assert "smprodutos ou estruturais" in e.erros["familia_modo"]
    else:
        raise AssertionError("devia recusar o método desconhecido")
    assert fake_consinco.escritas == []


async def test_banco_antigo_ganha_a_coluna_metodo_cadastro(tmp_path):
    db.iniciar(f"sqlite+aiosqlite:///{tmp_path}/antigo.db")
    async with db._engine.begin() as conn:
        await conn.execute(text("CREATE TABLE auditoria (id INTEGER PRIMARY KEY, usuario VARCHAR(100))"))
    await db.criar_tabelas()
    await db.criar_tabelas()  # a segunda vez não faz nada
    async with db._engine.begin() as conn:
        colunas = [linha[1] for linha in (await conn.execute(text("PRAGMA table_info(auditoria)"))).all()]
    await db.encerrar()
    assert "metodo_cadastro" in colunas
