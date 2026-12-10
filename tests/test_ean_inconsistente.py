"""EAN que já é de outro produto no Consinco (cadastrado sem o código de transição): o item fica Inconsistente e o
operador resolve na tela do Consinco. Nada é gravado pelo C5Facil."""

import httpx
import pytest
from sqlalchemy import select

from app import models as m
from app.fontes.varejofacil import FonteVarejoFacil
from app.importacao import servico as importacao
from app.lista import servico as lista
from tests.conftest import PARAMS_FAMILIA, configurar
from tests.test_importacao import campos_basicos, produto_vf
from tests.test_lista import cliente, esperar_lista, montar_lista  # noqa: F401 (cliente é fixture)

EAN = "7896090703630"


def alcool(fake_vf, fake_consinco, *, conflito=True):
    produto_vf(fake_vf, 161879, "ALCOOL COPERALCOOL BACFREE EUCALIPTO 500ML")
    fake_vf.codigos["161879"] = [{"id": "0" + EAN, "tipo": "EAN", "fator": 1.0}]  # o VF guarda com o zero
    if conflito:  # cadastrado na tela do Consinco, sem o código de transição
        fake_consinco.codigos.append({"idProduto": 17, "idFamilia": 112, "codigoAcesso": EAN, "tipoCodigo": "E"})


def sem_o_ean(fake_consinco):
    fake_consinco.codigos[:] = [c for c in fake_consinco.codigos if c["codigoAcesso"] != EAN]


async def conferir(p, vf, sessao_consinco, fabrica, s):
    tarefa = lista.Tarefa(tipo="conferir", total=1)
    await lista.atualizar([p.id], False, tarefa, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    await s.refresh(p)
    assert tarefa.situacao == "pronto", tarefa.mensagem


async def test_preparar_marca_inconsistente_e_conferir_libera(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    alcool(fake_vf, fake_consinco)
    item = (await montar_lista(s, fabrica, vf, sessao_consinco, ["161879"]))["161879"]
    assert item.situacao == m.INCONSISTENTE and lista.situacao(item) == "inconsistente"
    assert f"O EAN {EAN} já está no Consinco, no produto 17, família 112" in item.mensagem
    assert "código de transição 161879" in item.mensagem and "Nada foi gravado" in item.mensagem
    assert item.dados_fonte["eans"] == [EAN]  # a lista mostra os dados do VF
    linha = lista.linhas([item], False)[0]
    assert linha["situacao"] == "Inconsistente" and linha["familia"] == ""

    sem_o_ean(fake_consinco)  # o operador tirou o EAN do produto errado, na tela do Consinco
    await conferir(item, vf, sessao_consinco, fabrica, s)
    assert item.situacao == m.PENDENTE and "Conferido" in item.mensagem

    fake_consinco.codigos.append({"idProduto": 20, "idFamilia": 115, "codigoAcesso": EAN, "tipoCodigo": "E"})
    await conferir(item, vf, sessao_consinco, fabrica, s)  # um item a migrar também é conferido
    assert item.situacao == m.INCONSISTENTE and "produto 20, família 115" in item.mensagem
    assert fake_consinco.escritas == []


async def test_mesmo_produto_com_o_codigo_de_transicao_fica_migrado(
        s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    alcool(fake_vf, fake_consinco)
    item = (await montar_lista(s, fabrica, vf, sessao_consinco, ["161879"]))["161879"]
    # Era o mesmo produto: o operador incluiu o I no produto 17, na tela do Consinco.
    fake_consinco.codigos.append({"idProduto": 17, "idFamilia": 112, "codigoAcesso": "161879", "tipoCodigo": "I"})
    await conferir(item, vf, sessao_consinco, fabrica, s)
    assert item.situacao == m.JA_CADASTRADO and item.id_consinco == 17 and item.id_familia == 112
    assert fake_consinco.escritas == []


async def test_importacao_manual_tambem_marca_inconsistente(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    alcool(fake_vf, fake_consinco)
    lote = await importacao.criar_lote(s, fonte="varejofacil", chaves=["00000000161879"], usuario="fulano")
    await importacao.preparar_lote(lote.id, FonteVarejoFacil(vf), sessao_consinco, fabrica)
    p = await s.scalar(select(m.Proposta).where(m.Proposta.lote_id == lote.id))
    assert p.situacao == m.INCONSISTENTE and p.chave_fonte == "161879"
    assert p.mensagem.startswith("O código 00000000161879 é o produto 161879") and "produto 17" in p.mensagem
    with pytest.raises(importacao.ErroConector, match="Inconsistente"):
        await importacao.aprovar_e_gravar(s, p, campos_basicos(eans=EAN), sessao_consinco, "varejofacil")
    await importacao.rejeitar(s, p, "fulano")  # o operador pode desistir do item
    assert p.situacao == m.REJEITADO and fake_consinco.escritas == []


async def test_aprovar_confere_os_eans_de_novo(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    alcool(fake_vf, fake_consinco, conflito=False)
    item = (await montar_lista(s, fabrica, vf, sessao_consinco, ["161879"]))["161879"]
    assert item.situacao == m.PENDENTE
    # Cadastrado na tela do Consinco depois da preparação.
    fake_consinco.codigos.append({"idProduto": 17, "idFamilia": 112, "codigoAcesso": EAN, "tipoCodigo": "E"})
    with pytest.raises(importacao.ErroValidacao) as erro:
        await importacao.aprovar_e_gravar(s, item, campos_basicos(eans=EAN), sessao_consinco, "varejofacil")
    assert "produto 17, família 112" in erro.value.erros["eans"]
    assert item.situacao == m.PENDENTE and fake_consinco.escritas == []


def test_tela_da_proposta_confere_ao_abrir(cliente, fake_vf, fake_consinco):  # noqa: F811
    alcool(fake_vf, fake_consinco)
    cliente.post("/importacao/varejo-facil/lista/adicionar", data={"codigos": "161879"})
    esperar_lista(cliente)
    linha = cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"][0]
    assert linha["situacao"] == "Inconsistente"

    tela = cliente.get(f"/importacao/propostas/{linha['id']}").text
    assert "Resolva na tela do Consinco" in tela and 'name="descricao_reduzida"' not in tela
    assert "ALCOOL COPERALCOOL" in tela  # o quadro do VF continua lá

    sem_o_ean(fake_consinco)
    tela = cliente.get(f"/importacao/propostas/{linha['id']}").text
    assert 'name="descricao_reduzida"' in tela and "Conferido: os EANs não estão mais" in tela
    assert cliente.get("/importacao/varejo-facil/lista/dados").json()["linhas"][0]["situacao"] == "A migrar"
    assert fake_consinco.escritas == []


# Resposta real do Consinco a um código repetido (docs/testes-postman/consinco_post_SMProdutosAPI_produto_ean_repetido.txt).
RECUSA_CODIGO_REPETIDO = {"CodigoErro": "400", "statusCode": 400, "Mensagens": [
    "[Exceção de Negócio] Erro ao adicionar novo produto. Transação desfeita. - [Repository Exception] Erro ao adicionar "
    "novo código. - An error occurred while updating the entries. See the inner exception for details...",
    "ORA-00001: unique constraint (CONSINCO.MAP_PRODCODIGOPK) violated"]}


async def test_recusa_por_ean_repetido_vira_inconsistente(s, sessao_consinco, fake_consinco):
    # O EAN apareceu em outro produto entre a conferência da aprovação e o POST.
    fake_consinco.codigos.append({"idProduto": 17, "idFamilia": 112, "codigoAcesso": EAN, "tipoCodigo": "E"})
    payload = {"codigos": [{"TipoCodigo": "I", "CodigoAcesso": "161879"}, {"TipoCodigo": "E", "CodigoAcesso": EAN}]}
    situacao, mensagem = await importacao._codigo_repetido(sessao_consinco, payload, "161879")
    assert situacao == m.INCONSISTENTE and "produto 17, família 112" in mensagem


async def test_recusa_por_codigo_interno_repetido_diz_qual(s, fabrica, vf, fake_vf, sessao_consinco, fake_consinco):
    await configurar(s, **PARAMS_FAMILIA)
    produto_vf(fake_vf, 1, "ARROZ")
    item = (await montar_lista(s, fabrica, vf, sessao_consinco, ["1"]))["1"]
    # Sem EAN, o id do VF vai também como código interno (B); outro produto do Consinco já tem esse código.
    fake_consinco.codigos.append({"idProduto": 55, "idFamilia": 8, "codigoAcesso": "1", "tipoCodigo": "B"})
    fake_consinco.resposta_post = httpx.Response(400, json=RECUSA_CODIGO_REPETIDO)
    await importacao.aprovar_e_gravar(s, item, campos_basicos(eans=""), sessao_consinco, "varejofacil")
    assert item.situacao == m.FALHA
    assert item.mensagem.startswith("O Consinco recusou o produto porque um código dele já existe lá")
    assert "o código 1 (tipo B) é do produto 55, família 8" in item.mensagem and "ORA-" not in item.mensagem

    fake_consinco.codigos.pop()  # não achou qual: pede a conferência na tela
    await importacao.aprovar_e_gravar(s, item, campos_basicos(eans=""), sessao_consinco, "varejofacil")
    assert item.situacao == m.FALHA and "O C5Facil não achou qual é" in item.mensagem
