import json

import httpx
import pytest
from sqlalchemy import select

from app import models as m
from app.conectores.erros import ErroConector, ResultadoIncerto
from app.fontes.varejofacil import _dados_fornecedor
from app.importacao import fornecedor
from app.importacao.servico import ErroValidacao
from app.parametros import carregar
from tests.conftest import CNPJ_CAMIL, FORNECEDOR_NESTLE_VF

NESTLE = "68306674048783"


def campos_nestle(**extra):
    return {"documento": NESTLE, "razao_social": "NESTLE BRASIL LTDA.", "fantasia": "NESTLE BRASIL",
            "inscricao_estadual": "000000000", "contribuinte_icms": "S", "produtor_rural": "N", "tipo": "D",
            "cidade": "AQUIRAZ", "uf": "CE", "bairro": "CAMARA", "tipo_logradouro": "R", "logradouro": "116, KM 23",
            "numero": "s/n", "complemento": "Galpao9 Anexo 2", "cep": "61700000",
            "email": "contato@fornecedor.example", **extra}


async def test_situacao_distingue_fornecedor_pessoa_e_nenhum(sessao_consinco, fake_consinco):
    fake_consinco.adicionar_pessoa(NESTLE, "NESTLE BRASIL LTDA.", fornecedor=False)
    assert (await fornecedor.situacao(sessao_consinco, CNPJ_CAMIL)).estado == "fornecedor"
    pessoa = await fornecedor.situacao(sessao_consinco, "68.306.674/0487-83")
    assert pessoa.estado == "pessoa" and pessoa.nome == "NESTLE BRASIL LTDA."
    assert (await fornecedor.situacao(sessao_consinco, "11222333000181")).estado == "nenhum"
    assert (await fornecedor.situacao(sessao_consinco, "123")).estado == "sem_documento"


async def test_payload_igual_ao_post_que_funcionou_no_postman(s):
    """POST /api/v1/Fornecedor que o Consinco aceitou (201) no teste de 01/11/2026."""
    payload = fornecedor.montar_payload(campos_nestle(), await carregar(s))
    assert {k: payload[k] for k in ("tipo", "microEmpresa", "condicaoFrete", "status")} == {
        "tipo": "D", "microEmpresa": "N", "condicaoFrete": "C", "status": "A"}
    pessoa = payload["pessoa"]
    assert (pessoa["numeroCPFCNPJ"], pessoa["digitoCPFCNPJ"]) == ("683066740487", 83)
    assert (pessoa["tipoLogradouro"], pessoa["nomeLogradouro"]) == ("R", "116, KM 23")
    assert pessoa["tipoPessoa"] == "J" and pessoa["paisCidade"] == "BRASIL" and pessoa["contribuinteICMS"] == "S"
    assert pessoa["nomeRazaoSocial"] == "NESTLE BRASIL LTDA." and pessoa["inscricaoEstadualRG"] == "000000000"


async def test_payload_explica_o_que_falta(s):
    with pytest.raises(ErroValidacao) as e:
        fornecedor.montar_payload(campos_nestle(documento="123", bairro="", fantasia="X" * 31), await carregar(s))
    assert set(e.value.erros) == {"documento", "bairro", "fantasia"}


async def test_cadastra_uma_vez_e_audita(s, sessao_consinco, fake_consinco):
    resposta = await fornecedor.cadastrar(sessao_consinco, campos_nestle(), await carregar(s))
    assert resposta["idFornecedor"]
    [escrita] = fake_consinco.escritas
    assert escrita.url.path.endswith("/api/v1/Fornecedor")
    registro = (await s.scalars(select(m.Auditoria))).one()
    assert registro.referencia == f"fornecedor:{NESTLE}" and registro.payload == json.loads(escrita.content)

    # Segundo clique: consulta, acha e não envia de novo.
    again = await fornecedor.cadastrar(sessao_consinco, campos_nestle(), await carregar(s))
    assert again["ja_existia"] and len(fake_consinco.escritas) == 1


async def test_nao_cria_se_ja_existe_a_pessoa(s, sessao_consinco, fake_consinco):
    fake_consinco.adicionar_pessoa(NESTLE, "NESTLE BRASIL LTDA.", fornecedor=False)
    with pytest.raises(ErroConector, match="não é fornecedor.*tela do Consinco.*exclua a pessoa"):
        await fornecedor.cadastrar(sessao_consinco, campos_nestle(), await carregar(s))
    assert fake_consinco.escritas == []


async def test_sem_resposta_consulta_antes_de_tentar_de_novo(s, sessao_consinco, fake_consinco):
    fake_consinco.resposta_post = httpx.ReadTimeout("lento")
    with pytest.raises(ResultadoIncerto):
        await fornecedor.cadastrar(sessao_consinco, campos_nestle(), await carregar(s))
    # Na verdade tinha gravado: a nova tentativa encontra e não envia.
    fake_consinco.resposta_post = None
    fake_consinco.adicionar_pessoa(NESTLE, "NESTLE BRASIL LTDA.", fornecedor=True)
    assert (await fornecedor.cadastrar(sessao_consinco, campos_nestle(), await carregar(s)))["ja_existia"]
    assert len(fake_consinco.escritas) == 1


async def test_recusa_do_consinco_mostra_o_motivo(s, sessao_consinco, fake_consinco):
    fake_consinco.resposta_post = httpx.Response(400, json={
        "code": "x", "message": "Erro ao salvar '/api/v1/Pessoa/'", "detailedMessage": "AspNetCoreOnPostError",
        "details": [{"message": "Logradouro informado não está cadastrado na base de dados. Verifique."},
                    {"message": "Ocorreu um erro ao adicionar a pessoa."}]})
    with pytest.raises(ErroConector) as e:
        await fornecedor.cadastrar(sessao_consinco, campos_nestle(), await carregar(s))
    assert "Logradouro informado não está cadastrado" in e.value.mensagem
    assert "AspNetCore" not in e.value.mensagem and "Erro ao salvar" not in e.value.mensagem


async def test_campos_vem_da_origem_com_equivalencias(s):
    s.add(m.Equivalencia(tipo="tipo_logradouro", fonte="varejofacil", valor_fonte="ROD", valor_consinco="R"))
    s.add(m.Equivalencia(tipo="tipo_fornecedor", fonte="varejofacil", valor_fonte="DISTRIBUIDORA", valor_consinco="D"))
    await s.commit()
    campos = await fornecedor.montar_campos(s, _dados_fornecedor(FORNECEDOR_NESTLE_VF), NESTLE, "varejofacil",
                                            await carregar(s))
    assert (campos["tipo_logradouro"], campos["logradouro"]) == ("R", "BR 116 KM 23")
    assert campos["tipo"] == "D" and campos["razao_social"] == "NESTLE BRASIL LTDA (GAROTO)"
    assert campos["contribuinte_icms"] == "S" and campos["cidade"] == "AQUIRAZ"


async def test_campos_vazios_se_o_documento_nao_e_o_da_origem(s):
    campos = await fornecedor.montar_campos(s, _dados_fornecedor(FORNECEDOR_NESTLE_VF), "11222333000181",
                                            "varejofacil", await carregar(s))
    assert campos["documento"] == "11222333000181" and campos["razao_social"] == "" and campos["tipo"] == "D"
