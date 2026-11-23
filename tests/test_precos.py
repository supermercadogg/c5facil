import json

import httpx
import pytest
from sqlalchemy import select

from app import models as m
from app.conectores.erros import ErroConector, ResultadoIncerto
from app.fontes.varejofacil import FonteVarejoFacil
from app.precos import servico
from tests.conftest import configurar


def cadastrar(fake_consinco, id_produto, codigo_vf, preco, eans=()):
    fake_consinco.codigos.append({"idProduto": id_produto, "idFamilia": 1, "codigoAcesso": str(codigo_vf), "tipoCodigo": "I"})
    for ean in eans:
        fake_consinco.codigos.append({"idProduto": id_produto, "idFamilia": 1, "codigoAcesso": ean, "tipoCodigo": "E"})
    fake_consinco.precos[id_produto] = [{"IdProduto": id_produto, "DescCompleta": f"PRODUTO {id_produto}",
                                         "Embalagem": 1, "PrecoVenda": preco},
                                        {"IdProduto": id_produto, "Embalagem": 12, "PrecoVenda": preco * 12}]


async def comparar(s, fabrica, vf, sessao_consinco):
    lote = await servico.criar_lote(s, fonte="varejofacil", usuario="fulano")
    lote_id = lote.id
    await servico.comparar(lote_id, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    s.expire_all()
    lote = await s.get(m.Lote, lote_id)
    return lote, {p.chave_fonte: p for p in (await s.scalars(select(m.Proposta).where(m.Proposta.lote_id == lote_id))).all()}


async def test_lista_so_divergentes_e_usa_ean_quando_o_codigo_nao_existe(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 10, 1, 9.90)  # igual
    cadastrar(fake_consinco, 11, 2, 5.00)  # diferente
    cadastrar(fake_consinco, 12, 999, 3.00, eans=["7891000100103"])  # código mudou no VF; acha pelo EAN
    cadastrar(fake_consinco, 13, 888, 1.00)  # não existe no VF
    fake_vf.precos = [{"produtoId": 1, "lojaId": 1, "precoVenda1": 9.90},
                      {"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49},
                      {"produtoId": 3, "lojaId": 1, "precoVenda1": 3.50},
                      {"produtoId": 2, "lojaId": 2, "precoVenda1": 1.00}]
    fake_vf.codigos["3"] = [{"id": "07891000100103", "produtoId": 3}]  # o VF guarda com zero à esquerda

    lote, propostas = await comparar(s, fabrica, vf, sessao_consinco)

    assert lote.situacao == "pronto" and lote.total == 4 and "1 produto(s) com preço igual" in lote.mensagem
    assert set(propostas) == {"2", "999", "888"}
    assert propostas["2"].comparacao["preco_consinco"] == 5.00 and propostas["2"].comparacao["preco_fonte"] == 5.49
    assert propostas["999"].comparacao["achado_por"] == "ean" and propostas["999"].comparacao["chave_na_fonte"] == "3"
    assert propostas["888"].situacao == m.NAO_ENCONTRADO
    assert fake_consinco.escritas == []


async def divergente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 11, 2, 5.00)
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}]
    _, propostas = await comparar(s, fabrica, vf, sessao_consinco)
    return propostas["2"]


def test_payload_da_api_de_precificacao():
    assert servico.payload_preco(id_produto=11, empresa=1, segmento=1, embalagem=1.0, preco=5.4900001,
                                 motivo="SINCRONIZACAO C5FACIL") == [
        {"nroLinha": 1, "nroEmpresa": 1, "nroSegmento": 1, "seqProduto": 11, "qtdEmbalagem": 1.0, "preco": 5.49,
         "motivoAltManual": "SINCRONIZACAO C5FACIL"}]


async def test_grava_um_item_audita_e_confere(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    proposta = await divergente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco)
    await servico.gravar_preco(s, proposta, 5.49, sessao_consinco)

    [escrita] = fake_consinco.escritas
    assert escrita.url.path == "/PrecificacaoAPI/api/v1/Preco/inclusao-preco-simples"
    assert [linha["seqProduto"] for linha in json.loads(escrita.content)] == [11]
    assert proposta.situacao == m.GRAVADO and proposta.mensagem == "Preço gravado: R$ 5,49."
    assert proposta.aprovada == {"preco": 5.49, "preco_consinco_antes": 5.00, "seq_log_preco": 501}
    registro = (await s.scalars(select(m.Auditoria))).one()
    assert registro.referencia == "preco:2" and registro.payload == json.loads(escrita.content)

    # Segundo envio do mesmo item: já está gravado, nada sai.
    with pytest.raises(ErroConector, match="não pode ser gravado"):
        await servico.gravar_preco(s, proposta, 5.49, sessao_consinco)
    assert len(fake_consinco.escritas) == 1


async def test_aceito_mas_ainda_nao_aplicado_avisa_sem_reenviar(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    proposta = await divergente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco)
    fake_consinco.aplica_preco = False
    await servico.gravar_preco(s, proposta, 5.49, sessao_consinco)
    assert proposta.situacao == m.GRAVADO and "ainda mostra R$ 5,00" in proposta.mensagem and "registro de preço 501" in proposta.mensagem
    assert len(fake_consinco.escritas) == 1


async def test_sem_resposta_consulta_antes_de_tentar_de_novo(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    proposta = await divergente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco)
    fake_consinco.resposta_preco = httpx.ReadTimeout("lento")
    with pytest.raises(ResultadoIncerto):
        await servico.gravar_preco(s, proposta, 5.49, sessao_consinco)
    assert proposta.situacao == m.VERIFICAR

    # Na verdade tinha gravado: a nova tentativa consulta, acha o preço e não envia.
    fake_consinco.resposta_preco = None
    fake_consinco.precos[11][0]["PrecoVenda"] = 5.49
    await servico.gravar_preco(s, proposta, 5.49, sessao_consinco)
    assert proposta.situacao == m.GRAVADO and len(fake_consinco.escritas) == 1


async def test_recusa_do_consinco_fica_como_falha(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    proposta = await divergente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco)
    fake_consinco.resposta_preco = httpx.Response(400, json={
        "code": "x", "message": "Erro ao salvar", "details": [{"message": "Produto sem embalagem 1 na empresa 1."}]})
    with pytest.raises(ErroConector, match="Produto sem embalagem 1"):
        await servico.gravar_preco(s, proposta, 5.49, sessao_consinco)
    assert proposta.situacao == m.FALHA and fake_consinco.precos[11][0]["PrecoVenda"] == 5.00


async def test_gravacao_desligada_nao_grava_nada(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, precos_gravacao="indisponivel")
    proposta = await divergente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco)
    propostas = {"2": proposta}

    with pytest.raises(ErroConector, match="não está disponível"):
        await servico.gravar_preco(s, propostas["2"], 5.49, sessao_consinco)
    assert propostas["2"].situacao == m.PENDENTE
    assert fake_consinco.escritas == []


async def test_gravar_reconfere_no_consinco_antes(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 11, 2, 5.00)
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}]
    _, propostas = await comparar(s, fabrica, vf, sessao_consinco)
    fake_consinco.precos[11][0]["PrecoVenda"] = 5.49  # alguém já ajustou no Consinco

    await servico.gravar_preco(s, propostas["2"], 5.49, sessao_consinco)
    assert propostas["2"].situacao == m.SEM_DIVERGENCIA and fake_consinco.escritas == []


def test_le_o_preco_no_formato_real_do_consinco():
    """GET precos-produtos do teste de 03/11/2026: lista pura, uma linha por embalagem, produto ainda sem preço."""
    linhas = [{"NumeroEmpresa": 1, "DescCompleta": "PRESTIGIO MORANGO CHOCOLATE 33G", "NumeroSegmento": 1,
               "PrecoVenda": 0.0, "Embalagem": 1.0, "PrecoVendaCaixa": 0.0, "QuantidadeCaixa": 30.0, "IdProduto": 11}]
    assert servico.preco_da_embalagem(linhas, 1.0) == (0.0, "PRESTIGIO MORANGO CHOCOLATE 33G")


async def test_nova_comparacao_avisa_preco_ja_enviado_e_nao_aplicado(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    proposta = await divergente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco)
    fake_consinco.aplica_preco = False  # como no Postman: 201, mas o preço de venda não muda
    await servico.gravar_preco(s, proposta, 5.49, sessao_consinco)

    _, propostas = await comparar(s, fabrica, vf, sessao_consinco)
    nova = propostas["2"]
    assert nova.situacao == m.PENDENTE and nova.comparacao["enviado"]["preco"] == 5.49
    assert "Já foi enviado R$ 5,49" in nova.mensagem and "registro de preço 501" in nova.mensagem
    assert "Confira no Consinco antes de gravar de novo" in nova.mensagem
    assert len(fake_consinco.escritas) == 1
