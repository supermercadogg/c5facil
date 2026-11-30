"""Conector do Varejo Fácil. SOMENTE LEITURA: qualquer requisição que não seja GET é barrada antes de sair,
com exceção do login (POST /auth). Não adicione métodos de escrita aqui."""

import re
from collections.abc import AsyncIterator

import httpx

from app.conectores.erros import AcessoNegado, ErroConector, EscritaBloqueada
from app.conectores.http import Limitador, itens, ler

SISTEMA = "Varejo Fácil"
TAMANHO_PAGINA = 500


class VarejoFacil:
    def __init__(
        self,
        base_url: str,
        *,
        api_key: str = "",
        usuario: str = "",
        senha: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 30.0,
        tentativas: int = 3,
        espera: float = 0.5,
        simultaneas: int = 4,
    ):
        self._limitador = Limitador(simultaneas)
        self._rota_login = httpx.URL(base_url.rstrip("/") + "/auth").path
        self._api_key = api_key
        self._usuario = usuario
        self._senha = senha
        self._token: str | None = None
        self._tentativas = tentativas
        self._espera = espera
        self._cliente = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            transport=transport,
            timeout=timeout,
            event_hooks={"request": [self._barrar_escrita]},
        )

    async def _barrar_escrita(self, requisicao: httpx.Request) -> None:
        if requisicao.method == "GET":
            return
        if requisicao.method == "POST" and requisicao.url.path == self._rota_login:
            return
        raise EscritaBloqueada(
            f"Bloqueado: o C5Facil não grava nada no Varejo Fácil ({requisicao.method} {requisicao.url.path})."
        )

    async def fechar(self) -> None:
        await self._cliente.aclose()

    # --- autenticação ---

    async def _cabecalhos(self) -> dict:
        if self._api_key:
            return {"x-api-key": self._api_key}
        if self._token is None:
            await self._entrar()
        return {"Authorization": self._token}

    async def _entrar(self) -> None:
        if not (self._usuario and self._senha):
            raise AcessoNegado(
                "O acesso ao Varejo Fácil não está configurado. Peça ao suporte para preencher "
                "VF_API_KEY (ou VF_USUARIO e VF_SENHA) no arquivo .env."
            )
        try:
            r = await self._cliente.post("/auth", json={"username": self._usuario, "password": self._senha})
        except httpx.TransportError:
            raise ErroConector("Não foi possível conectar ao Varejo Fácil. Verifique a internet e tente de novo.")
        if r.status_code != 200:
            raise AcessoNegado(
                "O Varejo Fácil recusou o usuário e senha configurados. Confira VF_USUARIO e VF_SENHA no .env.",
                status_http=r.status_code,
            )
        dados = r.json()
        self._token = dados.get("accessToken") or dados.get("access_token") or dados.get("token")
        if not self._token:
            raise ErroConector("O Varejo Fácil aceitou o login mas não devolveu a chave de acesso. Avise o suporte.")

    # --- leitura ---

    async def _get(self, rota: str, params: dict | None = None):
        """GET que devolve o JSON, ou None se o recurso não existe (404)."""
        for _ in range(2):
            r = await ler(
                self._cliente, rota, sistema=SISTEMA, params=params, headers=await self._cabecalhos(),
                tentativas=self._tentativas, espera=self._espera, limitador=self._limitador,
            )
            if r.status_code == 401 and not self._api_key:
                self._token = None  # chave venceu: entra de novo e repete a leitura
                continue
            break
        if r.status_code == 404:
            return None
        if r.status_code == 401:
            raise AcessoNegado("O Varejo Fácil recusou a chave de acesso. Confira VF_API_KEY no .env.", status_http=401)
        if r.status_code >= 400:
            raise ErroConector(
                f"O Varejo Fácil recusou a consulta {rota} (erro {r.status_code}). Avise o suporte.",
                status_http=r.status_code,
                resposta=r.text[:2000],
            )
        return r.json() if r.content else None

    async def paginar(self, rota: str, q: str | None = None) -> AsyncIterator[dict]:
        inicio = 0
        while True:
            params = {"start": inicio, "count": TAMANHO_PAGINA}
            if q:
                params["q"] = q
            dados = await self._get(rota, params) or {}
            lote = itens(dados)
            for item in lote:
                yield item
            inicio += len(lote)
            total = dados.get("total") if isinstance(dados, dict) else None
            if not lote or (total is not None and inicio >= total):
                return

    async def produto(self, produto_id: str | int) -> dict | None:
        return await self._get(f"/v1/produto/produtos/{produto_id}")

    async def codigos_auxiliares(self, produto_id: str | int) -> list[dict]:
        return itens(await self._get(f"/v1/produto/produtos/{produto_id}/codigos-auxiliares", {"count": TAMANHO_PAGINA}))

    async def fornecedores_do_produto(self, produto_id: str | int) -> list[dict]:
        return itens(await self._get(f"/v1/produto/produtos/{produto_id}/fornecedores", {"count": TAMANHO_PAGINA}))

    async def codigos_auxiliares_por_codigo(self, codigo: str) -> list[dict]:
        """Códigos auxiliares (EAN, LITERAL...) com este código, de qualquer produto. Cada um traz o produtoId."""
        if not re.fullmatch(r"[0-9A-Za-z.\-]+", codigo or ""):
            return []  # o filtro FIQL não aceita outros caracteres sem aspas
        achados = itens(await self._get("/v1/produto/codigos-auxiliares", {"q": f"id=={codigo}"}))
        return [c for c in achados if str(c.get("id") or "").strip() == codigo]

    async def fornecedor(self, fornecedor_id: int) -> dict | None:
        return await self._get(f"/v1/pessoa/fornecedores/{fornecedor_id}")

    async def imposto_federal(self, imposto_id: str) -> dict | None:
        """PIS, COFINS etc. com os CSTs de entrada e saída por tabela (geral, varejo, atacado, simples)."""
        return await self._get(f"/v1/fiscal/impostos-federais/{imposto_id}")

    async def preco(self, produto_id: int, loja_id: int) -> dict | None:
        achados = itens(await self._get("/v1/produto/precos", {"q": f"produtoId=={produto_id};lojaId=={loja_id}"}))
        return achados[0] if achados else None

    async def notas_de_entrada(self, produto_id: str | int) -> list[dict]:
        """Notas fiscais de entrada que têm o produto (com todos os itens de cada nota). Filtro confirmado em
        30/11/2026; a ordenação do VF (sort) não foi testada, então quem chama escolhe a mais recente."""
        if not str(produto_id).isdigit():
            return []
        return [n async for n in self.paginar("/v1/compra/notas-fiscais",
                                              q=f"itens.produtoId=={produto_id};tipoDeOperacao==ENTRADA")]

    def precos_da_loja(self, loja_id: int) -> AsyncIterator[dict]:
        return self.paginar("/v1/produto/precos", q=f"lojaId=={loja_id}")
