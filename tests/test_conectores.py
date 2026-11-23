import inspect

import httpx
import pytest
from sqlalchemy import select

from app.conectores import consinco as mod_consinco
from app.conectores import varejofacil as mod_vf
from app.conectores.consinco import documento_da_pessoa, mensagem_consinco
from app.conectores.erros import ErroConector, EscritaBloqueada, ResultadoIncerto
from app.conectores.varejofacil import VarejoFacil
from app.models import Auditoria
from tests.conftest import VF_URL


# --- Varejo Fácil: somente leitura ---

@pytest.mark.parametrize("metodo", ["POST", "PUT", "PATCH", "DELETE"])
async def test_vf_barra_tudo_que_nao_e_get(vf, fake_vf, metodo):
    with pytest.raises(EscritaBloqueada):
        await vf._cliente.request(metodo, "/v1/produto/produtos", json={})
    assert fake_vf.requisicoes == []  # nem chegou a sair


async def test_vf_permite_so_o_login(fake_vf):
    vf = VarejoFacil(VF_URL, usuario="u", senha="s", transport=httpx.MockTransport(fake_vf), espera=0)
    fake_vf.produtos["1"] = {"id": 1, "descricao": "ARROZ"}
    assert (await vf.produto(1))["descricao"] == "ARROZ"
    assert [(r.method, r.url.path) for r in fake_vf.requisicoes] == [("POST", "/api/auth"), ("GET", "/api/v1/produto/produtos/1")]
    assert fake_vf.requisicoes[1].headers["Authorization"] == "tok-vf"
    with pytest.raises(EscritaBloqueada):
        await vf._cliente.post("/auth/../v1/produto/produtos", json={})


async def test_vf_usa_x_api_key(vf, fake_vf):
    await vf.produto(5)
    assert fake_vf.requisicoes[0].headers["x-api-key"] == "chave"


async def test_vf_repete_leitura_em_erro_do_servidor(vf, fake_vf):
    fake_vf.falhas_antes = 2
    fake_vf.produtos["1"] = {"id": 1}
    assert await vf.produto(1) == {"id": 1}
    assert len(fake_vf.requisicoes) == 3


async def test_vf_desiste_com_mensagem_clara(vf, fake_vf):
    fake_vf.falhas_antes = 10
    with pytest.raises(ErroConector, match="Tente de novo"):
        await vf.produto(1)


def test_conectores_nao_tem_rotas_de_escrita_proibidas():
    fonte_vf = inspect.getsource(mod_vf)
    assert not any(v in fonte_vf for v in (".put(", ".patch(", ".delete(", ".request("))
    assert [linha.strip() for linha in fonte_vf.splitlines() if ".post(" in linha] == [
        'r = await self._cliente.post("/auth", json={"username": self._usuario, "password": self._senha})'
    ]
    fonte_consinco = inspect.getsource(mod_consinco)
    assert '"DELETE"' not in fonte_consinco and ".delete(" not in fonte_consinco


# --- Consinco ---

async def test_login_consinco_entende_campos_estranhos(consinco):
    cred = await consinco.entrar("fulano", "certa")
    assert cred.token == "tok-c5" and cred.nome == "Fulano" and not cred.vencida


async def test_login_consinco_senha_errada(consinco):
    with pytest.raises(ErroConector, match="incorretos"):
        await consinco.entrar("fulano", "errada")


async def test_busca_por_transicao_exige_codigo_exato(sessao_consinco, fake_consinco):
    fake_consinco.codigos = [{"idProduto": 1, "idFamilia": 9, "codigoAcesso": "123", "tipoCodigo": "I"},
                             {"idProduto": 2, "idFamilia": 9, "codigoAcesso": "123", "tipoCodigo": "E"}]
    assert (await sessao_consinco.produto_por_transicao("123"))["idProduto"] == 1
    assert await sessao_consinco.produto_por_transicao("12") is None


async def test_escrita_auditada_com_payload_e_resposta(sessao_consinco, fake_consinco, s):
    await sessao_consinco.criar_produto({"descricaoCompleta": "X", "codigos": []}, referencia="varejofacil:1")
    registro = (await s.scalars(select(Auditoria))).one()
    assert registro.usuario == "fulano" and registro.referencia == "varejofacil:1"
    assert registro.payload["descricaoCompleta"] == "X"
    assert registro.status_http == 201 and registro.resposta["seqProduto"] == 1001


@pytest.mark.parametrize("resposta", [httpx.Response(500, json={"message": "boom"}), httpx.ReadTimeout("lento")])
async def test_escrita_nunca_e_repetida(sessao_consinco, fake_consinco, s, resposta):
    fake_consinco.resposta_post = resposta
    with pytest.raises(ResultadoIncerto):
        await sessao_consinco.criar_produto({"codigos": []}, referencia="varejofacil:1")
    assert len(fake_consinco.escritas) == 1
    registro = (await s.scalars(select(Auditoria))).one()
    assert registro.erro


async def test_escrita_recusada_traz_mensagem_do_consinco(sessao_consinco, fake_consinco):
    """Formato real da recusa do POST de produto sem marca (Postman, 01/11/2026)."""
    fake_consinco.resposta_post = httpx.Response(400, json={"CodigoErro": "400", "statusCode": 400, "Mensagens": [
        "[Business Exception] Erro ao adicionar a familia. Transação desfeita. - [Exceção de Negócio] Marca informada não existe!.",
        "[Exceção de Negócio] Marca informada não existe!"]})
    with pytest.raises(ErroConector) as e:
        await sessao_consinco.criar_produto({"codigos": []}, referencia="x")
    assert "Transação desfeita" in e.value.mensagem and "Marca informada não existe!" in e.value.mensagem
    assert "[" not in e.value.mensagem
    assert len(fake_consinco.escritas) == 1


def test_mensagem_usa_detalhes_e_ignora_texto_generico():
    assert mensagem_consinco({"message": "Família inválida"}) == "Família inválida"
    assert mensagem_consinco({"message": "Erro ao salvar '/api/v1/Pessoa/'", "detailedMessage": "AspNetCoreOnPostError",
                              "details": [{"message": "Pessoa com CPF/CNPJ 1 já existe."}]}) == "Pessoa com CPF/CNPJ 1 já existe."


def test_documento_da_pessoa():
    assert documento_da_pessoa({"numeroCPFCNPJ": "683066740487", "digitoCPFCNPJ": 83}) == "68306674048783"
    assert documento_da_pessoa({"numeroCPFCNPJ": "012345670001", "digitoCPFCNPJ": 5}) == "01234567000105"
    assert documento_da_pessoa({"cpfcnpj": "68.306.674/0487-83"}) == "68306674048783"



async def test_fornecedor_e_pessoa_no_formato_do_postman(sessao_consinco, fake_consinco):
    # Respostas reais dos filtros CpfCnpjFornecedor e CPFCNPJ (testes-postman/..._fornecedor_pessoa_filtrado.txt).
    fake_consinco.fornecedores = [{"idFornecedor": 1302, "fornecedor": "NESTLE BRASIL LTDA.", "tipo": "D", "status": "A",
                                   "pessoa": {"idPessoa": 1302, "nomeRazaoSocial": "NESTLE BRASIL LTDA.",
                                              "numeroCPFCNPJ": "683066740487", "digitoCPFCNPJ": 83}}]
    fake_consinco.pessoas = [{"idPessoa": 1302, "numeroCPFCNPJ": "683066740487", "digitoCPFCNPJ": 83,
                              "cpfcnpj": "68306674048783", "nomeRazaoSocial": "NESTLE BRASIL LTDA."}]
    assert (await sessao_consinco.fornecedor_por_documento("68306674048783"))["idFornecedor"] == 1302
    assert (await sessao_consinco.pessoa_por_documento("68306674048783"))["idPessoa"] == 1302
    assert await sessao_consinco.fornecedor_por_documento("67074924000103") is None

async def test_login_usa_o_usuario_devolvido_pelo_consinco(consinco, fake_consinco):
    """Formato real do login (Postman): access_token, expires_in e username em maiúsculas."""
    def login(req):
        return httpx.Response(200, json={"access_token": "t", "token_type": "bearer", "expires_in": 14399,
                                         "username": "USUARIO1", "name": "Fulano"})
    consinco.cliente = httpx.AsyncClient(transport=httpx.MockTransport(login))
    cred = await consinco.entrar("usuario1", "x")
    assert cred.usuario == "USUARIO1" and cred.token == "t" and not cred.vencida



async def test_preco_do_vf_no_formato_do_postman(vf, fake_vf):
    from app.fontes.varejofacil import FonteVarejoFacil

    # Resposta real de /v1/produto/precos?q=produtoId==7681;lojaId==1 (testes-postman/varejofacil_get_produto_precos_filtros.txt).
    fake_vf.precos = [{"id": 75504, "lojaId": 1, "produtoId": 7681, "precoVenda1": 2.59, "precoOferta1": 0.00,
                       "precoVenda2": 0.00, "custoProduto": 1.58, "origem": "REAJUSTE_INDIVIDUAL"},
                      {"id": 75505, "lojaId": 2, "produtoId": 7681, "precoVenda1": 2.99}]
    preco = await FonteVarejoFacil(vf, loja_preco=1).preco("7681", [])
    assert preco.preco == 2.59 and preco.achado_por == "transicao"
    assert dict(fake_vf.requisicoes[-1].url.params)["q"] == "produtoId==7681;lojaId==1"

async def test_vf_espera_e_repete_quando_recebe_429(vf, fake_vf):
    fake_vf.produtos["1"] = {"id": 1, "descricao": "ARROZ"}
    fake_vf.limite_antes = 5  # mais que as 3 tentativas de queda de rede: o 429 não as gasta
    assert (await vf.produto(1))["descricao"] == "ARROZ"
    assert len(fake_vf.requisicoes) == 6


async def test_vf_429_sem_fim_para_com_mensagem_clara(vf, fake_vf):
    from app.conectores.erros import FalhaGeral

    fake_vf.limite_antes = 100
    with pytest.raises(FalhaGeral, match="excesso \\(erro 429\\).*Espere alguns minutos"):
        await vf.produto(1)
    assert len(fake_vf.requisicoes) == 7  # 1 + 6 novas tentativas


def test_retry_after_e_limitado():
    from app.conectores.http import _retry_after

    assert _retry_after(httpx.Response(429, headers={"Retry-After": "5"})) == 5
    assert _retry_after(httpx.Response(429, headers={"Retry-After": "3600"})) == 60
    assert _retry_after(httpx.Response(429)) is None


async def test_limitador_pausa_todas_as_consultas_juntas():
    import asyncio
    import time

    from app.conectores.http import Limitador

    limitador = Limitador(2)
    limitador.pausar(0.2)
    inicio = time.monotonic()

    async def consulta():
        async with limitador:
            return time.monotonic() - inicio

    assert min(await asyncio.gather(consulta(), consulta(), consulta())) >= 0.19
