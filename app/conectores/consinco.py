"""Conector do Consinco.

Leituras repetem em caso de queda. Escritas: uma única tentativa, sempre auditada (antes de enviar e
depois da resposta). Não há rotas de exclusão aqui, e não deve haver.
"""

import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from app.conectores.erros import ErroConector, LimiteDeEscritas, ResultadoIncerto, SessaoExpirada
from app.conectores.http import RitmoDeEscrita, itens, ler, texto_resposta

log = logging.getLogger(__name__)

SISTEMA = "Consinco"
# Escritas por minuto em cada rota, por usuário. O Consinco recusou a 101ª em 18/12/2026 (ver RitmoDeEscrita).
ESCRITAS_POR_MINUTO = 90
TAMANHO_PAGINA = 500
EXPANDIR_FAMILIA = "familiaEmbalagem,familiaFornecedor,familiaDivisao"  # o que a Listagem mostra da família
OUTROS_TAMANHOS_PAGINA = (437, 389, 331)  # para reler quando a página repete itens (ver _todas_paginas)
LIMITE_PAGINAS = 2000  # 1 milhão de itens; mais que isso é a API ignorando o número da página
COPIA_TABELAS = timedelta(minutes=30)  # quanto tempo a tela usa as tabelas de PIS/COFINS já lidas

# Cadastro pelo CadastrosEstruturaisAPI: parte -> rota do POST (só inclusão; nada de PATCH ou DELETE aqui).
ROTAS_CADASTRO = {
    "familia": "Familia",
    "embalagem": "Familia/embalagem",
    "divisao": "Familia/divisao",
    "categoria": "Familia/categoria",
    "fornecedor": "Familia/vinculo-fornecedor",
    "lista_venda": "Familia/lista-venda",
    "produto": "Produto",
    "codigo": "Produto/produto-codigo",
}


@dataclass
class Credencial:
    usuario: str
    token: str
    expira_em: datetime
    nome: str = ""

    @property
    def vencida(self) -> bool:
        return datetime.now(timezone.utc) >= self.expira_em - timedelta(minutes=1)


class Auditor(Protocol):
    async def iniciar(self, *, usuario: str, metodo: str, rota: str, payload, referencia: str | None,
                      metodo_cadastro: str | None = None) -> int: ...
    async def concluir(self, registro_id: int, *, status_http: int | None, resposta, erro: str | None) -> None: ...


def _campo(dados: dict, nome: str):
    """O login do Consinco às vezes devolve campos como '<accessToken>k__BackingField'."""
    for chave, valor in dados.items():
        limpa = chave.replace("k__BackingField", "").strip("<>")
        if limpa.lower() == nome.lower():
            return valor
    return None


_ETIQUETAS = re.compile(r"\[(Business Exception|Exceção de Negócio)\]\s*", re.IGNORECASE)


def mensagem_consinco(dados) -> str:
    """O Consinco responde erros em dois formatos: {message, details:[{message}]} e {CodigoErro, Mensagens:[...]}.
    Quando há detalhes, só eles interessam: a mensagem de cima é genérica ("Erro ao salvar '/api/v1/Pessoa/'")."""
    if isinstance(dados, dict):
        partes = [d.get("message") or d.get("detailedMessage") for d in dados.get("details") or [] if isinstance(d, dict)]
        if not any(partes):
            partes = [dados.get("message") or dados.get("Message")]
            if not str(dados.get("detailedMessage") or "").startswith("AspNetCore"):
                partes.append(dados.get("detailedMessage"))
        partes += [m for m in dados.get("Mensagens") or [] if isinstance(m, str)]
        partes = [_ETIQUETAS.sub("", p).strip() for p in partes if p]
        if partes:
            return " — ".join(dict.fromkeys(partes))
    if isinstance(dados, str) and dados.strip():
        return dados.strip()[:500]
    return "sem detalhes"


def documento_da_pessoa(pessoa: dict) -> str:
    """CPF/CNPJ completo, só números. O Consinco guarda o número sem os dois dígitos verificadores e os dígitos à parte."""
    if pessoa.get("cpfcnpj"):
        return re.sub(r"\D", "", str(pessoa["cpfcnpj"]))
    numero, digito = re.sub(r"\D", "", str(pessoa.get("numeroCPFCNPJ") or "")), pessoa.get("digitoCPFCNPJ")
    return f"{numero}{int(digito):02d}" if numero and digito is not None else numero


def _sem_caixa(dados: dict, nome: str):
    """O Consinco escreve o mesmo campo de jeitos diferentes (idProdutoImportacaoERP no POST, ...Erp no GET)."""
    return next((v for k, v in dados.items() if k.lower() == nome.lower()), None)


def sem_acento(texto: str) -> str:
    """Maiúsculas e sem acento, para comparar nomes digitados com os do Consinco."""
    return "".join(c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)).upper()


def _mesmo_documento(a: str, b: str) -> bool:
    return bool(a) and bool(b) and a.isdigit() and b.isdigit() and int(a) == int(b)


class Consinco:
    def __init__(
        self,
        *,
        auth_url: str,
        cadastros_url: str,
        produtos_url: str,
        empresa: str,
        precificacao_url: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 30.0,
        tentativas: int = 3,
        espera: float = 0.5,
        escritas_por_minuto: int = ESCRITAS_POR_MINUTO,
        janela_escritas: float = 60.0,
    ):
        # Compartilhado por todos os operadores: o limite do Consinco é por usuário e rota.
        self.ritmo_escrita = RitmoDeEscrita(escritas_por_minuto, janela_escritas)
        self.auth_url = auth_url.rstrip("/")
        self.cadastros_url = cadastros_url.rstrip("/")
        self.produtos_url = produtos_url.rstrip("/")
        self.precificacao_url = precificacao_url.rstrip("/")
        self.empresa = empresa
        self.tentativas = tentativas
        self.espera = espera
        self.cliente = httpx.AsyncClient(transport=transport, timeout=timeout)
        # (quando foi lida, tabelas): as tabelas de PIS/COFINS são as mesmas para todos os operadores.
        self.copia_tabelas_pis_cofins: tuple[datetime, list[dict]] | None = None

    async def fechar(self) -> None:
        await self.cliente.aclose()

    async def entrar(self, usuario: str, senha: str) -> Credencial:
        try:
            r = await self.cliente.post(
                f"{self.auth_url}/api/v1/auth/login",
                json={"company": self.empresa, "username": usuario, "password": senha},
            )
        except httpx.TransportError:
            raise ErroConector("Não foi possível conectar ao Consinco. Verifique a internet e tente de novo.")
        if r.status_code in (400, 401, 403):
            raise ErroConector("Usuário ou senha do Consinco incorretos. Confira e tente de novo.", status_http=r.status_code)
        if r.status_code != 200:
            raise ErroConector(
                f"O Consinco não respondeu ao login (erro {r.status_code}). Tente de novo em alguns minutos.",
                status_http=r.status_code,
            )
        dados = r.json()
        token = _campo(dados, "accessToken") or _campo(dados, "access_token")
        if not token:
            raise ErroConector("O Consinco aceitou o login mas não devolveu a chave de acesso. Avise o suporte.")
        validade = _campo(dados, "expiresIn") or _campo(dados, "expires_in") or 3600
        try:
            segundos = int(validade)
        except (TypeError, ValueError):
            segundos = 3600
        return Credencial(
            usuario=_campo(dados, "username") or usuario,
            token=token,
            expira_em=datetime.now(timezone.utc) + timedelta(seconds=segundos),
            nome=_campo(dados, "name") or _campo(dados, "userName") or usuario,
        )

    def sessao(self, credencial: Credencial, auditor: Auditor) -> "SessaoConsinco":
        return SessaoConsinco(self, credencial, auditor)


class SessaoConsinco:
    """Operações em nome de um operador. Toda escrita leva o usuário dele na auditoria."""

    def __init__(self, conector: Consinco, credencial: Credencial, auditor: Auditor):
        self._c = conector
        self._cred = credencial
        self._auditor = auditor

    @property
    def usuario(self) -> str:
        return self._cred.usuario

    def _cabecalhos(self) -> dict:
        if self._cred.vencida:
            raise SessaoExpirada("Sua sessão no Consinco expirou. Saia e entre de novo para continuar.")
        return {"Authorization": f"Bearer {self._cred.token}"}

    # --- leitura ---

    async def _get(self, url: str, params: dict | None = None):
        r = await ler(
            self._c.cliente, url, sistema=SISTEMA, params=params, headers=self._cabecalhos(),
            tentativas=self._c.tentativas, espera=self._c.espera,
        )
        if r.status_code == 401:
            raise SessaoExpirada("O Consinco não aceitou mais sua sessão. Saia e entre de novo para continuar.")
        if r.status_code in (204, 404):
            return None
        if r.status_code >= 400:
            raise ErroConector(
                f"O Consinco recusou a consulta: {mensagem_consinco(texto_resposta(r))}. Avise o suporte.",
                status_http=r.status_code,
            )
        return r.json() if r.content else None

    async def codigos_de_acesso(self, codigo: str, tipo: str) -> list[dict]:
        dados = await self._get(
            f"{self._c.cadastros_url}/api/v1/Produto/produto-codigo",
            {"CodigoAcesso": codigo, "TipoCodigo": tipo},
        )
        # Confere de novo do lado de cá: o filtro do Consinco pode ser por "contém".
        return [i for i in itens(dados) if str(i.get("codigoAcesso")) == str(codigo) and i.get("tipoCodigo") == tipo]

    async def produto_por_transicao(self, codigo: str) -> dict | None:
        """Procura o produto pelo código de transição (tipo I). É a consulta obrigatória antes de qualquer escrita.
        Até 24/11/2026, um código digitado com zeros na frente (como sai no relatório do VF) era gravado assim (ex.: o
        produto 23, com 00000000245722). Por isso também procura o id completado com zeros até 14 dígitos: sem isso, o
        C5Facil não acharia o produto e criaria outro igual."""
        achados = await self.codigos_de_acesso(codigo, "I")
        if not achados and str(codigo).isdigit() and len(str(codigo)) < 14:
            achados = await self.codigos_de_acesso(str(codigo).zfill(14), "I")
        return achados[0] if achados else None

    async def familia(self, id_familia: int, *, expandir: str = "") -> dict | None:
        params = {"IdFamilia": id_familia, **({"Expand": expandir} if expandir else {})}
        achados = itens(await self._get(f"{self._c.cadastros_url}/api/v1/Familia", params))
        return achados[0] if achados else None

    async def familias_por_nome(self, texto: str) -> list[dict]:
        """Famílias cujo nome tem todas as palavras do texto (sem diferença de maiúscula ou acento), em ordem de nome.
        O GET /Familia não tem filtro por nome testado: lê todas as páginas e filtra do lado de cá."""
        palavras = sem_acento(texto).split()
        if not palavras:
            return []
        achadas = []
        for f in await self._todas_paginas(f"{self._c.cadastros_url}/api/v1/Familia", {},
                                           chave=lambda f: f.get("idFamilia")):
            nome = str(f.get("nomeFamilia") or "")
            if f.get("idFamilia") is not None and all(p in sem_acento(nome) for p in palavras):
                achadas.append({"idFamilia": f["idFamilia"], "nomeFamilia": nome})
        return sorted(achadas, key=lambda f: (sem_acento(f["nomeFamilia"]), f["idFamilia"]))

    # --- leitura de tudo, página por página (listagem de produtos e famílias) ---

    async def _todas_paginas(self, url: str, params: dict, *, chave, pagina: str = "Page", tamanho: str = "PageSize",
                             ao_ler=None) -> list[dict]:
        """Lê todas as páginas de uma consulta. `chave` diz o que identifica um item; `ao_ler(total)` é chamado depois
        de cada página, para mostrar o andamento.

        O Consinco não garante a ordem entre uma página e outra: um item pode vir repetido e outro, no lugar dele, não
        vir em página nenhuma (foi assim com as famílias 940 e 1140, em 23/12/2026). O total de linhas recebidas diz
        quantos itens existem. Se houve repetição, lê de novo com páginas de outros tamanhos, que cortam a lista em
        outros pontos, até juntar todos."""
        vistos: dict = {}
        total = await self._ler_paginas(url, params, vistos, TAMANHO_PAGINA, chave, pagina, tamanho, ao_ler)
        for outro in OUTROS_TAMANHOS_PAGINA:
            if len(vistos) >= total:
                break
            log.info("%s: %s item(ns) fora das páginas; lendo de novo em páginas de %s", url, total - len(vistos), outro)
            await self._ler_paginas(url, params, vistos, outro, chave, pagina, tamanho, ao_ler)
        if len(vistos) < total:
            log.warning("%s: %s item(ns) continuam fora depois de ler de novo", url, total - len(vistos))
        return list(vistos.values())

    async def _ler_paginas(self, url: str, params: dict, vistos: dict, por_pagina: int, chave, pagina: str,
                           tamanho: str, ao_ler) -> int:
        """Uma leitura completa: junta em `vistos` os itens novos e devolve quantos itens a consulta tem, contando o que
        veio repetido igual (cada repetido ocupou o lugar de outro). Para na página vazia, quando hasNext é falso ou
        quando a página tem os mesmos itens da anterior (API que ignora o número da página)."""
        total, numero, anterior = 0, 1, None
        while True:
            dados = await self._get(url, {**params, pagina: numero, tamanho: por_pagina})
            lote = [i for i in (itens(dados) if dados is not None else []) if isinstance(i, dict)]
            chaves = {chave(i) for i in lote}
            if not lote or chaves == anterior:
                return total
            for item in lote:
                visto = vistos.setdefault(chave(item), item)
                # Mesma chave com outro conteúdo não é repetição da página: não conta como item que faltou.
                total += visto == item
            if ao_ler:
                await ao_ler(len(vistos))
            if isinstance(dados, dict) and dados.get("hasNext") is False:
                return total
            if numero >= LIMITE_PAGINAS:
                raise ErroConector(f"O Consinco devolveu mais de {LIMITE_PAGINAS} páginas em {url}; a leitura parou. "
                                   "Avise o suporte.")
            numero, anterior = numero + 1, chaves

    async def todas_familias(self, ao_ler=None) -> list[dict]:
        return await self._todas_paginas(
            f"{self._c.cadastros_url}/api/v1/Familia", {"Expand": EXPANDIR_FAMILIA},
            chave=lambda f: f.get("idFamilia"), ao_ler=ao_ler)

    async def todos_produtos(self, ao_ler=None) -> list[dict]:
        return await self._todas_paginas(f"{self._c.cadastros_url}/api/v1/Produto", {},
                                         chave=lambda p: p.get("idProduto"), ao_ler=ao_ler)

    async def todos_codigos(self, ao_ler=None) -> list[dict]:
        return await self._todas_paginas(
            f"{self._c.cadastros_url}/api/v1/Produto/produto-codigo", {},
            chave=lambda c: (c.get("idProduto"), c.get("codigoAcesso"), c.get("tipoCodigo"), c.get("qtdPorEmbalagem"),
                             c.get("cgcFornecedor")),
            ao_ler=ao_ler)

    async def todos_fornecedores(self, ao_ler=None) -> list[dict]:
        return await self._todas_paginas(f"{self._c.cadastros_url}/api/v1/Fornecedor", {},
                                         chave=lambda f: f.get("idFornecedor"), ao_ler=ao_ler)

    async def todas_marcas(self, ao_ler=None) -> list[dict]:
        return await self._todas_paginas(f"{self._c.cadastros_url}/api/v1/Marca", {},
                                         chave=lambda t: t.get("idMarca"), ao_ler=ao_ler)

    async def todas_tributacoes(self, ao_ler=None) -> list[dict]:
        return await self._todas_paginas(f"{self._c.cadastros_url}/api/v1/Tributacao", {},
                                         chave=lambda t: t.get("idTributacao"), ao_ler=ao_ler)

    async def todos_precos(self, nro_empresa: int, nro_segmento: int, ao_ler=None) -> list[dict]:
        return await self._todas_paginas(
            f"{self._c.produtos_url}/api/v4/produtos/precos-produtos",
            {"modelo.nroEmpresa": nro_empresa, "modelo.numeroSegmento": nro_segmento},
            chave=lambda p: (p.get("IdProduto"), p.get("Embalagem"), p.get("NumeroEmpresa"), p.get("NumeroSegmento")),
            pagina="modelo._pageNo", tamanho="modelo._pageSize", ao_ler=ao_ler)

    async def divisao_da_familia(self, id_familia: int, id_divisao: int) -> dict | None:
        familia = await self.familia(id_familia, expandir="familiaDivisao") or {}
        return next((d for d in familia.get("familiaDivisao") or [] if d.get("idDivisao") == id_divisao), None)

    async def familia_por_importacao_erp(self, id_erp: int, *, expandir: str = "") -> dict | None:
        """Família gravada pelo C5Facil com idFamiliaImportacaoERP = id do produto na origem."""
        params = {"IdFamiliaImportacaoErp": id_erp, **({"Expand": expandir} if expandir else {})}
        achados = itens(await self._get(f"{self._c.cadastros_url}/api/v1/Familia", params))
        # Confere do lado de cá: se o filtro for ignorado, o Consinco devolve outras famílias.
        return next((f for f in achados if str(_sem_caixa(f, "idFamiliaImportacaoErp")) == str(id_erp)), None)

    async def produto_por_importacao_erp(self, id_erp: int) -> dict | None:
        """Produto gravado pelo C5Facil com idProdutoImportacaoERP = id do produto na origem."""
        achados = itens(await self._get(f"{self._c.cadastros_url}/api/v1/Produto", {"IdProdutoImportacaoErp": id_erp}))
        return next((p for p in achados if str(_sem_caixa(p, "idProdutoImportacaoErp")) == str(id_erp)), None)

    async def ncm(self, codigo: str) -> dict | None:
        """NCM no cadastro do Consinco. O Consinco guarda o codNcm só com dígitos (docs/testes-postman)."""
        digitos = re.sub(r"\D", "", codigo or "")
        if not digitos:
            return None
        achados = itens(await self._get(f"{self._c.cadastros_url}/api/v1/Ncm", {"CodNcm": digitos}))
        return next((n for n in achados if re.sub(r"\D", "", str(n.get("codNcm") or "")) == digitos), None)

    async def tabelas_pis_cofins(self, *, copia: bool = True) -> list[dict]:
        """Tabelas auxiliares de PIS/COFINS do SPED (4.3.5 a 4.3.18), com os itens. As de natureza da receita são as
        4.3.10 a 4.3.17 (app/importacao/natureza.py). Testado com PageSize=100: as 14 tabelas vêm numa página só.
        Quase nunca mudam e a resposta é grande, então a tela usa uma cópia de até COPIA_TABELAS; com copia=False
        (ao aprovar) lê de novo."""
        guardada = self._c.copia_tabelas_pis_cofins
        if copia and guardada and datetime.now(timezone.utc) - guardada[0] < COPIA_TABELAS:
            return guardada[1]
        tabelas, pagina = [], 1
        while True:
            dados = await self._get(f"{self._c.cadastros_url}/api/v1/Tributacao/tabela-pis-cofins",
                                    {"Expand": "tabelaAuxiliarPCItens", "Page": pagina, "PageSize": 100})
            lote = itens(dados) if dados is not None else []
            tabelas += lote
            if not lote or not (isinstance(dados, dict) and dados.get("hasNext")) or pagina >= 20:
                break
            pagina += 1
        self._c.copia_tabelas_pis_cofins = (datetime.now(timezone.utc), tabelas)
        return tabelas

    async def precos(self, id_produto: int, nro_empresa: int, nro_segmento: int) -> list[dict]:
        return itens(await self._get(
            f"{self._c.produtos_url}/api/v4/produtos/precos-produtos",
            {"modelo.idProduto": id_produto, "modelo.nroEmpresa": nro_empresa, "modelo.numeroSegmento": nro_segmento},
        ))

    async def fornecedor_por_documento(self, documento: str) -> dict | None:
        dados = await self._get(f"{self._c.cadastros_url}/api/v1/Fornecedor", {"CpfCnpjFornecedor": documento})
        return next((f for f in itens(dados) if _mesmo_documento(documento_da_pessoa(f.get("pessoa") or {}), documento)), None)

    async def pessoa_por_documento(self, documento: str) -> dict | None:
        dados = await self._get(f"{self._c.cadastros_url}/api/v1/Pessoa", {"CPFCNPJ": documento})
        return next((p for p in itens(dados) if _mesmo_documento(documento_da_pessoa(p), documento)), None)

    # --- escrita (uma tentativa, auditada) ---

    async def _escrever(self, metodo: str, url: str, payload, referencia: str | None,
                        metodo_cadastro: str | None = None):
        cabecalhos = self._cabecalhos()
        ritmo = (self.usuario, urlsplit(url).path)
        await self._c.ritmo_escrita.aguardar(ritmo)
        registro = await self._auditor.iniciar(
            usuario=self.usuario, metodo=metodo, rota=url, payload=payload, referencia=referencia,
            metodo_cadastro=metodo_cadastro,
        )
        try:
            r = await self._c.cliente.request(metodo, url, json=payload, headers=cabecalhos)
        except httpx.ConnectError as e:
            await self._auditor.concluir(registro, status_http=None, resposta=None, erro=f"sem conexão: {e}")
            raise ErroConector("Não foi possível conectar ao Consinco; nada foi enviado. Verifique a internet e tente de novo.")
        except httpx.TransportError as e:
            await self._auditor.concluir(registro, status_http=None, resposta=None, erro=f"sem resposta: {e!r}")
            raise ResultadoIncerto(
                "O Consinco não respondeu a tempo e não dá para saber se gravou. "
                "O C5Facil vai conferir no Consinco antes de qualquer nova tentativa."
            )

        resposta = texto_resposta(r)
        erro = None if r.is_success else mensagem_consinco(resposta)
        await self._auditor.concluir(registro, status_http=r.status_code, resposta=resposta, erro=erro)

        if r.is_success:
            return resposta
        if r.status_code == 401:
            raise SessaoExpirada("O Consinco não aceitou mais sua sessão; nada foi gravado. Saia e entre de novo.")
        if r.status_code == 429:
            self._c.ritmo_escrita.pausar(ritmo)
            raise LimiteDeEscritas(
                "O Consinco recusou por excesso de gravações em pouco tempo (limite de requisições por minuto); "
                "nada foi gravado. Espere um minuto e tente de novo.",
                status_http=r.status_code, resposta=resposta,
            )
        if r.status_code >= 500:
            raise ResultadoIncerto(
                f"O Consinco deu erro interno ({erro}) e não dá para saber se gravou. "
                "O C5Facil vai conferir no Consinco antes de qualquer nova tentativa.",
                status_http=r.status_code, resposta=resposta,
            )
        raise ErroConector(
            f"O Consinco recusou a gravação: {erro}. Corrija os campos indicados e aprove de novo.",
            status_http=r.status_code, resposta=resposta,
        )

    async def criar_produto(self, payload: dict, *, referencia: str) -> dict:
        """SMProdutosAPI: cria produto (com família nova em `dadosFamilia`, ou família existente em `seqFamilia`) e
        seus códigos num POST só."""
        return await self._escrever("POST", f"{self._c.produtos_url}/api/v4/produtos/produto", payload, referencia,
                                    metodo_cadastro="smprodutos")

    async def alterar_divisao_da_familia(self, id_familia: int, id_divisao: int, operacoes: list[dict], *,
                                         referencia: str, metodo_cadastro: str | None = None) -> dict:
        """Altera campos da divisão da família (JSON Patch). Hoje usado só para a origem da mercadoria."""
        url = f"{self._c.cadastros_url}/api/v1/Familia/divisao?idFamilia={id_familia}&idDivisao={id_divisao}"
        return await self._escrever("PATCH", url, operacoes, referencia, metodo_cadastro)

    async def alterar_familia(self, id_familia: int, operacoes: list[dict], *, referencia: str,
                              metodo_cadastro: str | None = None) -> dict:
        """Altera campos da família (JSON Patch): o IPI conforme NCM (atualizNcmIpi) e a natureza da receita
        (codNatRec e seqNatRec). O PATCH do atualizNcmIpi sempre devolve 400; na 26.07.020, "O(s) campo(s)
        (/atualizNcmIpi) não pode(m) ser atualizado(s)". Com a natureza, a rota funciona (200 na família 283, veja
        docs/pendencias.md)."""
        url = f"{self._c.cadastros_url}/api/v1/Familia?idFamilia={id_familia}"
        return await self._escrever("PATCH", url, operacoes, referencia, metodo_cadastro)

    async def incluir_lista_venda(self, payload: dict, *, referencia: str, metodo_cadastro: str | None = None) -> dict:
        """Vincula a família a uma lista de venda ({idFamilia, idLista, status}). A lista só aparece no GET da família
        com Expand=listaVenda."""
        return await self._escrever("POST", f"{self._c.cadastros_url}/api/v1/Familia/lista-venda", payload, referencia,
                                    metodo_cadastro)

    async def incluir_cadastro(self, parte: str, payload: dict, *, referencia: str,
                               metodo_cadastro: str = "estruturais") -> dict:
        """CadastrosEstruturaisAPI: um POST por parte do cadastro (ROTAS_CADASTRO). Família e produto sem o número:
        o Consinco tira da sequência e devolve idFamilia / idProduto. O cadastro pelo SMProdutos também usa o POST
        do código, para o código no fornecedor (F)."""
        if parte not in ROTAS_CADASTRO:
            raise ValueError(f"parte de cadastro desconhecida: {parte}")
        return await self._escrever("POST", f"{self._c.cadastros_url}/api/v1/{ROTAS_CADASTRO[parte]}", payload,
                                    referencia, metodo_cadastro=metodo_cadastro)

    async def criar_fornecedor(self, payload: dict, *, referencia: str) -> dict:
        """Cria a pessoa e o fornecedor juntos. O Consinco recusa se já existir pessoa com o mesmo CPF/CNPJ."""
        return await self._escrever("POST", f"{self._c.cadastros_url}/api/v1/Fornecedor", payload, referencia)

    async def incluir_preco(self, linhas: list[dict], *, referencia: str) -> list[dict]:
        """Preço normal de venda (API de Precificação). Recebe uma lista, mas o C5Facil manda um item por vez."""
        if not self._c.precificacao_url:
            raise ErroConector("O endereço da API de Precificação do Consinco não está configurado "
                               "(CONSINCO_PRECIFICACAO_URL no .env). Nada foi gravado.")
        url = f"{self._c.precificacao_url}/api/v1/Preco/inclusao-preco-simples"
        return await self._escrever("POST", url, linhas, referencia)
