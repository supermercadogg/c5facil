"""Leitura HTTP com repetição. Escrita não passa por aqui: escrita nunca é repetida."""

import asyncio
import logging
import time
from collections import deque

import httpx

from app.conectores.erros import ErroConector, LimiteDeConsultas

log = logging.getLogger(__name__)


class Limitador:
    """Ritmo das consultas a um sistema: no máximo N ao mesmo tempo. Quando ele responde 429 (consultas demais),
    todas as consultas param juntas pelo tempo pedido, não só a que levou o 429."""

    def __init__(self, simultaneas: int):
        self._vagas = asyncio.Semaphore(max(1, simultaneas))
        self._pausa_ate = 0.0

    def pausar(self, segundos: float) -> None:
        self._pausa_ate = max(self._pausa_ate, time.monotonic() + segundos)

    async def __aenter__(self):
        await self._vagas.acquire()
        while (falta := self._pausa_ate - time.monotonic()) > 0:
            await asyncio.sleep(falta)

    async def __aexit__(self, *_):
        self._vagas.release()


class RitmoDeEscrita:
    """No máximo N escritas por minuto em cada rota, por usuário (janela deslizante). O Consinco limita as requisições
    por usuário e rota. A documentação fala em 500 escritas por minuto, mas em 18/12/2026 o PrecificacaoAPI recusou
    (429) a partir da 101ª, nas três vezes. Depois de um 429, a rota fica parada pela janela inteira."""

    def __init__(self, por_minuto: int, janela: float = 60.0):
        self.por_minuto = max(1, por_minuto)
        self.janela = janela
        self._envios: dict[tuple, deque] = {}
        self._pausa_ate: dict[tuple, float] = {}
        self._travas: dict[tuple, asyncio.Lock] = {}

    def pausar(self, chave: tuple) -> None:
        self._pausa_ate[chave] = time.monotonic() + self.janela

    async def aguardar(self, chave: tuple) -> None:
        async with self._travas.setdefault(chave, asyncio.Lock()):
            envios = self._envios.setdefault(chave, deque())
            while True:
                agora = time.monotonic()
                while envios and agora - envios[0] >= self.janela:
                    envios.popleft()
                espera = self._pausa_ate.get(chave, 0.0) - agora
                if len(envios) >= self.por_minuto:
                    espera = max(espera, self.janela - (agora - envios[0]))
                if espera <= 0:
                    break
                await asyncio.sleep(espera)
            envios.append(time.monotonic())


def _retry_after(resposta: httpx.Response) -> float | None:
    try:
        return min(float(resposta.headers.get("Retry-After", "")), ESPERA_MAXIMA_LIMITE)
    except ValueError:
        return None


ESPERA_MAXIMA_LIMITE = 60.0


async def ler(
    cliente: httpx.AsyncClient,
    url: str,
    *,
    sistema: str,
    params: dict | None = None,
    headers: dict | None = None,
    tentativas: int = 3,
    espera: float = 0.5,
    limitador: Limitador | None = None,
    tentativas_limite: int = 6,
) -> httpx.Response:
    """GET com repetição em queda de rede, erro 5xx e 429. Devolve a resposta (inclusive 4xx) para quem chamou decidir.
    No 429 espera o Retry-After (ou 2, 4, 8… até 60 s) e tenta de novo, até `tentativas_limite` vezes."""
    ultimo_erro: Exception | None = None
    tentativa = recusas = 0
    while tentativa < tentativas:
        tentativa += 1
        try:
            if limitador:
                async with limitador:
                    resposta = await cliente.get(url, params=params, headers=headers)
            else:
                resposta = await cliente.get(url, params=params, headers=headers)
        except httpx.TransportError as e:
            ultimo_erro = e
            log.warning("%s: falha de rede em GET %s (tentativa %d): %s", sistema, url, tentativa, e)
        else:
            if resposta.status_code == 429:
                recusas += 1
                if recusas > tentativas_limite:
                    raise LimiteDeConsultas(
                        f"O {sistema} está recusando consultas por excesso (erro 429), mesmo depois de esperar. "
                        "Espere alguns minutos.",
                        status_http=429, resposta=texto_resposta(resposta),
                    )
                pausa = _retry_after(resposta)
                if pausa is None:
                    pausa = min(espera * 4 * 2 ** (recusas - 1), ESPERA_MAXIMA_LIMITE)
                log.warning("%s: 429 em GET %s; esperando %.0f s (%d de %d)", sistema, url, pausa, recusas,
                            tentativas_limite)
                if limitador:
                    limitador.pausar(pausa)
                else:
                    await asyncio.sleep(pausa)
                tentativa -= 1  # o 429 não gasta as tentativas de queda de rede
                continue
            if resposta.status_code < 500:
                return resposta
            ultimo_erro = None
            log.warning("%s: erro %d em GET %s (tentativa %d)", sistema, resposta.status_code, url, tentativa)
        if tentativa < tentativas:
            await asyncio.sleep(espera * 2 ** (tentativa - 1))

    if ultimo_erro is not None:
        raise ErroConector(
            f"Não foi possível falar com o {sistema}: a conexão falhou. "
            "Verifique a internet da empresa e tente de novo em alguns minutos."
        )
    raise ErroConector(
        f"O {sistema} está com problema e não respondeu a consulta (erro {resposta.status_code}). "
        "Tente de novo em alguns minutos; se continuar, avise o suporte.",
        status_http=resposta.status_code,
        resposta=texto_resposta(resposta),
    )


def texto_resposta(resposta: httpx.Response):
    try:
        return resposta.json()
    except ValueError:
        return resposta.text[:2000]


def itens(dados) -> list:
    """Extrai a lista de itens das várias formas de resposta paginada (lista pura, {items}, {Items}, {data})."""
    if dados is None:
        return []
    if isinstance(dados, list):
        return dados
    for chave in ("items", "Items", "data", "Data", "itens"):
        if isinstance(dados.get(chave), list):
            return dados[chave]
    return [dados]
