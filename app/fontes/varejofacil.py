import re

from app.conectores.erros import ErroConector, FalhaGeral
from app.conectores.varejofacil import VarejoFacil
from app.fontes.base import ItemFonte

def _digitos(texto) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def _ean(codigo: str) -> str:
    """O VF guarda o EAN-13 com um zero à esquerda (GTIN-14); o Consinco usa os 13 dígitos."""
    return codigo[1:] if len(codigo) == 14 and codigo.startswith("0") else codigo


def _numero(valor, padrao: float = 1) -> float:
    try:
        return float(valor)
    except (TypeError, ValueError):
        return padrao


def _natureza(valor) -> str:
    """naturezaDeImpostoFederalId: apesar do nome, é o código da natureza da receita (918), não o id da lista do VF
    (docs/testes-postman/varejofacil_get_natureza-impostos-federais.txt). 0 = não tem (produtos de CST 01)."""
    texto = str(valor if valor is not None else "").strip()
    return str(int(texto)) if texto.isdigit() and int(texto) else ""


def _dados_fornecedor(f: dict) -> dict:
    e = f.get("endereco") or {}
    return {
        "nome": (f.get("nome") or "").strip(),
        "fantasia": (f.get("fantasia") or "").strip(),
        "documento": _digitos(f.get("numeroDoDocumento")),
        "tipo_pessoa": "F" if f.get("tipoDePessoa") == "FISICA" else "J",
        "inscricao_estadual": (f.get("numeroDeIdentificacao") or "").strip(),
        "contribuinte_icms": f.get("tipoContribuinte") == "CONTRIBUINTE",
        "produtor_rural": bool(f.get("produtorRural")),
        "tipo_fornecedor": f.get("tipoDeFornecedor") or "",
        "cidade": (e.get("municipio") or "").strip(),
        "uf": (e.get("uf") or "").strip(),
        "bairro": (e.get("bairro") or "").strip(),
        "logradouro": (e.get("logradouro") or "").strip(),
        "numero": (e.get("numero") or "").strip(),
        "complemento": (e.get("complemento") or "").strip(),
        "cep": _digitos(e.get("cep")),
        "email": (f.get("email") or "").strip(),
    }


# Campos do produto no VF mostrados como estão no JSON, só para conferência (ItemFonte.detalhes).
DETALHES = ("codigoInterno", "foraDeLinha", "dataInclusao", "dataAlteracao")
NOTAS_POR_FORNECEDOR = 10  # as mais antigas ainda são achadas nos XMLs pela referência e pelo código de barras


def _nota_de_entrada(nota: dict, produto_id: str) -> dict:
    item = next((i for i in nota.get("itens") or [] if str(i.get("produtoId")) == str(produto_id)), {})
    return {
        "chave": _digitos(nota["chaveDaNfe"]),
        "numero": str(nota.get("numeroNota") or ""),
        "serie": str(nota.get("serie") or ""),
        "data_emissao": str(nota.get("dataEmissao") or "")[:10],
        "data_entrada": str(nota.get("dataOperacao") or "")[:10],
        "situacao": nota.get("situacao") or "",
        "fornecedor_id": nota.get("fornecedorId"),
        "fornecedor": (nota.get("descricaoDaPessoa") or "").strip(),
        "documento": _digitos(nota.get("documentoDaPessoa")),
        "item": {
            "sequencial": item.get("sequencial"),
            "descricao": (item.get("produtoDescricao") or "").strip(),
            "quantidade": item.get("quantidade"),
            "unidade": item.get("unidadeDeMedida") or "",
            "por_unidade": item.get("quantidadeDeItensNaUnidade"),
        },
    }


def notas_por_fornecedor(notas: list[dict], produto_id: str, limite: int = NOTAS_POR_FORNECEDOR) -> list[dict]:
    """As notas de entrada mais recentes de cada fornecedor, com chave de NF-e, no formato de ItemFonte.entradas.
    A mais recente primeiro; as efetivadas antes das pendentes de entrega (sem data de entrada). O VF não ordena (o
    sort não foi testado), então a ordem é feita aqui."""
    com_chave = sorted((n for n in notas if len(_digitos(n.get("chaveDaNfe"))) == 44), reverse=True,
                       key=lambda n: (n.get("situacao") == "EFETIVADA", str(n.get("dataOperacao") or ""),
                                      str(n.get("dataEmissao") or ""), n.get("id") or 0))
    escolhidas, por_fornecedor = [], {}
    for nota in com_chave:
        quem = nota.get("fornecedorId") or _digitos(nota.get("documentoDaPessoa"))
        por_fornecedor[quem] = por_fornecedor.get(quem, 0) + 1
        if por_fornecedor[quem] <= limite:
            escolhidas.append(_nota_de_entrada(nota, produto_id))
    return escolhidas


class FonteVarejoFacil:
    nome = "varejofacil"
    rotulo = "Varejo Fácil"

    def __init__(self, vf: VarejoFacil, loja_preco: int = 1):
        self.vf = vf
        self.loja_preco = loja_preco
        # Fornecedor e impostos se repetem entre os produtos de uma lista: lê cada um uma vez só
        # (a fonte é criada a cada lista, então nada fica velho).
        self._lidos: dict[tuple, dict] = {}

    async def _uma_vez(self, tipo: str, ident, ler) -> dict:
        chave = (tipo, ident)
        if chave not in self._lidos:
            self._lidos[chave] = await ler(ident) or {}
        return self._lidos[chave]

    async def ler_item(self, chave: str) -> ItemFonte | None:
        p = await self.vf.produto(chave)
        if not p:
            return None
        # O VF acha o produto também pelo id com zeros na frente ("00000000029554", como sai no relatório), mas a
        # chave entre os sistemas é o id sem zeros, como o VF devolve.
        chave = str(p.get("id") or chave)

        eans, outros = [], []
        for c in await self.vf.codigos_auxiliares(chave):
            codigo = str(c.get("id") or "").strip()
            fator = _numero(c.get("fator"))
            if not codigo:
                continue
            # Todo código da unidade (EAN ou LITERAL) vai para o Consinco como código de venda. Os de caixa (fator > 1)
            # pedem uma embalagem com essa quantidade e ficam só como informação.
            if fator != 1:
                outros.append(f"{codigo} (embalagem com {fator:g})")
            elif codigo.isdigit():
                eans.append(_ean(codigo))
            else:
                outros.append(f"{codigo} (tem letras)")

        item = ItemFonte(
            chave=chave,
            descricao=(p.get("descricao") or "").strip(),
            descricao_reduzida=(p.get("descricaoReduzida") or "").strip(),
            eans=list(dict.fromkeys(eans)),
            outros_codigos=outros,
            unidade=(p.get("unidadeDeVenda") or "").strip().upper(),
            unidade_compra=(p.get("unidadeDeCompra") or "").strip().upper(),
            qtd_compra=_numero(p.get("itensEmbalagem")),
            pesavel=bool(p.get("enviaBalanca")) or (p.get("unidadeDeVenda") or "").upper() == "KG",
            ncm=_digitos(p.get("ncmId")),
            cest=_digitos(p.get("cest")),
            natureza_receita=_natureza(p.get("naturezaDeImpostoFederalId")),
            # A origem da mercadoria não vem do tabelaA: a loja não trabalha com importados, então vale sempre o
            # origem_padrao (0). Exceção se ajusta à mão na tela do Consinco.
            # A marca do VF não é lida: a família nova vai sempre com marca_padrao (SEM MARCA).
            detalhes={k: p.get(k) for k in DETALHES if p.get(k) not in (None, "")},
        )

        # O fornecedor não vem no produto: fica na lista de fornecedores do produto, e o principal vem primeiro.
        vinculos = sorted(await self.vf.fornecedores_do_produto(chave), key=lambda v: v.get("nivel") != "PRINCIPAL")
        if vinculos and vinculos[0].get("fornecedorId"):
            fornecedor = await self._uma_vez("fornecedor", vinculos[0]["fornecedorId"], self.vf.fornecedor)
            item.fornecedor_dados = _dados_fornecedor(fornecedor)
            item.fornecedor_cnpj = item.fornecedor_dados["documento"]
            item.fornecedor_nome = item.fornecedor_dados["nome"] or item.fornecedor_dados["fantasia"]
        # Todos os fornecedores da lista, para a proposta mostrar a nota mais recente de cada um (app/nfe). Um
        # fornecedor pode ter mais de uma referência (código do produto nele).
        listados: dict = {}
        for v in vinculos:
            if not v.get("fornecedorId"):
                continue
            if v["fornecedorId"] not in listados:
                cadastro = _dados_fornecedor(await self._uma_vez("fornecedor", v["fornecedorId"], self.vf.fornecedor))
                listados[v["fornecedorId"]] = {"id": v["fornecedorId"], "documento": cadastro["documento"],
                                               "nome": cadastro["nome"] or cadastro["fantasia"], "principal": False,
                                               "referencias": []}
            f = listados[v["fornecedorId"]]
            f["principal"] = f["principal"] or v.get("nivel") == "PRINCIPAL"
            if str(v.get("referencia") or "").strip():
                f["referencias"].append({"codigo": str(v["referencia"]).strip(), "unidade": v.get("unidade") or "",
                                         "quantidade": v.get("quantidade")})
        item.entradas = {"fornecedores": list(listados.values()), "notas": []}
        # Código no fornecedor principal: com mais de uma referência, a da embalagem de compra do produto.
        if vinculos and vinculos[0].get("fornecedorId") in listados:
            referencias = listados[vinculos[0]["fornecedorId"]]["referencias"]
            escolhida = next((r for r in referencias if _numero(r["quantidade"]) == item.qtd_compra),
                             referencias[0] if referencias else None)
            item.codigo_fornecedor = escolhida["codigo"] if escolhida else ""
            if item.codigo_fornecedor:
                item.detalhes["referencia no fornecedor"] = item.codigo_fornecedor
        # PIS e COFINS: o produto só traz os ids; os CSTs ficam no cadastro de impostos federais, por tabela.
        for ref in p.get("itensImpostosFederais") or []:
            if not ref.get("id"):
                continue
            imposto = await self._uma_vez("imposto_federal", str(ref["id"]), self.vf.imposto_federal)
            tipo = imposto.get("tipoImposto")
            if tipo in ("PIS", "COFINS") and tipo not in item.impostos_federais:
                item.impostos_federais[tipo] = {
                    "id": str(ref["id"]),
                    "descricao": (imposto.get("descricao") or "").strip(),
                    "tabelas": {chave.removeprefix("impostoFederal"): valor for chave, valor in imposto.items()
                                if chave.startswith("impostoFederal") and isinstance(valor, dict)},
                }
        # A família do VF não é usada: ela só agrupa produtos parecidos e não é a família do Consinco.
        item.preco = await self.preco(item.chave)
        # Notas de entrada: a chave da NF-e leva ao XML (dados do fornecedor). Se a consulta falhar, a proposta
        # continua e só avisa; os XMLs ainda são procurados pela referência e pelo código de barras.
        try:
            item.entradas["notas"] = notas_por_fornecedor(await self.vf.notas_de_entrada(item.chave), item.chave)
        except FalhaGeral:
            raise
        except ErroConector as e:
            item.entradas["erro"] = e.mensagem
        return item

    async def chave_do_produto(self, codigo: str) -> str | None:
        """O id do produto no VF, se o código é o id (também com zeros na frente). None se não é."""
        if not str(codigo).strip().isdigit():
            return None
        p = await self.vf.produto(codigo.strip())
        return str(p["id"]) if p and p.get("id") is not None else None

    async def chaves_por_codigo(self, codigo: str) -> list[str]:
        codigo = codigo.strip()
        # O VF guarda os códigos numéricos com zeros à esquerda até 14 dígitos (EAN-13 "0789...", LITERAL
        # "00000000043569"); procura como foi digitado e também completado com zeros.
        variantes = [codigo] + ([codigo.zfill(14)] if codigo.isdigit() and len(codigo) < 14 else [])
        donos = []
        for variante in variantes:
            donos += [str(c["produtoId"]) for c in await self.vf.codigos_auxiliares_por_codigo(variante)
                      if c.get("produtoId") is not None]
        return list(dict.fromkeys(donos))

    async def preco(self, chave: str) -> float | None:
        p = await self.vf.preco(chave, self.loja_preco) if str(chave).isdigit() else None
        return float(p["precoVenda1"]) if p and p.get("precoVenda1") is not None else None
