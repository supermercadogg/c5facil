import re

from app.conectores.varejofacil import VarejoFacil
from app.fontes.base import ItemFonte, PrecoFonte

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


class FonteVarejoFacil:
    nome = "varejofacil"
    rotulo = "Varejo Fácil"

    def __init__(self, vf: VarejoFacil, loja_preco: int = 1):
        self.vf = vf
        self.loja_preco = loja_preco
        # Fornecedor, família e marca se repetem entre os produtos de uma lista: lê cada um uma vez só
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
            chave=str(p.get("id") or chave),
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
            # A origem da mercadoria não vem do tabelaA: a loja não trabalha com importados, então vale sempre o
            # origem_padrao (0). Exceção se ajusta à mão na tela do Consinco.
            marca_fonte=str(p.get("marcaId") or ""),
            familia_fonte=str(p.get("familiaId") or ""),
            detalhes={
                k: p.get(k)
                for k in ("codigoInterno", "tabelaA", "secaoId", "grupoId", "subgrupoId", "pesoBruto", "pesoLiquido", "foraDeLinha",
                          "dataInclusao", "dataAlteracao")
                if p.get(k) not in (None, "")
            },
        )

        if p.get("marcaId"):
            marca = await self._uma_vez("marca", p["marcaId"], self.vf.marca)
            item.marca_nome = marca.get("descricao") or ""
        # O fornecedor não vem no produto: fica na lista de fornecedores do produto, e o principal vem primeiro.
        vinculos = sorted(await self.vf.fornecedores_do_produto(chave), key=lambda v: v.get("nivel") != "PRINCIPAL")
        if vinculos and vinculos[0].get("fornecedorId"):
            fornecedor = await self._uma_vez("fornecedor", vinculos[0]["fornecedorId"], self.vf.fornecedor)
            item.fornecedor_dados = _dados_fornecedor(fornecedor)
            item.fornecedor_cnpj = item.fornecedor_dados["documento"]
            item.fornecedor_nome = item.fornecedor_dados["nome"] or item.fornecedor_dados["fantasia"]
            if vinculos[0].get("referencia"):
                item.detalhes["referencia no fornecedor"] = vinculos[0]["referencia"]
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
        if p.get("familiaId"):
            familia = await self._uma_vez("familia", p["familiaId"], self.vf.familia)
            item.familia_nome = (familia.get("descricao") or "").strip()
            item.familia_irmaos = [str(i) for i in familia.get("produtosIds") or [] if str(i) != item.chave]
        return item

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

    async def preco(self, chave: str, eans: list[str]) -> PrecoFonte | None:
        p = await self.vf.preco(chave, self.loja_preco) if str(chave).isdigit() else None
        if p and p.get("precoVenda1") is not None:
            return PrecoFonte(chave=str(chave), preco=float(p["precoVenda1"]), achado_por="transicao")
        # O VF guarda o EAN-13 com zero à esquerda; procura das duas formas.
        variantes = [v for ean in eans for v in ([ean, "0" + ean] if len(ean) == 13 else [ean])]
        for ean in variantes:
            produto_id = await self.vf.produto_id_por_ean(ean)
            if produto_id:
                p = await self.vf.preco(produto_id, self.loja_preco)
                if p and p.get("precoVenda1") is not None:
                    return PrecoFonte(chave=str(produto_id), preco=float(p["precoVenda1"]), achado_por="ean")
        return None
