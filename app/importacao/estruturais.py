"""Cadastro do produto pelo CadastrosEstruturaisAPI (parâmetro cadastro_produto_api = estruturais).

Em vez de um POST só (SMProdutosAPI), vai um POST para cada parte, nesta ordem:
família → embalagens → divisão → categoria → fornecedor → lista de venda → produto → códigos (o I primeiro).

Família e produto vão sem número: o Consinco tira da sequência (S_SEQFAMILIA etc.) e devolve idFamilia / idProduto,
como a tela faz ao clicar em Incluir. Os dois levam o id do produto na origem em idFamiliaImportacaoERP /
idProdutoImportacaoERP, para o C5Facil achá-los de novo se a resposta se perder.

As partes não são uma transação: cada passo fica registrado na proposta e, antes de cada envio, o C5Facil consulta o
Consinco para ver se ele já está lá. Assim um passo nunca é repetido às cegas, e uma nova tentativa continua de
onde parou.
"""

import re
from collections.abc import Awaitable, Callable

from app.conectores.consinco import ROTAS_CADASTRO, SessaoConsinco
from app.conectores.erros import ErroConector, ResultadoIncerto, SessaoExpirada

PROCESSOS_FABRICACAO = {"S", "B", "F", "V", "I", "C", "M"}
# descricaoGenerica do POST /api/v1/Produto. Vai igual à descrição completa: o SMProdutos preenche assim sozinho
# (produto 11, docs/testes-postman), e o CadastrosEstruturais, sem o campo, deixa vazio (produto 17).
DESCRICAO_GENERICA_MAX = 120
EXPANDIR_FAMILIA = "familiaEmbalagem,familiaDivisao,familiaCategoria,familiaFornecedor,listaVenda"

# Situação de cada passo -> como aparece para o operador
SITUACOES = {"pendente": "a gravar", "falha": "recusado", "incerto": "sem resposta; o C5Facil confere antes"}

# CSTs: campo do dadosFamilia (SMProdutos) -> campo do POST /api/v1/Familia
CSTS = {"cstPISEntrada": "situacaoNfPis", "cstPISSaida": "situacaoNfPisSai",
        "cstCOFINSEntrada": "situacaoNfCofins", "cstCOFINSSaida": "situacaoNfCofinsSai"}


def id_importacao(chave: str) -> int | None:
    """O id do produto na origem vai em idFamiliaImportacaoERP / idProdutoImportacaoERP (só números)."""
    return int(chave) if str(chave).isdigit() else None


def _numero(texto, tipo=int):
    try:
        return tipo(str(texto).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None


def validar(campos: dict, params: dict, payload: dict) -> dict[str, str]:
    """O que só este método exige, além do que montar_payload já confere."""
    erros = {}
    if "dadosFamilia" in payload:
        # O limite do nome da família (35) e do complemento (15) valem nos dois métodos: ficam em montar_payload.
        faltando = []
        if str(params.get("familia_checa_peso") or "").strip().upper() not in ("S", "N", "E"):
            faltando.append("familia_checa_peso (S, N ou E)")
        if _numero(params.get("familia_fator_atendimento")) is None:
            faltando.append("familia_fator_atendimento (número inteiro)")
        if _numero(params.get("familia_margem_lucro"), float) is None:
            faltando.append("familia_margem_lucro (número)")
        if faltando:
            erros["familia_modo"] = (f"Para gravar pelo CadastrosEstruturais, corrija em Configurações: "
                                     f"{', '.join(faltando)}. Nada foi gravado.")
    if str(params.get("produto_processo_fabricacao") or "").strip().upper() not in PROCESSOS_FABRICACAO:
        erros["familia_modo"] = ("Para gravar pelo CadastrosEstruturais, preencha produto_processo_fabricacao em "
                                       "Configurações (S = Nenhum processo de produção). Nada foi gravado.")
    return erros


def _passo(parte: str, rotulo: str, corpo: dict) -> dict:
    return {"parte": parte, "rotulo": rotulo, "corpo": corpo, "situacao": "pendente"}


def montar_passos(chave: str, payload: dict, campos: dict, params: dict, id_fornecedor: int | None,
                  natureza: dict | None = None) -> list[dict]:
    """Converte a versão aprovada (no formato do SMProdutos, já validada) nos POSTs do CadastrosEstruturais.
    Função pura. `idFamilia` e `idProduto` com None são preenchidos na hora, com o número que o Consinco devolver.
    `natureza` é a natureza da receita já conferida no Consinco (natureza.aprovada), ou None."""
    erp = id_importacao(chave)
    passos = []
    dados = payload.get("dadosFamilia")
    if dados:
        familia = {
            "nomeFamilia": dados["familia"],
            "idMarca": dados.get("idMarca"),
            "pesavel": dados["pesavel"],
            "pmtDecimal": dados["permiteDecimal"],
            "pmtMultiplicacao": dados["permiteMultiplicacao"],
            "aliquotaIpi": 0,
            "checaPeso": str(params.get("familia_checa_peso") or "S").strip().upper(),
            "indVasilhame": dados["IndicadorVasilhame"],
            "codNbmsh": dados.get("codigoNBMSH"),
            "codCest": _numero(dados.get("cestCodigo")) if dados.get("cestCodigo") else None,
            **{estruturais: dados.get(smprodutos) for smprodutos, estruturais in CSTS.items()},
            "idFamiliaImportacaoERP": erp,
        }
        ipi = str(params.get("familia_ipi_conforme_ncm") or "").strip().upper()
        if ipi:  # vazio: não manda (o Consinco grava o padrão dele)
            familia["atualizNcmIpi"] = "S" if ipi == "S" else "N"
        if natureza:  # codNatRec = código como número ("004" vira 4); seqNatRec = idItem da tabela auxiliar
            familia["codNatRec"] = int(natureza["valor"])
            familia["seqNatRec"] = natureza["id_item"]
        passos.append(_passo("familia", f"Família {dados['familia']}",
                             {k: v for k, v in familia.items() if v is not None}))

        for emb in dados["embalagem"]:
            passos.append(_passo("embalagem", f"Embalagem {emb['SiglaEmbalagem']} com {emb['QtdEmbalagem']}", {
                "idFamilia": None, "qtdPorEmbalagem": emb["QtdEmbalagem"], "embalagem": emb["SiglaEmbalagem"],
                "qtdUnidEmbalagem": emb["QtdUnitEmbalagem"], "status": emb["Status"],
                # Sem peso nem medidas no VF; as famílias criadas pelo SMProdutos também ficam com 0.
                "pesoBruto": 0, "pesoLiquido": 0, "altura": 0, "largura": 0, "profundidade": 0,
            }))

        div = dados["divisoes"][0]
        passos.append(_passo("divisao", f"Divisão {div['numeroDivisao']} (origem {campos['origem']})", {
            "idFamilia": None, "idDivisao": div["numeroDivisao"], "padraoEmbCompra": div["embalagemCompraPadrao"],
            "idComprador": div["idComprador"], "idTributacao": div["numeroTributacao"],
            "finalidadeFamilia": div["finalidadeFamilia"], "formaAbastecimento": div["formaAbastecimento"],
            "codOrigemTrib": campos["origem"],
            "fatorAtendimento": _numero(params.get("familia_fator_atendimento")),
            "margemLucroDivisao": _numero(params.get("familia_margem_lucro"), float),
        }))
        if div.get("idCategoria"):
            passos.append(_passo("categoria", f"Categoria {div['idCategoria']}", {
                "idFamilia": None, "idCategoria": div["idCategoria"], "nroDivisao": div["numeroDivisao"], "status": "A",
            }))
        cnpj = dados["fornecedores"][0]["cnpj"]
        passos.append(_passo("fornecedor", f"Fornecedor {id_fornecedor} (CNPJ {cnpj})", {
            "idFamilia": None, "idFornecedor": id_fornecedor, "principal": "S",
        }))
        lista = str(params.get("familia_lista_venda") or "").strip()
        if lista:
            status = str(params.get("familia_lista_venda_status") or "").strip().upper()
            passos.append(_passo("lista_venda", f"Lista de venda {lista} ({status})", {
                "idFamilia": None, "idLista": int(lista), "status": status,
            }))

    produto = {
        "idFamilia": payload.get("seqFamilia"),
        "descricaoCompleta": payload["descricaoCompleta"],
        "descricaoGenerica": payload["descricaoCompleta"][:DESCRICAO_GENERICA_MAX],
        "descricaoReduzida": payload["descricaoReduzida"],
        "processoFabricacao": str(params.get("produto_processo_fabricacao") or "").strip().upper(),
    }
    if payload.get("complemento"):
        produto["complemento"] = payload["complemento"]
    if erp is not None:
        produto["idProdutoImportacaoERP"] = erp
    passos.append(_passo("produto", f"Produto {payload['descricaoCompleta']}", produto))

    for c in sorted(payload["codigos"], key=lambda c: c["TipoCodigo"] != "I"):  # o I (a chave) primeiro
        passos.append(_passo("codigo", f"Código {c['TipoCodigo']} {c['CodigoAcesso']}", corpo_do_codigo(c)))
    return passos


def corpo_do_codigo(c: dict) -> dict:
    """Um código do payload (formato do SMProdutos) no corpo do POST /api/v1/Produto/produto-codigo. idProduto e
    idFamilia são preenchidos na hora do envio. O código do fornecedor (F) leva só a raiz do CNPJ, como a tela grava."""
    corpo = {"idProduto": None, "idFamilia": None, "codigoAcesso": c["CodigoAcesso"], "tipoCodigo": c["TipoCodigo"],
             "qtdPorEmbalagem": c["QtdEmbalagem"], "indUtilVenda": c["IndUtilVenda"]}
    if c.get("CNPJFornecedor"):
        corpo["cgcFornecedor"] = raiz_cnpj(c["CNPJFornecedor"])
    return corpo


def aproveitar_anterior(passos: list[dict], anterior: dict | None, payload: dict) -> dict:
    """Numa nova aprovação, o que a tentativa anterior já gravou continua gravado e não é enviado de novo."""
    estado = {"passos": passos, "seq_familia": payload.get("seqFamilia"), "id_produto": None}
    if not anterior or anterior.get("metodo") != "estruturais":
        return estado
    feitos = {p["rotulo"] if p["parte"] != "familia" else "familia": p
              for p in anterior.get("passos") or [] if p.get("situacao") == "gravado"}
    familia_nova = any(p["parte"] == "familia" for p in passos)
    if familia_nova and "familia" in feitos:
        estado["seq_familia"] = anterior.get("seq_familia")
    if estado["seq_familia"] != anterior.get("seq_familia"):
        return estado  # outra família: nada da tentativa anterior vale
    for passo in passos:
        if (passo["rotulo"] if passo["parte"] != "familia" else "familia") in feitos:
            passo["situacao"] = "gravado"
    if any(p["parte"] == "produto" and p["situacao"] == "gravado" for p in passos):
        estado["id_produto"] = anterior.get("id_produto")
    return estado


def iniciado(aprovada: dict | None) -> bool:
    """Algum passo já foi gravado (ou pode ter sido) pelo CadastrosEstruturais."""
    return bool(aprovada) and aprovada.get("metodo") == "estruturais" and any(
        p.get("situacao") in ("gravado", "incerto") for p in aprovada.get("passos") or [])


def pendentes(aprovada: dict | None) -> dict[str, str]:
    """{passo: situação} do que ainda falta gravar."""
    return {p["rotulo"]: SITUACOES.get(p["situacao"], p["situacao"])
            for p in (aprovada or {}).get("passos") or [] if p.get("situacao") != "gravado"}


def _num(valor):
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _ja_na_familia(familia: dict, parte: str, corpo: dict) -> bool:
    if parte == "embalagem":
        return any(_num(e.get("qtdPorEmbalagem")) == _num(corpo["qtdPorEmbalagem"])
                   for e in familia.get("familiaEmbalagem") or [])
    if parte == "divisao":
        return any(d.get("idDivisao") == corpo["idDivisao"] for d in familia.get("familiaDivisao") or [])
    if parte == "categoria":
        return any(c.get("idCategoria") == corpo["idCategoria"] and c.get("nroDivisao") == corpo["nroDivisao"]
                   for c in familia.get("familiaCategoria") or [])
    if parte == "fornecedor":
        return any(f.get("idFornecedor") == corpo["idFornecedor"] for f in familia.get("familiaFornecedor") or [])
    if parte == "lista_venda":
        return any(lv.get("idLista") == corpo["idLista"] and lv.get("status") == corpo["status"]
                   for lv in familia.get("listaVenda") or [])
    return False


def _conflito_na_familia(familia: dict, parte: str, corpo: dict) -> str | None:
    if parte == "lista_venda":
        for lv in familia.get("listaVenda") or []:
            if lv.get("idLista") == corpo["idLista"]:
                return (f"a família já tem a lista {corpo['idLista']} com status {lv.get('status')}, e não "
                        f"{corpo['status']}; troque o Mix na tela de família do Consinco")
    return None


def raiz_cnpj(cnpj: str) -> str:
    """Os 8 primeiros dígitos do CNPJ (com os zeros da frente), como o Consinco grava o fornecedor do código F."""
    return re.sub(r"\D", "", cnpj or "").zfill(14)[:8]


def _mesma_raiz(a, b) -> bool:
    """O Consinco devolve a raiz do CNPJ como número, sem os zeros da frente ("8799547" = "08799547")."""
    return int(re.sub(r"\D", "", str(a or "")) or 0) == int(re.sub(r"\D", "", str(b or "")) or 0)


async def codigo_no_consinco(consinco: SessaoConsinco, corpo: dict, id_produto) -> tuple[bool, str | None]:
    """Consulta o código antes do POST. Devolve (já está neste produto?, conflito com outro produto)."""
    achados = await consinco.codigos_de_acesso(corpo["codigoAcesso"], corpo["tipoCodigo"])
    if corpo.get("cgcFornecedor"):  # o mesmo código pode ser de outro produto em outro fornecedor
        achados = [a for a in achados if _mesma_raiz(a.get("cgcFornecedor"), corpo["cgcFornecedor"])]
    if any(a.get("idProduto") == id_produto for a in achados):
        return True, None
    if achados:
        return False, (f"o código {corpo['codigoAcesso']} ({corpo['tipoCodigo']}) já é do produto "
                       f"{achados[0].get('idProduto')} no Consinco")
    return False, None


async def _ja_no_consinco(consinco: SessaoConsinco, estado: dict, passo: dict, chave: str,
                          familia: dict | None) -> tuple[bool, str | None, dict | None]:
    """Consulta o Consinco antes de enviar o passo. Devolve (já está lá?, conflito, família lida)."""
    parte, corpo, erp = passo["parte"], passo["corpo"], id_importacao(chave)
    if parte == "familia":
        achada = await consinco.familia_por_importacao_erp(erp, expandir=EXPANDIR_FAMILIA) if erp is not None else None
        if achada:
            estado["seq_familia"] = achada.get("idFamilia")
            return True, None, achada
        if passo["situacao"] == "incerto" and erp is None:
            return False, ("não dá para conferir se a família foi criada (o código da origem não é número); "
                           "confira na tela do Consinco"), familia
        return False, None, familia
    if parte == "produto":
        achado = await consinco.produto_por_importacao_erp(erp) if erp is not None else None
        if achado:
            estado["id_produto"] = achado.get("idProduto")
            return True, None, familia
        if passo["situacao"] == "incerto" and erp is None:
            return False, ("não dá para conferir se o produto foi criado (o código da origem não é número); "
                           "confira na tela do Consinco"), familia
        return False, None, familia
    if parte == "codigo":
        return (*await codigo_no_consinco(consinco, corpo, estado["id_produto"]), familia)
    if familia is None:
        familia = await consinco.familia(estado["seq_familia"], expandir=EXPANDIR_FAMILIA) or {}
    if _ja_na_familia(familia, parte, corpo):
        return True, None, familia
    return False, _conflito_na_familia(familia, parte, corpo), familia


async def executar(consinco: SessaoConsinco, estado: dict, chave: str, referencia: str,
                   salvar: Callable[[], Awaitable[None]]) -> str | None:
    """Grava, na ordem, os passos que faltam. Para no primeiro que não der certo e devolve o motivo (None = tudo
    gravado). `estado` (passos, seq_familia, id_produto) é atualizado e salvo depois de cada passo."""
    familia = None  # família lida do Consinco nesta rodada (embalagens, divisões, ...)
    for passo in estado["passos"]:
        if passo["situacao"] == "gravado":
            continue
        try:
            ja_esta, conflito, familia = await _ja_no_consinco(consinco, estado, passo, chave, familia)
            if ja_esta:
                passo["situacao"] = "gravado"
                passo.pop("erro", None)
                await salvar()
                continue
            if conflito:
                passo["situacao"], passo["erro"] = "falha", conflito
                await salvar()
                return f"{passo['rotulo']}: {conflito}"
            corpo = dict(passo["corpo"])
            if "idFamilia" in corpo and corpo["idFamilia"] is None:
                corpo["idFamilia"] = estado["seq_familia"]
            if "idProduto" in corpo:
                corpo["idProduto"] = estado["id_produto"]
            resposta = await consinco.incluir_cadastro(passo["parte"], corpo, referencia=referencia)
        except SessaoExpirada:
            await salvar()
            raise
        except ResultadoIncerto as e:
            passo["situacao"], passo["erro"] = "incerto", e.mensagem
            await salvar()
            return f"{passo['rotulo']}: {e.mensagem}"
        except ErroConector as e:
            passo["situacao"], passo["erro"] = "falha", e.mensagem
            await salvar()
            return f"{passo['rotulo']}: {e.mensagem}"

        resposta = resposta if isinstance(resposta, dict) else {}
        if passo["parte"] in ("familia", "produto"):
            campo = "idFamilia" if passo["parte"] == "familia" else "idProduto"
            numero = resposta.get(campo)
            if not numero:
                passo["situacao"] = "incerto"
                passo["erro"] = f"o Consinco aceitou, mas não devolveu o {campo}; o C5Facil confere antes de repetir"
                await salvar()
                return f"{passo['rotulo']}: {passo['erro']}"
            if passo["parte"] == "familia":
                estado["seq_familia"] = numero
                familia = {"idFamilia": numero}  # recém-criada: nada nela ainda
            else:
                estado["id_produto"] = numero
        passo["situacao"] = "gravado"
        passo.pop("erro", None)
        await salvar()
    return None


def resumo_payload(passos: list[dict]) -> list[dict]:
    """O que aparece em "O que foi enviado ao Consinco": a rota e o corpo de cada POST, na ordem."""
    return [{"POST": f"CadastrosEstruturaisAPI/api/v1/{ROTAS_CADASTRO[p['parte']]}", **p["corpo"]} for p in passos]
