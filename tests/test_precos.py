import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app import models as m
from app.conectores.erros import ErroConector, ResultadoIncerto
from app.fontes.varejofacil import FonteVarejoFacil
from app.precos import servico
from tests.conftest import configurar


def cadastrar(fake_consinco, id_produto, codigo_vf, preco, eans=(), transicao=True):
    if transicao:
        fake_consinco.codigos.append({"idProduto": id_produto, "idFamilia": 1, "codigoAcesso": str(codigo_vf),
                                      "tipoCodigo": "I"})
    for ean in eans:
        fake_consinco.codigos.append({"idProduto": id_produto, "idFamilia": 1, "codigoAcesso": ean, "tipoCodigo": "E"})
    fake_consinco.precos[id_produto] = [{"IdProduto": id_produto, "DescCompleta": f"PRODUTO {id_produto}",
                                         "Embalagem": 1, "PrecoVenda": preco},
                                        {"IdProduto": id_produto, "Embalagem": 12, "PrecoVenda": preco * 12}]


async def comparar(s, fabrica, vf, sessao_consinco, chaves=("2",)):
    lote = await servico.criar_lote(s, fonte="varejofacil", chaves=list(chaves), usuario="fulano")
    lote_id = lote.id
    await servico.comparar(lote_id, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    s.expire_all()
    lote = await s.get(m.Lote, lote_id)
    return lote, {p.chave_fonte: p for p in (await s.scalars(select(m.Proposta).where(m.Proposta.lote_id == lote_id))).all()}


async def test_compara_so_os_codigos_da_lista(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 10, 1, 9.90)  # igual
    cadastrar(fake_consinco, 11, 2, 5.00)  # diferente
    cadastrar(fake_consinco, 12, 3, 1.00)  # fora da lista: não é consultado
    fake_vf.precos = [{"produtoId": 1, "lojaId": 1, "precoVenda1": 9.90},
                      {"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49},
                      {"produtoId": 2, "lojaId": 2, "precoVenda1": 1.00}]

    lote, propostas = await comparar(s, fabrica, vf, sessao_consinco, ["1", "2", "999"])

    assert lote.situacao == "pronto" and lote.total == 3
    assert lote.mensagem == "1 com preço diferente, 1 com preço igual."
    assert propostas["1"].situacao == m.SEM_DIVERGENCIA
    assert propostas["2"].situacao == m.PENDENTE and propostas["2"].resumo == "PRODUTO 11"
    assert propostas["2"].comparacao == {"id_produto": 11, "id_familia": 1, "chave_na_fonte": "2",
                                         "descricao": "PRODUTO 11", "preco_consinco": 5.00, "preco_fonte": 5.49}
    assert propostas["999"].situacao == m.NAO_ENCONTRADO and "importe o produto antes" in propostas["999"].mensagem
    consultados = {r.url.params.get("modelo.idProduto") for r in fake_consinco.requisicoes}
    assert "12" not in consultados and fake_consinco.escritas == []


async def test_aceita_codigo_auxiliar_como_na_importacao(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 11, 2, 5.00)
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}]
    fake_vf.codigos["2"] = [{"id": "07891000100103", "produtoId": 2}]  # o VF guarda o EAN com zero à esquerda

    _, propostas = await comparar(s, fabrica, vf, sessao_consinco, ["7891000100103"])

    p = propostas["7891000100103"]
    assert p.situacao == m.PENDENTE and p.comparacao["chave_na_fonte"] == "2" and p.comparacao["id_produto"] == 11
    assert "Achado pelo código auxiliar 7891000100103: é o produto 2" in p.mensagem

    # A gravação fica registrada pelo código do produto no VF, como na importação.
    await servico.gravar_preco(s, p, 5.49, sessao_consinco)
    assert (await s.scalars(select(m.Auditoria))).one().referencia == "preco:2"


async def test_codigo_do_produto_com_zeros_como_no_relatorio(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 20, 29554, 5.00)
    fake_vf.produtos["29554"] = {"id": 29554, "descricao": "SUCO UVA 1L"}
    fake_vf.produtos["2040"] = {"id": 2040, "descricao": "NAO MIGRADO"}
    fake_vf.precos = [{"produtoId": 29554, "lojaId": 1, "precoVenda1": 5.49}]

    _, propostas = await comparar(s, fabrica, vf, sessao_consinco, ["00000000029554", "00000000002040"])

    p = propostas["00000000029554"]
    assert p.situacao == m.PENDENTE and p.comparacao["id_produto"] == 20 and p.comparacao["chave_na_fonte"] == "29554"
    assert "O código 00000000029554 é o produto 29554" in p.mensagem
    assert propostas["00000000002040"].situacao == m.NAO_ENCONTRADO
    assert "O produto 2040 não está no Consinco" in propostas["00000000002040"].mensagem


async def test_produto_sem_codigo_de_transicao_e_achado_pelo_ean_no_consinco(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 40, 5, 3.00, eans=["7891000100103"], transicao=False)  # cadastrado à mão no Consinco
    fake_vf.precos = [{"produtoId": 5, "lojaId": 1, "precoVenda1": 3.50}]
    fake_vf.codigos["5"] = [{"id": "07891000100103", "produtoId": 5}]

    _, propostas = await comparar(s, fabrica, vf, sessao_consinco, ["07891000100103"])

    p = propostas["07891000100103"]
    assert p.situacao == m.PENDENTE and p.comparacao["id_produto"] == 40 and p.comparacao["chave_na_fonte"] == "5"
    assert "achado pelo código de barras 7891000100103" in p.mensagem


async def test_dois_codigos_do_mesmo_produto_um_e_ignorado(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 11, 2, 5.00)
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}]
    fake_vf.codigos["2"] = [{"id": "07891000100103", "produtoId": 2}]

    lote, propostas = await comparar(s, fabrica, vf, sessao_consinco, ["2", "7891000100103"])

    assert set(propostas) == {"2"} and propostas["2"].situacao == m.PENDENTE
    assert lote.situacao == "pronto" and lote.total == 1 and lote.processados == 1
    assert lote.mensagem == "1 com preço diferente, 0 com preço igual."


async def test_produto_sem_preco_no_vf(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 11, 2, 5.00)
    fake_vf.precos = [{"produtoId": 2, "lojaId": 2, "precoVenda1": 5.49}]  # só em outra loja
    _, propostas = await comparar(s, fabrica, vf, sessao_consinco)
    assert propostas["2"].situacao == m.NAO_ENCONTRADO and "não tem preço" in propostas["2"].mensagem


async def test_falha_de_um_item_fica_para_comparar_de_novo(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 11, 2, 5.00)
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}]
    fake_consinco.resposta_ler_preco = httpx.Response(400, json={"message": "Empresa inválida"})

    lote, propostas = await comparar(s, fabrica, vf, sessao_consinco)
    assert propostas["2"].situacao == m.PENDENTE and propostas["2"].comparacao is None
    assert "Empresa inválida" in propostas["2"].mensagem and "Comparar de novo" in propostas["2"].mensagem

    # Comparar de novo: só os que faltam.
    lote_id, proposta_id = lote.id, propostas["2"].id
    fake_consinco.resposta_ler_preco = None
    await servico.comparar(lote_id, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    s.expire_all()
    proposta = await s.get(m.Proposta, proposta_id)
    assert proposta.comparacao["preco_consinco"] == 5.00 and proposta.mensagem == ""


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
    assert proposta.situacao == m.GRAVADO and "Preço base R$ 5,49 gravado (registro de preço 501)" in proposta.mensagem
    assert "ainda mostra R$ 5,00" in proposta.mensagem and "Geração de Preço" in proposta.mensagem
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


async def test_recusa_por_segmento_explica_o_que_fazer(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    proposta = await divergente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco)
    fake_consinco.resposta_preco = httpx.Response(400, json={
        "code": "x", "message": "Erro ao salvar '/api/v1/Preco/inclusao-preco-simples'", "details": [{"code": "400",
        "message": "Produto escolhido não tem vínculo com a empresa/segmento escolhida ou está inativa para venda"}]})
    with pytest.raises(servico.ForaDoSegmento) as erro:
        await servico.gravar_preco(s, proposta, 5.49, sessao_consinco)
    assert erro.value.mensagem == (
        "O Consinco recusou o preço: o produto 11 não está ativo para venda na empresa 1, segmento 1 do Consinco. "
        "Ative o produto nesse segmento na tela do Consinco e aprove o preço de novo. Nada foi gravado.")
    assert proposta.situacao == m.FALHA and proposta.mensagem == erro.value.mensagem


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

    # Preço base enviado há pouco e ainda não validado: aparece como gravado, sem caixa para gravar de novo.
    _, propostas = await comparar(s, fabrica, vf, sessao_consinco)
    nova = propostas["2"]
    assert nova.situacao == m.GRAVADO and nova.comparacao["enviado"]["preco"] == 5.49
    assert "O preço base R$ 5,49 foi enviado" in nova.mensagem and "registro de preço 501" in nova.mensagem
    assert "Validação de Preço" in nova.mensagem
    assert len(fake_consinco.escritas) == 1


async def envio_antigo(s, horas):
    registro = (await s.scalars(select(m.Auditoria))).one()
    registro.criado_em = registro.criado_em - timedelta(hours=horas)
    await s.commit()


async def test_envio_antigo_ainda_nao_aplicado_volta_para_revisao(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    proposta = await divergente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco)
    fake_consinco.aplica_preco = False
    await servico.gravar_preco(s, proposta, 5.49, sessao_consinco)
    await envio_antigo(s, 49)  # passou do parâmetro precos_aguardar_horas (48)

    _, propostas = await comparar(s, fabrica, vf, sessao_consinco)
    nova = propostas["2"]
    assert nova.situacao == m.PENDENTE
    assert "Já foi enviado o preço base R$ 5,49" in nova.mensagem and "antes de gravar de novo" in nova.mensagem

    # O operador viu o aviso e aprovou: envia de novo.
    await servico.gravar_preco(s, nova, 5.49, sessao_consinco)
    assert len(fake_consinco.escritas) == 2


async def test_vf_mudou_depois_do_envio_volta_para_revisao(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    proposta = await divergente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco)
    fake_consinco.aplica_preco = False
    await servico.gravar_preco(s, proposta, 5.49, sessao_consinco)
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.79}]

    _, propostas = await comparar(s, fabrica, vf, sessao_consinco)
    assert propostas["2"].situacao == m.PENDENTE and "Já foi enviado o preço base R$ 5,49" in propostas["2"].mensagem


async def test_nao_reenvia_preco_base_que_esta_esperando(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    """Duas comparações abertas ao mesmo tempo: o mesmo preço não sai duas vezes enquanto espera a validação."""
    primeira = await divergente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco)
    _, propostas = await comparar(s, fabrica, vf, sessao_consinco)
    segunda = propostas["2"]
    await s.refresh(primeira)
    fake_consinco.aplica_preco = False
    await servico.gravar_preco(s, primeira, 5.49, sessao_consinco)

    await servico.gravar_preco(s, segunda, 5.49, sessao_consinco)
    assert segunda.situacao == m.GRAVADO and "Nada foi gravado agora" in segunda.mensagem
    assert len(fake_consinco.escritas) == 1

    # O VF mudou de novo: o novo valor, aprovado pelo operador, vai.
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.59}]
    _, propostas = await comparar(s, fabrica, vf, sessao_consinco)
    await servico.gravar_preco(s, propostas["2"], 5.59, sessao_consinco)
    assert len(fake_consinco.escritas) == 2


# --- sincronização de todos os produtos do Consinco ---

def test_chaves_dos_cadastrados_um_codigo_de_transicao_por_produto():
    codigos = [{"idProduto": 1, "codigoAcesso": "300", "tipoCodigo": "I"},
               {"idProduto": 1, "codigoAcesso": "7891000100103", "tipoCodigo": "E"},
               {"idProduto": 2, "codigoAcesso": "00000000000023", "tipoCodigo": "I"},  # como o produto 23 já foi gravado
               {"idProduto": 3, "codigoAcesso": "45", "tipoCodigo": "I"},
               {"idProduto": 3, "codigoAcesso": "46", "tipoCodigo": "I"},  # dois I no mesmo produto: vale o primeiro
               {"idProduto": 4, "codigoAcesso": "7891000100110", "tipoCodigo": "E"}]  # sem código de transição
    assert servico.chaves_dos_cadastrados(codigos) == (["23", "45", "300"], 1)


async def test_sincroniza_todos_os_produtos_do_consinco(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 10, 1, 9.90)  # igual
    cadastrar(fake_consinco, 11, 2, 5.00)  # diferente
    cadastrar(fake_consinco, 12, 3, 1.00)  # sem preço no VF
    cadastrar(fake_consinco, 13, 4, 2.00, eans=["7891000100103"], transicao=False)  # cadastrado à mão, sem o I
    fake_vf.precos = [{"produtoId": 1, "lojaId": 1, "precoVenda1": 9.90},
                      {"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}]

    lote = await servico.criar_lote_todos(s, fonte="varejofacil", usuario="fulano")
    lote_id = lote.id
    assert await servico.criar_lote_todos(s, fonte="varejofacil", usuario="fulano") is None  # uma de cada vez
    await servico.sincronizar_todos(lote_id, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    s.expire_all()
    lote = await s.get(m.Lote, lote_id)
    propostas = {p.chave_fonte: p for p in (await s.scalars(select(m.Proposta).where(m.Proposta.lote_id == lote_id)))}

    assert lote.tipo == servico.TIPO_TODOS and lote.situacao == "pronto" and lote.total == 3
    assert lote.mensagem == ("1 com preço diferente, 1 com preço igual. 1 produto(s) do Consinco sem código de "
                             "transição ficaram de fora; compare-os pela Sincronização manual, pelo código de barras.")
    assert propostas["1"].situacao == m.SEM_DIVERGENCIA
    assert propostas["2"].situacao == m.PENDENTE and propostas["2"].comparacao["preco_fonte"] == 5.49
    assert propostas["3"].situacao == m.NAO_ENCONTRADO and "não tem preço" in propostas["3"].mensagem
    assert fake_consinco.escritas == []
    assert (await servico.criar_lote_todos(s, fonte="varejofacil", usuario="fulano")) is not None  # terminou


async def test_sincronizacao_de_todos_para_se_o_consinco_nao_responde(s, fabrica, vf, sessao_consinco, fake_consinco):
    lote = await servico.criar_lote_todos(s, fonte="varejofacil", usuario="fulano")
    lote_id = lote.id

    async def sem_resposta(*_a, **_k):
        raise ErroConector("O Consinco não respondeu.")
    sessao_consinco.todos_codigos = sem_resposta
    await servico.sincronizar_todos(lote_id, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    s.expire_all()
    lote = await s.get(m.Lote, lote_id)
    assert lote.situacao == "erro" and lote.total == 0
    assert lote.mensagem == "O Consinco não respondeu. Nada foi gravado. Comece a sincronização de novo."
    assert fake_consinco.escritas == []


async def test_gravar_marcados_para_na_sessao_expirada(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 11, 2, 5.00)
    cadastrar(fake_consinco, 12, 3, 5.00)
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}, {"produtoId": 3, "lojaId": 1, "precoVenda1": 6.49}]
    await configurar(s, precos_gravacao="precificacao")
    _, propostas = await comparar(s, fabrica, vf, sessao_consinco, ["2", "3"])
    from app.conectores.erros import SessaoExpirada
    original = servico.gravar_preco
    chamadas = []

    async def gravar_uma_e_expirar(s_, proposta, preco, consinco):
        chamadas.append(proposta.chave_fonte)
        if len(chamadas) == 2:
            raise SessaoExpirada("Sua sessão no Consinco terminou. Entre de novo.")
        await original(s_, proposta, preco, consinco)
    servico.gravar_preco = gravar_uma_e_expirar
    try:
        gravacao = servico.Gravacao(total=2)
        await servico.gravar_marcados(propostas["2"].lote_id, [(propostas["2"].id, 5.49), (propostas["3"].id, 6.49)],
                                      sessao_consinco, fabrica, gravacao)
    finally:
        servico.gravar_preco = original
    assert gravacao.situacao == "pronto" and gravacao.gravados == 1 and gravacao.feitos == 1
    assert gravacao.mensagem == ("1 preço(s) gravado(s). A gravação parou: Sua sessão no Consinco terminou. Entre de "
                                 "novo. 1 item(ns) não foram enviados e continuam marcáveis.")
    assert len(fake_consinco.escritas) == 1


async def test_familia_das_comparacoes_antigas_vem_da_copia_da_listagem(s):
    """Antes de 18/12/2026 a comparação não guardava a família: a tela mostra a da cópia da Listagem."""
    from app.web.precos import _familias_da_copia

    s.add(m.CatalogoProduto(id_produto=11, id_familia=41, descricao_completa="PRODUTO 11"))
    await s.commit()
    antiga = m.Proposta(chave_fonte="2", comparacao={"id_produto": 11})
    nova = m.Proposta(chave_fonte="3", comparacao={"id_produto": 12, "id_familia": 42})
    sem = m.Proposta(chave_fonte="4", comparacao=None)
    assert await _familias_da_copia(s, [antiga, nova, sem]) == {11: 41}


async def test_gravar_marcados_espera_o_limite_do_consinco_e_continua(s, fabrica, vf, fake_vf, sessao_consinco,
                                                                      fake_consinco):
    """18/12/2026: o Consinco recusou (429) a partir da 101ª gravação e o resto da lista virou falha. Agora o item
    recusado espera a pausa, é conferido de novo e gravado; os seguintes continuam."""
    cadastrar(fake_consinco, 11, 2, 5.00)
    cadastrar(fake_consinco, 12, 3, 5.00)
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}, {"produtoId": 3, "lojaId": 1, "precoVenda1": 6.49}]
    await configurar(s, precos_gravacao="precificacao")
    _, propostas = await comparar(s, fabrica, vf, sessao_consinco, ["2", "3"])
    fake_consinco.limite_preco = 1

    gravacao = servico.Gravacao(total=2)
    await servico.gravar_marcados(propostas["2"].lote_id, [(propostas["2"].id, 5.49), (propostas["3"].id, 6.49)],
                                  sessao_consinco, fabrica, gravacao)

    assert gravacao.gravados == 2 and gravacao.feitos == 2 and gravacao.mensagem == "2 preço(s) gravado(s)."
    assert len(fake_consinco.escritas) == 3  # o recusado foi enviado de novo depois da pausa
    auditoria = (await s.scalars(select(m.Auditoria).order_by(m.Auditoria.id))).all()
    assert [a.status_http for a in auditoria] == [429, 201, 201]


async def test_gravar_marcados_para_se_o_limite_continua(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    cadastrar(fake_consinco, 11, 2, 5.00)
    cadastrar(fake_consinco, 12, 3, 5.00)
    fake_vf.precos = [{"produtoId": 2, "lojaId": 1, "precoVenda1": 5.49}, {"produtoId": 3, "lojaId": 1, "precoVenda1": 6.49}]
    await configurar(s, precos_gravacao="precificacao")
    _, propostas = await comparar(s, fabrica, vf, sessao_consinco, ["2", "3"])
    fake_consinco.limite_preco = 99

    gravacao = servico.Gravacao(total=2)
    await servico.gravar_marcados(propostas["2"].lote_id, [(propostas["2"].id, 5.49), (propostas["3"].id, 6.49)],
                                  sessao_consinco, fabrica, gravacao)

    assert len(fake_consinco.escritas) == servico.LIMITE_TENTATIVAS
    assert gravacao.gravados == 0 and "Espere um minuto e tente de novo." in gravacao.mensagem
    assert "2 item(ns) não foram enviados e continuam marcáveis." in gravacao.mensagem
    assert "Corrija os campos" not in gravacao.mensagem
    await s.refresh(propostas["2"])
    assert propostas["2"].situacao == m.PENDENTE  # não foi processado: continua marcável, sem virar falha


async def test_ritmo_de_escrita_segura_o_limite_por_minuto():
    import time

    from app.conectores.http import RitmoDeEscrita

    ritmo = RitmoDeEscrita(2, janela=0.2)
    inicio = time.monotonic()
    for _ in range(3):
        await ritmo.aguardar(("fulano", "/preco"))
    assert time.monotonic() - inicio >= 0.18  # a 3ª esperou a 1ª sair da janela
    await ritmo.aguardar(("fulano", "/outra"))  # outra rota não espera
    await ritmo.aguardar(("ciclano", "/preco"))  # outro usuário também não
    assert time.monotonic() - inicio < 0.35

    ritmo.pausar(("fulano", "/outra"))  # depois de um 429, a rota para pela janela inteira
    antes = time.monotonic()
    await ritmo.aguardar(("fulano", "/outra"))
    assert time.monotonic() - antes >= 0.18
