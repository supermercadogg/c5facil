"""Sincronização de preços: compara o preço do Consinco com o da origem e grava só os itens que o operador marcar."""

import asyncio
import logging
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import models as m
from app.conectores.consinco import SessaoConsinco
from app.conectores.erros import ErroConector, FalhaGeral, ResultadoIncerto, SessaoExpirada
from app.fontes.base import FontePrecos
from app.parametros import carregar

log = logging.getLogger(__name__)

PARALELO = 8


class EscritorPreco(Protocol):
    async def gravar(self, consinco: SessaoConsinco, *, id_produto: int, empresa: int, segmento: int,
                     embalagem: float, preco: float, motivo: str, referencia: str) -> dict: ...


class EscritorIndisponivel:
    """Gravação desligada (precos_gravacao = indisponivel): só compara."""

    async def gravar(self, consinco, **_):
        raise ErroConector(
            "A gravação de preço no Consinco não está disponível: o parâmetro precos_gravacao está como "
            "“indisponivel”. O item continua aguardando; nada foi gravado."
        )


def payload_preco(*, id_produto: int, empresa: int, segmento: int, embalagem: float, preco: float,
                  motivo: str) -> list[dict]:
    """Corpo do POST /api/v1/Preco/inclusao-preco-simples. Função pura: o que sai daqui é o que vai.
    Sem data programada (dtaProgAlteracao): o preço vale a partir de agora."""
    return [{"nroLinha": 1, "nroEmpresa": empresa, "nroSegmento": segmento, "seqProduto": id_produto,
             "qtdEmbalagem": embalagem, "preco": round(preco, 2), "motivoAltManual": motivo}]


class EscritorPrecificacao:
    """API de Precificação do Consinco (preço normal de venda)."""

    async def gravar(self, consinco, *, referencia: str, **dados) -> dict:
        resposta = await consinco.incluir_preco(payload_preco(**dados), referencia=referencia)
        primeiro = resposta[0] if isinstance(resposta, list) and resposta else {}
        return {"seq_log_preco": primeiro.get("seqLogPreco") if isinstance(primeiro, dict) else None}


ESCRITORES: dict[str, EscritorPreco] = {"indisponivel": EscritorIndisponivel(), "precificacao": EscritorPrecificacao()}

_travas: dict[int, asyncio.Lock] = {}


def _numero(params: dict, chave: str, tipo=int):
    try:
        return tipo(str(params[chave]).replace(",", "."))
    except (KeyError, ValueError):
        raise ErroConector(f"O parâmetro {chave} está vazio ou inválido. Corrija em Configurações.")


def _brl(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


async def envios_anteriores(s: AsyncSession) -> dict[int, dict]:
    """Último preço que o Consinco aceitou para cada produto, pela auditoria. O Consinco registra a alteração mas
    não aplica na hora (teste de 03/11/2026); isto evita mandar de novo, sem saber, um preço que já está na fila."""
    registros = await s.scalars(
        select(m.Auditoria).where(m.Auditoria.referencia.like("preco:%"), m.Auditoria.status_http.between(200, 299))
        .order_by(m.Auditoria.id)
    )
    enviados = {}
    for r in registros:
        linhas = r.payload if isinstance(r.payload, list) else []
        respostas = r.resposta if isinstance(r.resposta, list) else []
        for i, linha in enumerate(linhas):
            if isinstance(linha, dict) and linha.get("seqProduto") is not None and linha.get("preco") is not None:
                resposta = respostas[i] if i < len(respostas) and isinstance(respostas[i], dict) else {}
                enviados[linha["seqProduto"]] = {"preco": linha["preco"], "em": r.criado_em.strftime("%d/%m/%Y %H:%M"),
                                                 "por": r.usuario, "seq_log_preco": resposta.get("seqLogPreco")}
    return enviados


def aviso_envio(enviado: dict) -> str:
    registro = f" (registro de preço {enviado['seq_log_preco']})" if enviado.get("seq_log_preco") else ""
    return (f"Já foi enviado {_brl(enviado['preco'])} ao Consinco em {enviado['em']} por {enviado['por']}{registro}, "
            "mas o preço de venda ainda não mudou. Confira no Consinco antes de gravar de novo.")


def preco_da_embalagem(linhas: list[dict], embalagem: float) -> tuple[float | None, str]:
    for linha in linhas:
        if float(linha.get("Embalagem") or 1) == embalagem and linha.get("PrecoVenda") is not None:
            return float(linha["PrecoVenda"]), linha.get("DescCompleta") or ""
    return None, (linhas[0].get("DescCompleta") or "") if linhas else ""


async def criar_lote(s: AsyncSession, *, fonte: str, usuario: str) -> m.Lote:
    lote = m.Lote(tipo="precos", fonte=fonte, criado_por=usuario)
    s.add(lote)
    await s.commit()
    return lote


async def _comparar_item(codigo: dict, fonte: FontePrecos, consinco: SessaoConsinco, cfg: dict) -> dict | None:
    id_produto = codigo["idProduto"]
    chave = str(codigo["codigoAcesso"])
    try:
        preco_consinco, descricao = preco_da_embalagem(
            await consinco.precos(id_produto, cfg["empresa"], cfg["segmento"]), cfg["embalagem"]
        )
        eans = await consinco.codigos_do_produto(id_produto, "E")
        achado = await fonte.preco(chave, eans)
    except (SessaoExpirada, FalhaGeral):
        raise  # vale para todos os itens: para a comparação inteira
    except ErroConector as e:
        return {"chave": chave, "situacao": m.PENDENTE, "resumo": f"Produto {id_produto}", "mensagem": e.mensagem,
                "comparacao": {"id_produto": id_produto, "preco_consinco": None, "preco_fonte": None}}

    comparacao = {"id_produto": id_produto, "descricao": descricao, "preco_consinco": preco_consinco,
                  "preco_fonte": achado.preco if achado else None, "achado_por": achado.achado_por if achado else None,
                  "chave_na_fonte": achado.chave if achado else None}
    resumo = descricao or f"Produto {id_produto}"
    if achado is None:
        return {"chave": chave, "situacao": m.NAO_ENCONTRADO, "resumo": resumo, "comparacao": comparacao,
                "mensagem": f"Não achei este produto no {fonte.rotulo} nem pelo código de transição nem pelo EAN."}
    if preco_consinco is not None and abs(preco_consinco - achado.preco) <= cfg["tolerancia"]:
        return None  # preço igual: não entra no grid
    enviado = cfg.get("enviados", {}).get(id_produto)
    if enviado:
        comparacao["enviado"] = enviado
    return {"chave": chave, "situacao": m.PENDENTE, "resumo": resumo, "comparacao": comparacao,
            "mensagem": aviso_envio(enviado) if enviado else ""}


async def comparar(lote_id: int, fonte: FontePrecos, consinco: SessaoConsinco,
                   fabrica: async_sessionmaker[AsyncSession]) -> None:
    """Roda em segundo plano: percorre os produtos do Consinco que têm código de transição."""
    async with fabrica() as s:
        lote = await s.get(m.Lote, lote_id)
        try:
            params = await carregar(s)
            cfg = {
                "empresa": _numero(params, "precos_empresa_consinco"),
                "segmento": _numero(params, "precos_segmento_consinco"),
                "embalagem": _numero(params, "precos_embalagem_consinco", float),
                "tolerancia": _numero(params, "precos_tolerancia", float),
                "enviados": await envios_anteriores(s),
            }
            codigos, vistos = [], set()
            async for c in consinco.todos_codigos_transicao():
                if c.get("idProduto") not in vistos:
                    vistos.add(c.get("idProduto"))
                    codigos.append(c)
            lote.total = len(codigos)
            await s.commit()

            iguais = 0
            for i in range(0, len(codigos), PARALELO):
                grupo = codigos[i:i + PARALELO]
                for r in await asyncio.gather(*(_comparar_item(c, fonte, consinco, cfg) for c in grupo)):
                    if r is None:
                        iguais += 1
                        continue
                    s.add(m.Proposta(lote_id=lote_id, chave_fonte=r["chave"], situacao=r["situacao"],
                                     resumo=r["resumo"][:300], comparacao=r["comparacao"], mensagem=r["mensagem"]))
                lote.processados += len(grupo)
                await s.commit()
            lote.situacao = "pronto"
            lote.mensagem = f"{iguais} produto(s) com preço igual."
        except FalhaGeral as e:
            lote.situacao, lote.mensagem = "erro", e.mensagem + " Depois clique em Comparar agora de novo."
        except ErroConector as e:
            lote.situacao, lote.mensagem = "erro", e.mensagem
        except Exception:
            log.exception("falha ao comparar preços no lote %s", lote_id)
            lote.situacao = "erro"
            lote.mensagem = "A comparação parou por um erro inesperado. Comece uma nova; se repetir, avise o suporte."
        await s.commit()


async def gravar_preco(s: AsyncSession, proposta: m.Proposta, novo_preco: float, consinco: SessaoConsinco) -> None:
    """Grava um item marcado pelo operador. Antes, relê o preço no Consinco: se já está igual, não grava.
    Depois, relê de novo para conferir. Sem resposta, o item fica “verificar” e só volta a gravar após nova consulta."""
    if novo_preco <= 0:
        raise ErroConector("O preço precisa ser maior que zero.")

    params = await carregar(s)
    empresa = _numero(params, "precos_empresa_consinco")
    segmento = _numero(params, "precos_segmento_consinco")
    embalagem = _numero(params, "precos_embalagem_consinco", float)
    id_produto = proposta.comparacao["id_produto"]

    escritor = ESCRITORES.get(params.get("precos_gravacao", ""))
    if escritor is None:
        raise ErroConector("O modo de gravação de preço configurado não existe. Corrija precos_gravacao em Configurações.")

    async with _travas.setdefault(id_produto, asyncio.Lock()):  # dois envios do mesmo item não gravam duas vezes
        await s.refresh(proposta)
        if proposta.situacao not in (m.PENDENTE, m.FALHA, m.VERIFICAR):
            raise ErroConector(f"Este item está como “{m.ROTULOS[proposta.situacao]}” e não pode ser gravado agora.")

        atual, _ = preco_da_embalagem(await consinco.precos(id_produto, empresa, segmento), embalagem)
        if atual is not None and abs(atual - novo_preco) < 0.005:
            proposta.situacao = m.GRAVADO if proposta.situacao == m.VERIFICAR else m.SEM_DIVERGENCIA
            proposta.mensagem = f"O Consinco já está com {_brl(atual)}. Nada foi gravado agora."
            await s.commit()
            return

        proposta.aprovada = {"preco": novo_preco, "preco_consinco_antes": atual}
        proposta.atualizado_por = consinco.usuario
        try:
            resultado = await escritor.gravar(
                consinco, id_produto=id_produto, empresa=empresa, segmento=segmento, embalagem=embalagem,
                preco=novo_preco, motivo=params.get("precos_motivo") or "C5FACIL",
                referencia=f"preco:{proposta.chave_fonte}",
            )
        except SessaoExpirada as e:
            proposta.mensagem = e.mensagem
            await s.commit()
            raise
        except ResultadoIncerto as e:
            proposta.situacao, proposta.mensagem = m.VERIFICAR, e.mensagem
            await s.commit()
            raise
        except ErroConector as e:
            if e.status_http:  # o Consinco recusou: nada gravado
                proposta.situacao = m.FALHA
            proposta.mensagem = e.mensagem
            await s.commit()
            raise

        proposta.aprovada = {**proposta.aprovada, **(resultado or {})}
        proposta.situacao, proposta.id_consinco = m.GRAVADO, id_produto
        proposta.mensagem = f"Preço gravado: {_brl(novo_preco)}."
        await s.commit()

        # Conferência: só leitura. Se o Consinco ainda mostra outro preço, avisa em vez de reenviar.
        try:
            depois, _ = preco_da_embalagem(await consinco.precos(id_produto, empresa, segmento), embalagem)
        except SessaoExpirada:
            raise
        except ErroConector:
            return
        if depois is None or abs(depois - novo_preco) >= 0.005:
            seq = (resultado or {}).get("seq_log_preco")
            registro = f" (registro de preço {seq})" if seq else ""
            mostra = _brl(depois) if depois is not None else "nenhum preço"
            proposta.mensagem = (f"O Consinco aceitou {_brl(novo_preco)}{registro}, mas o preço de venda ainda mostra "
                                 f"{mostra}: ele registra a alteração e aplica depois. Confira no Consinco antes de "
                                 "gravar de novo.")
            await s.commit()
