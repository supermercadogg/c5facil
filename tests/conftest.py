"""Servidores falsos do VF e do Consinco (httpx.MockTransport). Os testes nunca chamam os sistemas de verdade."""

import copy
import json
from urllib.parse import parse_qs

import httpx
import pytest

from app import db
from app.auditoria import AuditorBanco
from app.conectores.consinco import Consinco
from app.conectores.varejofacil import VarejoFacil
from app.parametros import semear

VF_URL = "https://vf.teste/api"
AUTH = "https://consinco.teste/AuthenticationServer"
CAD = "https://consinco.teste/CadastrosEstruturaisAPI"
PROD = "https://consinco.teste/SMProdutosAPI"
PREC = "https://consinco.teste/PrecificacaoAPI"


class FakeVF:
    def __init__(self):
        self.produtos: dict[str, dict] = {}
        self.codigos: dict[str, list[dict]] = {}
        self.vinculos: dict[str, list[dict]] = {}  # fornecedores de cada produto
        self.familias: dict[str, dict] = {}
        self.fornecedores: dict[str, dict] = {}
        self.impostos: dict[str, dict] = {}  # /v1/fiscal/impostos-federais/{id}
        self.precos: list[dict] = []
        self.notas: list[dict] = []  # /v1/compra/notas-fiscais (notas de compra, com os itens)
        self.requisicoes: list[httpx.Request] = []
        self.falhas_antes: int = 0  # quantas leituras respondem 503 antes de funcionar
        self.limite_antes: int = 0  # quantas leituras respondem 429 (consultas demais) antes de funcionar

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requisicoes.append(req)
        if self.falhas_antes:
            self.falhas_antes -= 1
            return httpx.Response(503)
        if self.limite_antes and req.method == "GET":
            self.limite_antes -= 1
            return httpx.Response(429, text="Too Many Requests")
        caminho = req.url.path.removeprefix("/api")
        q = req.url.params.get("q", "")
        if req.method == "POST" and caminho == "/auth":
            return httpx.Response(200, json={"accessToken": "tok-vf"})
        partes = caminho.strip("/").split("/")
        if caminho.startswith("/v1/produto/produtos/") and caminho.endswith("/codigos-auxiliares"):
            return httpx.Response(200, json={"items": self.codigos.get(partes[3], []), "total": 0})
        if caminho.startswith("/v1/produto/produtos/") and caminho.endswith("/fornecedores"):
            return httpx.Response(200, json={"items": self.vinculos.get(partes[3], []), "total": 0})
        if caminho.startswith("/v1/produto/produtos/"):
            # Como o VF real: acha também pelo id com zeros na frente (ex.: 00000000029554), e devolve o id sem eles.
            p = self.produtos.get(partes[3]) or self.produtos.get(partes[3].lstrip("0"))
            return httpx.Response(200, json=p) if p else httpx.Response(404)
        if caminho == "/v1/produto/codigos-auxiliares":
            ean = q.removeprefix("id==")
            achados = [c for cs in self.codigos.values() for c in cs if c["id"] == ean]
            return httpx.Response(200, json={"items": achados, "total": len(achados)})
        if caminho.startswith("/v1/produto/familias/"):
            f = self.familias.get(partes[3])
            return httpx.Response(200, json=f) if f else httpx.Response(404)
        if caminho.startswith("/v1/pessoa/fornecedores/"):
            f = self.fornecedores.get(partes[3])
            return httpx.Response(200, json=f) if f else httpx.Response(404)
        if caminho.startswith("/v1/fiscal/impostos-federais/"):
            f = self.impostos.get(partes[3])
            return httpx.Response(200, json=f) if f else httpx.Response(404)
        if caminho == "/v1/compra/notas-fiscais":
            # Como no VF (30/11/2026): q=itens.produtoId=={id};tipoDeOperacao==ENTRADA
            filtros = dict(t.split("==") for t in q.split(";") if "==" in t)
            achadas = [n for n in self.notas
                       if n.get("tipoDeOperacao") == filtros.get("tipoDeOperacao", n.get("tipoDeOperacao"))
                       and any(str(i.get("produtoId")) == filtros.get("itens.produtoId") for i in n.get("itens", []))]
            return httpx.Response(200, json={"start": 0, "count": len(achadas), "total": len(achadas), "items": achadas})
        if caminho == "/v1/produto/precos":
            filtros = dict(t.split("==") for t in q.split(";") if "==" in t)
            achados = [p for p in self.precos if all(str(p.get(k)) == v for k, v in filtros.items())]
            return httpx.Response(200, json={"items": achados, "total": len(achados)})
        return httpx.Response(404)


class FakeConsinco:
    def __init__(self):
        self.codigos: list[dict] = []  # {idProduto, idFamilia, codigoAcesso, tipoCodigo}
        # A família 55 já existe (os testes de "família existente" usam ela).
        self.familias: dict[int, dict] = {55: {"idFamilia": 55, "nomeFamilia": "OLEO DE SOJA"}}
        self.marcas: list[dict] = [{"idMarca": 1, "nomeMarca": "SEM MARCA", "status": "A", "tipoMarca": "N"},
                                   {"idMarca": 2, "nomeMarca": "NESTLE", "status": "A", "tipoMarca": "N"}]
        self.tributacoes: list[dict] = [{"idTributacao": 999, "descricao": "A DEFINIR", "status": "A"},
                                        {"idTributacao": 1, "descricao": "TRIBUTADO 18%", "status": "A"}]
        self.precos: dict[int, list[dict]] = {}
        self.fornecedores: list[dict] = []  # formato do GET /api/v1/Fornecedor
        self.pessoas: list[dict] = []  # formato do GET /api/v1/Pessoa
        self.requisicoes: list[httpx.Request] = []
        self.resposta_post: httpx.Response | Exception | None = None
        self.resposta_patch: httpx.Response | Exception | None = None  # PATCH da divisão da família
        self.resposta_patch_familia: httpx.Response | Exception | None = None
        self.resposta_lista: httpx.Response | Exception | None = None  # POST /Familia/lista-venda
        self.resposta_preco: httpx.Response | Exception | None = None
        self.resposta_ler_preco: httpx.Response | None = None  # GET precos-produtos
        self.aplica_preco = True  # False: aceita, mas a consulta continua com o preço antigo
        self.proximo_log_preco = 500
        self.proximo_produto = 1000
        self.proxima_pessoa = 1300
        self.proxima_familia = 110
        self.produtos: list[dict] = []  # criados pelo POST /api/v1/Produto (CadastrosEstruturais)
        # Resposta forçada para o próximo POST de uma rota do CadastrosEstruturais (ex.: "Familia/divisao"); vale uma vez.
        self.uma_vez: dict[str, httpx.Response | Exception] = {}
        # Cadastro de NCM do Consinco ({digitos: status}). None = todo NCM consultado existe e está ativo.
        self.ncms: dict[str, str] | None = None
        self.tabelas_pis_cofins: list[dict] = copy.deepcopy(TABELAS_PIS_COFINS)
        # True: o PATCH do atualizNcmIpi dá 400, como no Consinco 26.01.37 (os outros campos da família funcionam).
        self.recusa_patch_ipi = False

    def adicionar_pessoa(self, documento: str, nome: str, *, fornecedor: bool) -> int:
        self.proxima_pessoa += 1
        pessoa = {"idPessoa": self.proxima_pessoa, "nomeRazaoSocial": nome,
                  "numeroCPFCNPJ": documento[:-2], "digitoCPFCNPJ": int(documento[-2:])}
        self.pessoas.append({**pessoa, "cpfcnpj": documento})
        if fornecedor:
            self.fornecedores.append({"idFornecedor": self.proxima_pessoa, "fornecedor": nome, "pessoa": pessoa})
        return self.proxima_pessoa

    @property
    def escritas(self) -> list[httpx.Request]:
        return [r for r in self.requisicoes if r.method != "GET" and "/auth/" not in r.url.path]

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requisicoes.append(req)
        url = str(req.url).split("?")[0]
        p = {k: v[0] for k, v in parse_qs(req.url.query.decode()).items()}
        if url == f"{AUTH}/api/v1/auth/login":
            corpo = json.loads(req.content)
            if corpo["password"] != "certa":
                return httpx.Response(400, json={"message": "invalid"})
            return httpx.Response(200, json={"<accessToken>k__BackingField": "tok-c5", "<expiresIn>k__BackingField": "3600",
                                             "<name>k__BackingField": "Fulano"})
        rota_cad = url.removeprefix(f"{CAD}/api/v1/")
        if req.method == "POST" and rota_cad in self.uma_vez:
            forcada = self.uma_vez.pop(rota_cad)
            if isinstance(forcada, Exception):
                raise forcada
            return forcada
        if req.method == "POST" and rota_cad in ("Familia", "Produto", "Produto/produto-codigo"):
            return {"Familia": self._familia_nova, "Produto": self._produto_novo,
                    "Produto/produto-codigo": self._codigo_novo}[rota_cad](json.loads(req.content))
        if req.method == "POST" and rota_cad in LISTAS_DA_FAMILIA:
            return self._na_familia(LISTAS_DA_FAMILIA[rota_cad], json.loads(req.content))
        if url == f"{CAD}/api/v1/Produto" and req.method == "GET" and "DescricaoCompleta" in p:
            # Filtro ainda não testado no Postman: aqui, o pior caso razoável ("contém", sem diferença de maiúscula).
            achados = [x for x in self.produtos if p["DescricaoCompleta"].upper() in str(x.get("descricaoCompleta")).upper()]
            return httpx.Response(200, json={"hasNext": False, "items": achados})
        if url == f"{CAD}/api/v1/Produto" and req.method == "GET" and "IdProdutoImportacaoErp" not in p:
            return self._pagina(self.produtos, p)  # lista paginada, sem filtro (listagem)
        if url == f"{CAD}/api/v1/Produto" and req.method == "GET":
            achados = [x for x in self.produtos if str(x.get("idProdutoImportacaoERP")) == p.get("IdProdutoImportacaoErp")]
            return httpx.Response(200, json={"hasNext": False, "items": achados})
        if url == f"{CAD}/api/v1/Produto/produto-codigo":
            achados = [c for c in self.codigos
                       if ("CodigoAcesso" not in p or c["codigoAcesso"] == p["CodigoAcesso"])
                       and ("TipoCodigo" not in p or c["tipoCodigo"] == p["TipoCodigo"])
                       and ("SeqProduto" not in p or str(c["idProduto"]) == p["SeqProduto"])]
            return httpx.Response(200, json={"hasNext": False, "items": achados})
        if url == f"{CAD}/api/v1/Familia" and req.method == "PATCH":
            if isinstance(self.resposta_patch_familia, Exception):
                raise self.resposta_patch_familia
            if self.resposta_patch_familia is not None:
                return self.resposta_patch_familia
            familia = self.familias.get(int(p["idFamilia"]))
            if familia is None:
                return httpx.Response(404)
            operacoes = json.loads(req.content)
            if self.recusa_patch_ipi and any(op["path"] == "/atualizNcmIpi" for op in operacoes):
                return httpx.Response(400, json={  # resposta real (docs/pendencias.md)
                    "message": "Erro ao atualizar a família. Verifique os logs.", "detailedMessage": "AspNetCoreOnPatchError"})
            for op in operacoes:
                familia[op["path"].strip("/")] = op["value"]
            return httpx.Response(200, json={k: v for k, v in familia.items() if k != "familiaDivisao"})
        if url == f"{CAD}/api/v1/Familia/lista-venda" and req.method == "POST":
            if isinstance(self.resposta_lista, Exception):
                raise self.resposta_lista
            if self.resposta_lista is not None:
                return self.resposta_lista
            corpo = json.loads(req.content)
            if any(lv["idLista"] == corpo["idLista"] for lv in self.familias[corpo["idFamilia"]].get("listaVenda") or []):
                return httpx.Response(400, json={  # resposta real ao repetir o POST (docs/testes-postman)
                    "message": "Erro ao salvar '/api/v1/Familia/lista-venda'", "detailedMessage": "AspNetCoreOnPostError",
                    "details": [{"code": "400", "message": "Existe família com lista venda relacionada."}]})
            self.familias[corpo["idFamilia"]].setdefault("listaVenda", []).append(
                {"idFamilia": corpo["idFamilia"], "idLista": corpo["idLista"], "status": corpo["status"]})
            return httpx.Response(200, json={**corpo, "usuarioAlteracao": "USUARIO1", "_expandables": []})
        if url == f"{CAD}/api/v1/Ncm":
            cod = p.get("CodNcm", "")
            if self.ncms is None:
                return httpx.Response(200, json={"hasNext": False, "items": [{"codNcm": cod, "status": "A"}]})
            # Como no Consinco (docs/testes-postman/consinco_get_CadastrosEstruturaisAPI_ncm.txt): só dígitos, filtro exato.
            achados = [{"codNcm": n, "status": st} for n, st in self.ncms.items() if n == cod]
            return httpx.Response(200, json={"hasNext": False, "items": achados})
        if url == f"{CAD}/api/v1/Marca" and "IdMarca" not in p and "NomeMarca" not in p:
            return self._pagina(self.marcas, p)
        if url == f"{CAD}/api/v1/Tributacao":
            return self._pagina(self.tributacoes, p)
        if url == f"{CAD}/api/v1/Tributacao/tabela-pis-cofins":
            tabelas = self.tabelas_pis_cofins
            if "tabelaAuxiliarPCItens" not in p.get("Expand", ""):
                tabelas = [{k: v for k, v in t.items() if k != "tabelaAuxiliarPCItens"} for t in tabelas]
            return self._pagina(tabelas, p)
        if url == f"{CAD}/api/v1/Familia" and "IdFamiliaImportacaoErp" in p:
            achadas = [f for f in self.familias.values()
                       if str(f.get("idFamiliaImportacaoErp")) == p["IdFamiliaImportacaoErp"]]
            return httpx.Response(200, json={"hasNext": False, "items": achadas})
        if url == f"{CAD}/api/v1/Familia" and "IdFamilia" not in p:  # lista paginada, sem filtro
            todas = sorted(self.familias.values(), key=lambda f: f["idFamilia"])
            pagina, tamanho = int(p.get("Page", 1)), int(p.get("PageSize", 20))
            lote = todas[(pagina - 1) * tamanho: pagina * tamanho]
            return httpx.Response(200, json={"hasNext": pagina * tamanho < len(todas), "items": lote})
        if url == f"{CAD}/api/v1/Familia":
            f = self.familias.get(int(p["IdFamilia"]))
            if f and "listaVenda" not in p.get("Expand", ""):
                f = {**f, "listaVenda": []}  # como no Consinco: a lista só vem com Expand=listaVenda
            return httpx.Response(200, json={"hasNext": False, "items": [f] if f else []})
        if url == f"{CAD}/api/v1/Familia/divisao" and req.method == "PATCH":
            if isinstance(self.resposta_patch, Exception):
                raise self.resposta_patch
            if self.resposta_patch is not None:
                return self.resposta_patch
            familia = self.familias.get(int(p["idFamilia"]))
            divisao = next((d for d in (familia or {}).get("familiaDivisao", []) if d["idDivisao"] == int(p["idDivisao"])), None)
            if divisao is None:
                return httpx.Response(404)
            for op in json.loads(req.content):
                divisao[op["path"].strip("/")] = op["value"]
            return httpx.Response(200, json=divisao)
        if url == f"{CAD}/api/v1/Fornecedor" and req.method == "GET" and "CpfCnpjFornecedor" not in p:
            return self._pagina(self.fornecedores, p)
        if url == f"{CAD}/api/v1/Fornecedor" and req.method == "GET":
            doc = p.get("CpfCnpjFornecedor", "")
            achados = [f for f in self.fornecedores
                       if f["pessoa"]["numeroCPFCNPJ"] + f"{f['pessoa']['digitoCPFCNPJ']:02d}" == doc]
            return httpx.Response(200, json={"hasNext": False, "items": achados})
        if url == f"{CAD}/api/v1/Pessoa" and req.method == "GET":
            achados = [x for x in self.pessoas if x["cpfcnpj"] == p.get("CPFCNPJ")]
            return httpx.Response(200, json={"hasNext": False, "items": achados})
        if url == f"{CAD}/api/v1/Fornecedor" and req.method == "POST":
            if isinstance(self.resposta_post, Exception):
                raise self.resposta_post
            if self.resposta_post is not None:
                return self.resposta_post
            corpo = json.loads(req.content)
            doc = corpo["pessoa"]["numeroCPFCNPJ"] + f"{corpo['pessoa']['digitoCPFCNPJ']:02d}"
            if any(x["cpfcnpj"] == doc for x in self.pessoas):
                return httpx.Response(400, json={
                    "code": "x", "message": "Erro ao salvar '/api/v1/Fornecedor'", "detailedMessage": "AspNetCoreOnPostError",
                    "details": [{"code": "400", "message": f"Pessoa com CPF/CNPJ {doc} já existe."}]})
            novo = self.adicionar_pessoa(doc, corpo["pessoa"]["nomeRazaoSocial"], fornecedor=True)
            return httpx.Response(201, json={"idFornecedor": novo, "tipo": corpo["tipo"], "pessoa": {"idPessoa": novo}})
        if url == f"{PREC}/api/v1/Preco/inclusao-preco-simples" and req.method == "POST":
            if isinstance(self.resposta_preco, Exception):
                raise self.resposta_preco
            if self.resposta_preco is not None:
                return self.resposta_preco
            respostas = []
            for linha in json.loads(req.content):
                for atual in self.precos.get(linha["seqProduto"], []) if self.aplica_preco else []:
                    if float(atual["Embalagem"]) == linha["qtdEmbalagem"]:
                        atual["PrecoVenda"] = linha["preco"]
                self.proximo_log_preco += 1
                respostas.append({"seqLogPreco": self.proximo_log_preco, "expandables": []})
            return httpx.Response(201, json=respostas)
        if url == f"{PROD}/api/v4/produtos/precos-produtos":
            if self.resposta_ler_preco is not None:
                return self.resposta_ler_preco
            if "modelo.idProduto" not in p:  # todos, como o SMProdutos: lista pura, sem hasNext
                todos = [linha for linhas in self.precos.values() for linha in linhas]
                pagina, tamanho = int(p["modelo._pageNo"]), int(p["modelo._pageSize"])
                return httpx.Response(200, json=todos[(pagina - 1) * tamanho: pagina * tamanho])
            return httpx.Response(200, json=self.precos.get(int(p["modelo.idProduto"]), []))
        if url == f"{PROD}/api/v4/produtos/produto" and req.method == "POST":
            if isinstance(self.resposta_post, Exception):
                raise self.resposta_post
            if self.resposta_post is not None:
                return self.resposta_post
            corpo = json.loads(req.content)
            self.proximo_produto += 1
            familia = corpo.get("seqFamilia") or self.proximo_produto + 5000
            if "dadosFamilia" in corpo:
                # Como no teste de 01/11/2026 (família 61): sem o PATCH, a API grava atualizNcmIpi = S.
                ids = {f["pessoa"]["numeroCPFCNPJ"] + f"{f['pessoa']['digitoCPFCNPJ']:02d}": f["idFornecedor"]
                       for f in self.fornecedores}
                self.familias[familia] = {"idFamilia": familia, "nomeFamilia": corpo["dadosFamilia"]["familia"],
                                          "atualizNcmIpi": "S",
                                          "familiaDivisao": [{"idFamilia": familia, "idDivisao": d["numeroDivisao"],
                                                              "codOrigemTrib": None,
                                                              "padraoEmbCompra": float(d["embalagemCompraPadrao"])}
                                                             for d in corpo["dadosFamilia"]["divisoes"]],
                                          "familiaFornecedor": [{"idFamilia": familia, "idFornecedor": ids.get(f["cnpj"]),
                                                                 "principal": f["fornecedorPrincipal"]}
                                                                for f in corpo["dadosFamilia"]["fornecedores"]]}
            for c in corpo["codigos"]:
                self.codigos.append({"idProduto": self.proximo_produto, "idFamilia": familia,
                                     "codigoAcesso": c["CodigoAcesso"], "tipoCodigo": c["TipoCodigo"]})
            return httpx.Response(201, json={"seqProduto": self.proximo_produto, "seqFamilia": familia})
        return httpx.Response(404)


    @staticmethod
    def _pagina(todos: list[dict], p: dict) -> httpx.Response:
        pagina, tamanho = int(p.get("Page", 1)), int(p.get("PageSize", 20))
        return httpx.Response(200, json={"hasNext": pagina * tamanho < len(todos),
                                         "items": todos[(pagina - 1) * tamanho: pagina * tamanho]})

    # --- POSTs do cadastro pelo CadastrosEstruturais (formato das respostas de 20/11/2026) ---

    def _familia_nova(self, corpo):
        if "idFamilia" in corpo:
            return httpx.Response(400, json={"message": "o C5Facil não manda o número da família"})
        self.proxima_familia += 1
        self.familias[self.proxima_familia] = {
            **corpo, "idFamilia": self.proxima_familia, "idFamiliaImportacaoErp": corpo.get("idFamiliaImportacaoERP"),
            "familiaEmbalagem": [], "familiaDivisao": [], "familiaCategoria": [], "familiaFornecedor": [], "listaVenda": []}
        return httpx.Response(201, json={k: v for k, v in self.familias[self.proxima_familia].items()
                                         if k != "idFamiliaImportacaoERP"})

    def _na_familia(self, lista, corpo):
        familia = self.familias.get(corpo["idFamilia"])
        if familia is None:
            return httpx.Response(400, json={"details": [{"message": "Família não encontrada."}]})
        familia.setdefault(lista, []).append(dict(corpo))
        return httpx.Response(201, json=corpo)

    def _produto_novo(self, corpo):
        if "processoFabricacao" not in corpo:
            return httpx.Response(400, json={"details": [{"message": "O campo ProcessoFabricacao é obrigatório."}]})
        self.proximo_produto += 1
        self.produtos.append({**corpo, "idProduto": self.proximo_produto})
        return httpx.Response(201, json={**corpo, "idProduto": self.proximo_produto})

    def _codigo_novo(self, corpo):
        # O Consinco devolve a raiz do CNPJ como número, sem os zeros da frente; "0" nos códigos que não são F.
        cgc = str(int(corpo.get("cgcFornecedor") or 0))
        if any(c["codigoAcesso"] == corpo["codigoAcesso"] and c["tipoCodigo"] == corpo["tipoCodigo"]
               and str(c.get("cgcFornecedor") or "0") == cgc for c in self.codigos):
            return httpx.Response(400, json={"details": [{"message": "Código de acesso já cadastrado."}]})
        self.codigos.append({**{k: corpo[k] for k in ("idProduto", "idFamilia", "codigoAcesso", "tipoCodigo")},
                             "cgcFornecedor": cgc})
        return httpx.Response(201, json={**corpo, "cgcFornecedor": cgc})



def _tabela(id_, codigo, descricao, itens):
    return {"idTabelaAuxiliar": id_, "codigo": codigo, "descricao": descricao, "_expandables": [],
            "tabelaAuxiliarPCItens": [{"idItem": i, "idTabelaAuxiliar": id_, "codigo": c, "descricao": d,
                                       "parametro": None, "indUtilizaNCM": "S"} for i, c, d in itens]}


# Tabelas auxiliares de PIS/COFINS, com os ids e códigos reais (docs/testes-postman, 02/12/2026), poucos itens.
TABELAS_PIS_COFINS = [
    _tabela(1, "4.3.5", "Código de Contribuição Social Apurada", [(1, "01", "Contribuição não-cumulativa")]),
    _tabela(6, "4.3.10", "Produtos Sujeitos à Incidência Monofásica - Alíquotas Diferenciadas (CST 02 e 04)", [
        (424, "004", "Revenda de bebidas frias - Alíquota zero"), (89, "202", "Perfumaria e higiene pessoal"),
        (60, "101", "Gasolinas, exceto de aviação")]),
    _tabela(7, "4.3.11", "Produtos Sujeitos à Incidência Monofásica - Alíquotas por Unidade de Medida (CST 03 e 04)", [
        (120, "101", "Gasolinas, exceto de aviação (por m3)")]),
    _tabela(9, "4.3.13", "Produtos Sujeitos à Alíquota Zero da Contribuição Social (CST 06)", [
        (530, "918", "Receita decorrente da venda de bebidas frias, quando auferida pela pessoa jurídica varejista"),
        (162, "110", "Leite fluido pasteurizado ou industrializado"), (157, "105", "Arroz e feijão")]),
]


# POST do CadastrosEstruturais -> lista da família onde aparece no GET com Expand
LISTAS_DA_FAMILIA = {
    "Familia/embalagem": "familiaEmbalagem",
    "Familia/divisao": "familiaDivisao",
    "Familia/categoria": "familiaCategoria",
    "Familia/vinculo-fornecedor": "familiaFornecedor",
}


@pytest.fixture(autouse=True)
def pasta_nfe_vazia(tmp_path, monkeypatch):
    """Os testes nunca leem a pasta de XMLs de verdade (o docker compose run monta a do servidor)."""
    from app.config import configuracao

    pasta = tmp_path / "nfe-xml-teste"
    pasta.mkdir()
    monkeypatch.setattr(configuracao(), "nfe_xml_pasta", str(pasta))
    return pasta


@pytest.fixture
def fake_vf():
    return FakeVF()


CNPJ_CAMIL = "67074924000103"


@pytest.fixture
def fake_consinco():
    fake = FakeConsinco()
    fake.adicionar_pessoa(CNPJ_CAMIL, "CAMIL ALIMENTOS", fornecedor=True)  # fornecedor dos produtos de exemplo
    return fake


@pytest.fixture
def vf(fake_vf):
    return VarejoFacil(VF_URL, api_key="chave", transport=httpx.MockTransport(fake_vf), espera=0)


@pytest.fixture
def consinco(fake_consinco):
    return Consinco(auth_url=AUTH, cadastros_url=CAD, produtos_url=PROD, precificacao_url=PREC, empresa="GG",
                    transport=httpx.MockTransport(fake_consinco), espera=0)


@pytest.fixture
def database_url(tmp_path):
    return f"sqlite+aiosqlite:///{tmp_path}/teste.db"


@pytest.fixture
async def fabrica(database_url):
    f = db.iniciar(database_url)
    await db.criar_tabelas()
    async with f() as s:
        await semear(s)
    yield f
    await db.encerrar()


@pytest.fixture
async def s(fabrica):
    async with fabrica() as sessao:
        yield sessao


@pytest.fixture
async def sessao_consinco(consinco, fabrica):
    credencial = await consinco.entrar("fulano", "certa")
    return consinco.sessao(credencial, AuditorBanco(fabrica))


async def configurar(s, **valores):
    from app.models import Parametro

    for chave, valor in valores.items():
        (await s.get(Parametro, chave)).valor = valor
    await s.commit()


PARAMS_FAMILIA = {"divisao_padrao": "1", "comprador_padrao": "7", "forma_abastecimento": "C"}

# Fornecedor 246 do VF, como veio no Postman.
FORNECEDOR_NESTLE_VF = {
    "id": 246, "tipoDeFornecedor": "DISTRIBUIDORA", "produtorRural": False, "numeroDoDocumento": "68306674048783",
    "numeroDeIdentificacao": "000000000", "tipoContribuinte": "CONTRIBUINTE", "nome": "NESTLE BRASIL LTDA (GAROTO)",
    "fantasia": "NESTLE(GAROTO)", "tipoDePessoa": "JURIDICA",
    "endereco": {"codigoIbge": 2301000, "municipio": "AQUIRAZ", "cep": "61700000", "uf": "CE",
                 "logradouro": "ROD BR 116 KM 23", "numero": "S/N", "bairro": "CAMARA", "codigoDoPais": 1058},
}
