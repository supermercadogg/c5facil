"""Análise cadastral (docs/analise-cadastral.md): críticas por regra sobre a cópia da Listagem, com os exemplos dados
pela equipe em 08/12/2026. Nada é gravado no Consinco."""

from collections import Counter

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import models as m
from app.analise import regras, servico
from app.main import criar_app
from tests.test_web import entrar

F, P = regras.Familia, regras.Produto


def por_regra(achados, regra):
    return {a.alvo_id: a for a in achados if a.regra == regra}


def catalogo():
    """Um pedaço do catálogo real, com os exemplos da equipe."""
    familias = [F(id_, nome, marca, ncm) for id_, nome, marca, ncm in [
        (240, "GELATINA PO DR.OETKER 24G", "9 DR. OETKER", "21069029"),
        (149, "BARRA PROTEÍNA CAPPUCCINO 3C 50G", "30 3 CORACOES", "18069000"),
        (319, "REFRIGERANTE INDAIA  250ML", "1 SEM MARCA", "22021000"),
        (336, "REFRIGERANTE GUARANA 2L", "", "22021000"),
        (151, "SUCO MARATINHO 200ML", "40 MARATA", "22029900"),
        (126, "SAND HAVA KIDS SLIM AZUL", "14 HAVAIANAS", "64022000"),
        (127, "SAND HAVA TOP PRETO", "14 HAVAIANAS", "64022000"),
        (128, "SAND IPANEMA ANATOMICA", "22 IPANEMA", "64022000"),
        (44, "CREME LEITE ZERO LACT BETANIA 200G", "8 BETANIA", ""),
        (409, "CANECA TRIO JURASSIC BABY 280ML", "12 JURASSIC", ""),
    ]]
    familias += [F(200 + i, f"REFRI MARCA{i} 2L", f"{50 + i} MARCA{i}", "22021000") for i in range(3)]
    familias += [F(300 + i, f"CERVEJA MARCA{i} 350ML", f"{60 + i} MARCA{i}", "22030000") for i in range(3)]
    familias.append(F(303, "CERVEJA EISENBAHN LONGNECK", "70 EISENBAHN", "22030000"))
    produtos = [
        P(1, 126, "SAND HAVA KIDS SLIM AZUL 27/28", "SAND HAVA KIDS 27/28", 39.9, ["7891000000001"]),
        P(2, 126, "SAND HAVA KIDS SLIM AZUL 29/30", "SAND HAVA KIDS 29/30", 42.9),
        P(3, 151, "SUCO MARATINHO 200ML UVA", "SUCO MARATINHO UVA", 2.5),
        P(4, 128, "SAND IPANEMA ANATOMICA 35/36", "SAND IPANEMA 35/36", 29.9),
        P(5, 128, "SAND IPANEMA ANATOMICA 35/36", "SAND IPANEMA 35/36", 29.9),
        P(6, 200, "REFRI MARCA0 2L 600ML", "REFRI MARCA0 600ML", 5.0),
        P(7, 240, "GELATINA PO DR.OETKER 24G MORANGO", "GELAT OETKER MORANGO 24G X", 3.0),
        P(8, 44, "CREME LEITE ZERO LACT BETANIA 200G", "CR LEITE BETANIA 200G", 4.5, ["7896000000044"]),
    ]
    return familias, produtos


def test_criticas_por_regra_com_os_exemplos_da_equipe():
    familias, produtos = catalogo()
    achados = regras.criticar(familias, produtos, "1", {"7891000000001": Counter({"64029990": 3}),
                                                        "7896000000044": Counter({"04015010": 4})})

    assert por_regra(achados, "acento")[149].sugestao == "BARRA PROTEINA CAPPUCCINO 3C 50G"
    assert por_regra(achados, "espaco")[319].sugestao == "REFRIGERANTE INDAIA 250ML"
    tipo = por_regra(achados, "tipo_da_casa")
    assert set(tipo) == {319, 336} and tipo[336].sugestao == "REFRI GUARANA 2L"  # REFRI em 3, REFRIGERANTE em 2
    assert set(por_regra(achados, "sem_marca")) == {319, 336}  # marca padrão (1) ou vazia
    # MARATINHO é linha da MARATA, mas a marca vai no nome; HAVA, 3C e OETKER são formas aceitas da marca.
    assert set(por_regra(achados, "marca_fora_do_nome")) == {151}
    assert set(por_regra(achados, "sem_gramatura")) == {303}  # a maioria das CERVEJA tem; SAND não
    assert set(por_regra(achados, "gramatura_no_complemento")) == {6}
    assert set(por_regra(achados, "descricao_repetida")) == {4, 5}
    assert set(por_regra(achados, "preco_diferente")) == {126}
    assert por_regra(achados, "ncm_notas")[126].evidencias == {"notas": {"64029990": 3}}
    sem_ncm = por_regra(achados, "sem_ncm")  # o NCM é da família: a crítica vai nela, com os produtos
    assert set(sem_ncm) == {44, 409} and sem_ncm[44].sugestao == "04015010"  # o NCM mais comum nas notas
    assert "os 1 produto(s) dela (8) ficam sem NCM" in sem_ncm[44].texto and sem_ncm[409].sugestao == ""
    tamanho = [a for a in achados if a.regra == "tamanho"]
    assert [(a.alvo_id, a.evidencias["limite"]) for a in tamanho] == [(7, 24)]  # reduzida com 26
    assert all(a.alvo == "familia" for a in achados if a.regra in ("sem_marca", "tipo_da_casa"))


def test_criticas_de_fornecedor():
    """Caso do produto 282 (14/12/2026): foi para a família 544, mas o código F dele é do fornecedor 09738472, que não
    é da família, e a tela do Consinco mostra "fornecedor não encontrado"."""
    roma, jsb = "09738472000110", "66811360000181"
    familias = [
        F(544, "BARRA CEREAL SUPINO 24G", "1 SEM MARCA", fornecedores=[regras.Fornecedor("66811360000181", "JSB", True)],
          embalagens=["1", "20"]),
        # O Consinco guarda o número sem os zeros da frente: 9738472000110 é o CNPJ 09738472000110.
        F(270, "BARRA BANANA SUPINO 24G", fornecedores=[regras.Fornecedor("9738472000110", "ROMA", True)],
          embalagens=["1", "20"]),
        F(371, "VINHO BCO SUAVE 750ML", fornecedores=[regras.Fornecedor("10807270000243", "UNIFORCA", True)]),
    ]
    CF = regras.CodigoFornecedor
    produtos = [
        P(282, 544, "BARRA CEREAL SUPINO 24G AMEIXA", eans=["1"], codigos_fornecedor=[CF("15895", "09738472", "20")]),
        P(714, 544, "BARRA CEREAL SUPINO 24G CHOC", eans=["2"], codigos_fornecedor=[CF("14639", "66811360", "12")]),
        P(283, 270, "BARRA BANANA SUPINO 24G UVA", eans=["3"], codigos_fornecedor=[CF("15890", "09738472", "20")]),
        P(414, 371, "VINHO BCO SUAVE 750ML", codigos_fornecedor=[CF("15616", None)]),  # cópia antiga: não critica
        P(415, 371, "VINHO BCO SUAVE 750ML X"),
    ]
    entradas = {
        "1": [regras.Entrada("2026-10-01", roma, "ROMA", "15895")],
        "3": [regras.Entrada("2026-09-01", roma, "ROMA", "15890"), regras.Entrada("2026-10-31", jsb, "JSB", "J-3")],
    }
    achados = regras.criticar(familias, produtos, "1", {}, entradas)

    invalidos = por_regra(achados, "codigo_fornecedor_invalido")
    assert set(invalidos) == {282, 714}
    assert "09738472 não é de nenhum fornecedor da família 544" in invalidos[282].texto
    assert "a embalagem 12 não existe na família" in invalidos[714].texto
    ausentes = por_regra(achados, "codigo_fornecedor_ausente")
    assert set(ausentes) == {283, 415}
    assert ausentes[283].sugestao == "J-3" and "ele ainda não é dela" in ausentes[283].texto  # JSB não é da 270
    assert "nem do principal da família (UNIFORCA)" in ausentes[415].texto
    principal = por_regra(achados, "fornecedor_principal")
    assert set(principal) == {270, 544}  # 270: nota mais recente da JSB; 544: da ROMA (o produto 282)
    assert principal[270].sugestao == "JSB (66811360000181)" and "(CNPJ 09738472000110)" in principal[270].texto


def test_vocabulario_precisa_de_maioria():
    familias = [F(1, "BANANA PRATA KG", ncm="08039000"), F(2, "BANANA ZERO 180G", ncm="20079990"),
                F(3, "BANANADA FRUTABELLA 30G", ncm="20079990")]
    assert regras.aprender(familias).forma_da_casa == {}  # BANANA em 2 famílias não é regra da casa
    familias += [F(4, "SAL GROSSO 1KG", ncm="25010020"), F(5, "SALSICHA X 500G", ncm="16010000")] * 2
    assert "SAL" not in regras.aprender(familias).forma_da_casa  # capítulos de NCM diferentes


def test_marca_no_nome():
    assert regras.marca_no_nome("HAVAIANAS", "SAND HAVA TOP")
    assert regras.marca_no_nome("3 CORACOES", "BARRA PROT 3CORACOES 50G")
    assert regras.marca_no_nome("3 CORACOES", "BARRA PROTEINA 3C 50G")
    assert regras.marca_no_nome("DR. OETKER", "GELATINA PO OETKER 24G")
    assert not regras.marca_no_nome("MARATA", "SUCO MARATINHO 200ML")


async def popular(s, familias, produtos):
    for f in familias:
        s.add(m.CatalogoFamilia(id_familia=f.id, nome=f.nome, marca=f.marca, ncm=f.ncm, tributacoes=[]))
    for p in produtos:
        s.add(m.CatalogoProduto(id_produto=p.id, id_familia=p.id_familia, descricao_completa=p.completa,
                                descricao_reduzida=p.reduzida, preco=p.preco,
                                codigos=[{"codigo": e, "tipo": "E"} for e in p.eans]))
    await s.commit()


async def achados_de(s, regra):
    s.expire_all()
    return {a.alvo_id: a for a in (await s.scalars(select(m.AnaliseAchado).where(m.AnaliseAchado.regra == regra))).all()}


async def test_rodadas_guardam_as_decisoes_e_fecham_o_que_foi_corrigido(s, fabrica):
    familias, produtos = catalogo()
    await popular(s, familias, produtos)
    rodada = await servico.analisar(fabrica, "fulano")
    assert rodada.situacao == "pronto" and rodada.novos > 0 and rodada.corrigidos == 0

    espaco = (await achados_de(s, "espaco"))[319].id
    acento = (await achados_de(s, "acento"))[149].id
    marca = (await achados_de(s, "marca_fora_do_nome"))[151].id
    await servico.decidir(s, espaco, "aceitar", "fulano")
    await servico.decidir(s, marca, "rejeitar", "fulano", "MARATINHO é como o cliente procura")

    # A equipe corrige o 319 e o 149 na tela do Consinco; a sincronização traz o dado novo.
    (await s.get(m.CatalogoFamilia, 319)).nome = "REFRIGERANTE INDAIA 250ML"
    (await s.get(m.CatalogoFamilia, 149)).nome = "BARRA PROT 3CORACOES CAPPUCCINO 50G"
    await s.commit()
    rodada = await servico.analisar(fabrica, "fulano")
    # Corrigidas: espaço e acento, e o tipo do 319 com o nome antigo. O nome novo ainda tem REFRIGERANTE: a crítica
    # do tipo vale de novo para o dado novo (uma decisão vale para o dado que foi criticado).
    assert rodada.novos == 1 and rodada.corrigidos == 3

    assert (await achados_de(s, "espaco"))[319].situacao == m.ACHADO_CORRIGIDO
    assert (await achados_de(s, "acento"))[149].situacao == m.ACHADO_CORRIGIDO
    rejeitada = (await achados_de(s, "marca_fora_do_nome"))[151]
    assert rejeitada.situacao == m.ACHADO_REJEITADO and rejeitada.motivo == "MARATINHO é como o cliente procura"
    assert acento == (await achados_de(s, "acento"))[149].id  # a mesma crítica, não uma nova

    # O nome voltou a ter acento: a mesma crítica reabre.
    (await s.get(m.CatalogoFamilia, 149)).nome = "BARRA PROTEÍNA CAPPUCCINO 3C 50G"
    await s.commit()
    await servico.analisar(fabrica, "fulano")
    assert (await achados_de(s, "acento"))[149].situacao == m.ACHADO_ABERTO


async def test_rejeitar_pede_o_motivo(s, fabrica):
    await popular(s, *catalogo())
    await servico.analisar(fabrica, "fulano")
    achado = next(iter((await achados_de(s, "sem_marca")).values())).id
    try:
        await servico.decidir(s, achado, "rejeitar", "fulano", "  ")
        assert False, "rejeitou sem motivo"
    except ValueError as e:
        assert "Diga por que" in str(e)
    await servico.decidir(s, achado, "aceitar", "fulano")
    await servico.decidir(s, achado, "reabrir", "fulano")
    reaberta = await s.get(m.AnaliseAchado, achado)
    assert reaberta.situacao == m.ACHADO_ABERTO and reaberta.decidido_por is None


def test_tela_da_analise(vf, consinco, database_url, fake_consinco):
    app = criar_app(vf=vf, consinco=consinco, database_url=database_url)
    with TestClient(app) as cliente:
        entrar(cliente)
        assert "sincronize com o Consinco primeiro" in cliente.post("/analise/analisar").text
        assert "Análise cadastral" in cliente.get("/analise").text
        assert cliente.get("/analise/dados").json() == {"linhas": []}
        r = cliente.post("/analise/achados/999", data={"acao": "aceitar"})
        assert r.status_code == 409 and "não existe mais" in r.json()["erro"]
    assert fake_consinco.escritas == []
