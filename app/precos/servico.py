"""Preço de venda no Consinco.

- Sincronização de preços: compara todos os produtos que já estão no Consinco com código de transição (lidos no
  próprio Consinco, não na cópia da Listagem), um por um, pela mesma comparação da sincronização manual.
- Sincronização manual: o operador cola uma lista de códigos da origem (código do produto ou código auxiliar, como na
  importação); o C5Facil acha cada produto no Consinco, compara o preço de venda e grava só os itens que ele marcar.
- Importação: o preço aprovado na proposta vai logo depois do produto (gravar_preco_novo).

O POST grava o preço base (COMO_APLICAR); nada sai de novo enquanto o mesmo preço ainda espera virar preço de venda."""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import models as m
from app.models import agora
from app.conectores.consinco import SessaoConsinco
from app.conectores.erros import ErroConector, FalhaGeral, LimiteDeEscritas, ResultadoIncerto, SessaoExpirada
from app.fontes.base import FontePrecos
from app.parametros import carregar

log = logging.getLogger(__name__)

PARALELO = 8

# O POST da PrecificacaoAPI grava o preço base. Ele só vira preço praticado (o de venda, que o GET precos-produtos
# mostra) pela rotina diária do Consinco ou pela tela. Explicação dada ao operador:
COMO_APLICAR = ("Ele vira preço de venda no dia seguinte, pela rotina diária do Consinco, ou na hora, pela tela do "
                "Consinco: Preço › Atacado/Varejo › Geração de Preço e depois Validação de Preço.")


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


class ForaDoSegmento(ErroConector):
    """O Consinco recusou o preço porque o produto não está ativo para venda na empresa/segmento do preço.
    Acontece com produto de família nova desde que a divisão passou a ter dois segmentos (docs/pendencias.md);
    a API não tem como ativar, só a tela do Consinco. `motivo` é o texto sem o "o que fazer", para quem monta
    outra mensagem (completar_preco)."""

    def __init__(self, *, id_produto: int, empresa: int, segmento: int, status_http: int | None, resposta=None):
        self.motivo = (f"o produto {id_produto} não está ativo para venda na empresa {empresa}, segmento {segmento} "
                       "do Consinco")
        super().__init__(f"O Consinco recusou o preço: {self.motivo}. Ative o produto nesse segmento na tela do "
                         "Consinco e aprove o preço de novo. Nada foi gravado.",
                         status_http=status_http, resposta=resposta)


# Trecho da recusa do POST de preço (400) quando o produto não está ativo no segmento. Texto completo, de 26/11/2026:
# "Produto escolhido não tem vínculo com a empresa/segmento escolhida ou está inativa para venda".
RECUSA_SEGMENTO = "vínculo com a empresa/segmento"


class EscritorPrecificacao:
    """API de Precificação do Consinco (preço normal de venda)."""

    async def gravar(self, consinco, *, referencia: str, **dados) -> dict:
        try:
            resposta = await consinco.incluir_preco(payload_preco(**dados), referencia=referencia)
        except (SessaoExpirada, ResultadoIncerto):
            raise
        except ErroConector as e:
            if e.status_http == 400 and RECUSA_SEGMENTO in e.mensagem.lower():
                raise ForaDoSegmento(id_produto=dados["id_produto"], empresa=dados["empresa"],
                                     segmento=dados["segmento"], status_http=e.status_http, resposta=e.resposta) from e
            raise
        primeiro = resposta[0] if isinstance(resposta, list) and resposta else {}
        return {"seq_log_preco": primeiro.get("seqLogPreco") if isinstance(primeiro, dict) else None}


ESCRITORES: dict[str, EscritorPreco] = {"indisponivel": EscritorIndisponivel(), "precificacao": EscritorPrecificacao()}

_travas: dict[int, asyncio.Lock] = {}


def _numero(params: dict, chave: str, tipo=int):
    try:
        return tipo(str(params[chave]).replace(",", "."))
    except (KeyError, ValueError):
        raise ErroConector(f"O parâmetro {chave} está vazio ou inválido. Corrija em Configurações.")


def configuracao(params: dict) -> dict:
    """Empresa, segmento e embalagem do preço no Consinco, e os limites da comparação. Erro claro se faltar algum."""
    return {
        "empresa": _numero(params, "precos_empresa_consinco"),
        "segmento": _numero(params, "precos_segmento_consinco"),
        "embalagem": _numero(params, "precos_embalagem_consinco", float),
        "tolerancia": _numero(params, "precos_tolerancia", float),
        "aguardar_horas": _numero(params, "precos_aguardar_horas", float),
        "motivo": params.get("precos_motivo") or "C5FACIL",
    }


def escritor_de(params: dict) -> EscritorPreco:
    escritor = ESCRITORES.get(params.get("precos_gravacao", ""))
    if escritor is None:
        raise ErroConector("O modo de gravação de preço configurado não existe. Corrija precos_gravacao em Configurações.")
    return escritor


def gravacao_ligada(params: dict) -> bool:
    return params.get("precos_gravacao") == "precificacao"


def referencia_preco(chave: str) -> str:
    """Referência da auditoria de cada envio de preço: o código do produto na origem (o código de transição)."""
    return f"preco:{chave}"


def _brl(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


async def envios_anteriores(s: AsyncSession, referencia: str | None = None) -> dict[int, dict]:
    """Último preço que o Consinco aceitou para cada produto, pela auditoria. O POST grava o preço base, que só vira
    preço de venda depois (COMO_APLICAR); isto evita mandar de novo, sem saber, um preço que já está esperando."""
    filtro = m.Auditoria.referencia == referencia if referencia else m.Auditoria.referencia.like("preco:%")
    registros = await s.scalars(
        select(m.Auditoria).where(filtro, m.Auditoria.status_http.between(200, 299)).order_by(m.Auditoria.id)
    )
    enviados = {}
    for r in registros:
        linhas = r.payload if isinstance(r.payload, list) else []
        respostas = r.resposta if isinstance(r.resposta, list) else []
        for i, linha in enumerate(linhas):
            if isinstance(linha, dict) and linha.get("seqProduto") is not None and linha.get("preco") is not None:
                resposta = respostas[i] if i < len(respostas) and isinstance(respostas[i], dict) else {}
                enviados[linha["seqProduto"]] = {"preco": linha["preco"], "quando": r.criado_em.isoformat(),
                                                 "em": m.no_fuso_local(r.criado_em).strftime("%d/%m/%Y %H:%M"),
                                                 "por": r.usuario, "seq_log_preco": resposta.get("seqLogPreco")}
    return enviados


def _registro(seq) -> str:
    return f" (registro de preço {seq})" if seq else ""


def aguardando(enviado: dict | None, horas: float) -> bool:
    """O envio é recente: o preço base ainda pode estar esperando a geração e a validação."""
    if not enviado or not enviado.get("quando"):
        return False
    quando = datetime.fromisoformat(enviado["quando"])
    if quando.tzinfo is None:  # o SQLite dos testes devolve sem fuso; a auditoria grava em UTC
        quando = quando.replace(tzinfo=timezone.utc)
    return agora() - quando < timedelta(hours=horas)


def aviso_base(enviado: dict) -> str:
    return (f"O preço base {_brl(enviado['preco'])} foi enviado ao Consinco em {enviado['em']} por {enviado['por']}"
            f"{_registro(enviado.get('seq_log_preco'))} e ainda não virou preço de venda. {COMO_APLICAR}")


def aviso_envio(enviado: dict) -> str:
    return (f"Já foi enviado o preço base {_brl(enviado['preco'])} ao Consinco em {enviado['em']} por {enviado['por']}"
            f"{_registro(enviado.get('seq_log_preco'))}, e o preço de venda ainda não é ele. Confira no Consinco "
            "(Preço › Atacado/Varejo › Geração de Preço e Validação de Preço) antes de gravar de novo.")


def preco_da_embalagem(linhas: list[dict], embalagem: float) -> tuple[float | None, str]:
    for linha in linhas:
        if float(linha.get("Embalagem") or 1) == embalagem and linha.get("PrecoVenda") is not None:
            return float(linha["PrecoVenda"]), linha.get("DescCompleta") or ""
    return None, (linhas[0].get("DescCompleta") or "") if linhas else ""


# --- sincronização por lista de códigos (manual) e de todos os produtos ---

TIPO_MANUAL = "precos"  # lote da sincronização manual (códigos colados)
TIPO_TODOS = "precos_todos"  # lote da sincronização de todos os produtos do Consinco
TIPOS = (TIPO_MANUAL, TIPO_TODOS)


async def criar_lote(s: AsyncSession, *, fonte: str, chaves: list[str], usuario: str) -> m.Lote:
    lote = m.Lote(tipo="precos", fonte=fonte, criado_por=usuario, total=len(chaves))
    s.add(lote)
    await s.flush()
    for chave in chaves:
        s.add(m.Proposta(lote_id=lote.id, chave_fonte=chave))
    await s.commit()
    return lote


def _variantes_ean(codigo: str) -> list[str]:
    """O Consinco guarda o EAN-13 sem o zero que o VF põe na frente."""
    return list(dict.fromkeys([codigo] + ([codigo[1:]] if len(codigo) == 14 and codigo.startswith("0") else [])))


async def _achar_produto(codigo: str, fonte: FontePrecos, consinco: SessaoConsinco) -> tuple[str, dict | None, str]:
    """(código do produto na origem, código do produto no Consinco ou None, nota para o operador).
    Primeiro o código como código de transição no Consinco; senão, como código auxiliar na origem."""
    existente = await consinco.produto_por_transicao(codigo)
    if existente:
        return codigo, existente, ""
    chave = await fonte.chave_do_produto(codigo)
    if chave:
        # O código é o id do produto na origem, talvez com zeros na frente ("00000000029554", como sai no relatório).
        nota = "" if chave == codigo else f"O código {codigo} é o produto {chave} do {fonte.rotulo}."
        existente = await consinco.produto_por_transicao(chave) if chave != codigo else None
        if existente:
            return chave, existente, nota
        return chave, None, f"{nota} O produto {chave} não está no Consinco: importe o produto antes.".strip()
    donos = await fonte.chaves_por_codigo(codigo)
    if len(donos) > 1:
        return codigo, None, (f"O código {codigo} é código auxiliar de mais de um produto do {fonte.rotulo} "
                              f"({', '.join(donos)}). Compare de novo com o código do produto que você quer.")
    if not donos:
        return codigo, None, (f"Não achei no Consinco um produto com o código de transição {codigo}, nem no "
                              f"{fonte.rotulo} um código auxiliar {codigo}. Confira o código ou importe o produto antes.")
    dono = donos[0]
    nota = f"Achado pelo código auxiliar {codigo}: é o produto {dono} do {fonte.rotulo}."
    existente = await consinco.produto_por_transicao(dono)
    if not existente:
        # Produto cadastrado no Consinco sem o código de transição: procura pelo mesmo código de barras.
        for variante in _variantes_ean(codigo):
            achados = await consinco.codigos_de_acesso(variante, "E")
            if achados:
                return dono, achados[0], f"{nota} No Consinco, achado pelo código de barras {variante}."
        return dono, None, f"{nota} Mas ele não está no Consinco: importe o produto antes."
    return dono, existente, nota


async def _examinar(codigo: str, fonte: FontePrecos, consinco: SessaoConsinco, cfg: dict) -> dict:
    try:
        chave, produto, nota = await _achar_produto(codigo, fonte, consinco)
        if produto is None:
            return {"situacao": m.NAO_ENCONTRADO, "mensagem": nota, "comparacao": {"chave_na_fonte": chave}}
        id_produto = produto.get("idProduto")
        preco_consinco, descricao = preco_da_embalagem(
            await consinco.precos(id_produto, cfg["empresa"], cfg["segmento"]), cfg["embalagem"])
        preco_fonte = await fonte.preco(chave)
    except (SessaoExpirada, FalhaGeral):
        raise  # vale para todos os itens: para a comparação inteira
    except ErroConector as e:
        return {"situacao": m.PENDENTE, "mensagem": e.mensagem + " Clique em Comparar de novo os que faltam.",
                "comparacao": None}

    comparacao = {"id_produto": id_produto, "id_familia": produto.get("idFamilia"), "chave_na_fonte": chave,
                  "descricao": descricao,
                  "preco_consinco": preco_consinco, "preco_fonte": preco_fonte}
    resumo = {"resumo": (descricao or f"Produto {id_produto}")[:300], "comparacao": comparacao}
    if preco_fonte is None:
        return {**resumo, "situacao": m.NAO_ENCONTRADO,
                "mensagem": f"{nota} O produto {chave} não tem preço no {fonte.rotulo} (loja do parâmetro precos_loja_vf).".strip()}
    if preco_consinco is not None and abs(preco_consinco - preco_fonte) <= cfg["tolerancia"]:
        return {**resumo, "situacao": m.SEM_DIVERGENCIA, "mensagem": nota}
    enviado = cfg["enviados"].get(id_produto)
    if enviado:
        comparacao["enviado"] = enviado
        if aguardando(enviado, cfg["aguardar_horas"]) and abs(enviado["preco"] - preco_fonte) <= cfg["tolerancia"]:
            # O preço da origem já foi enviado e está esperando virar preço de venda: não há o que gravar.
            return {**resumo, "situacao": m.GRAVADO, "mensagem": f"{nota} {aviso_base(enviado)}".strip()}
    return {**resumo, "situacao": m.PENDENTE, "mensagem": f"{nota} {aviso_envio(enviado) if enviado else ''}".strip()}


async def criar_lote_todos(s: AsyncSession, *, fonte: str, usuario: str) -> m.Lote | None:
    """O lote da sincronização de todos os produtos, ainda vazio: os códigos vêm do Consinco, em segundo plano
    (sincronizar_todos). None se já há uma em andamento."""
    em_andamento = await s.scalar(select(m.Lote.id).where(m.Lote.tipo == TIPO_TODOS, m.Lote.situacao == "preparando"))
    if em_andamento is not None:
        return None
    lote = m.Lote(tipo=TIPO_TODOS, fonte=fonte, criado_por=usuario, total=0,
                  mensagem="Lendo no Consinco os produtos cadastrados…")
    s.add(lote)
    await s.commit()
    return lote


def _codigo_de_transicao(codigo) -> str:
    """O código I como o C5Facil usa: o id do produto na origem, sem os zeros da frente (o produto 23 foi gravado uma
    vez como "00000000000023")."""
    texto = str(codigo or "").strip()
    return (texto.lstrip("0") or "0") if texto.isdigit() else texto


def chaves_dos_cadastrados(codigos: list[dict]) -> tuple[list[str], int]:
    """Dos códigos do Consinco: o código de transição de cada produto (um por produto, em ordem numérica) e quantos
    produtos não têm código de transição (cadastrados na tela sem ele; ficam de fora)."""
    por_produto: dict = {}
    produtos = set()
    for c in codigos:
        produtos.add(c.get("idProduto"))
        if str(c.get("tipoCodigo") or "").upper() == "I" and str(c.get("codigoAcesso") or "").strip():
            por_produto.setdefault(c.get("idProduto"), _codigo_de_transicao(c["codigoAcesso"]))
    chaves = sorted(dict.fromkeys(por_produto.values()), key=lambda k: (not k.isdigit(), int(k) if k.isdigit() else 0, k))
    return chaves, len(produtos - set(por_produto))


async def sincronizar_todos(lote_id: int, fonte: FontePrecos, consinco: SessaoConsinco,
                            fabrica: async_sessionmaker[AsyncSession]) -> None:
    """Roda em segundo plano. Lê no Consinco os códigos de transição de todos os produtos (só leitura) e compara o
    preço de cada um, como a sincronização manual. Nada é gravado aqui."""
    async with fabrica() as s:
        lote = await s.get(m.Lote, lote_id)

        async def andamento(total: int) -> None:
            lote.mensagem = f"Lendo no Consinco os produtos cadastrados: {total} código(s) lido(s)…"
            await s.commit()

        try:
            chaves, sem_transicao = chaves_dos_cadastrados(await consinco.todos_codigos(andamento))
        except (SessaoExpirada, ErroConector) as e:
            lote.situacao = "erro"
            lote.mensagem = f"{e.mensagem} Nada foi gravado. Comece a sincronização de novo."
            await s.commit()
            return
        except Exception:
            log.exception("falha ao ler os códigos do Consinco no lote %s", lote_id)
            lote.situacao = "erro"
            lote.mensagem = ("A leitura dos produtos do Consinco parou por um erro inesperado. Nada foi gravado. "
                             "Comece a sincronização de novo; se repetir, avise o suporte.")
            await s.commit()
            return
        for chave in chaves:
            s.add(m.Proposta(lote_id=lote_id, chave_fonte=chave))
        lote.total, lote.mensagem = len(chaves), ""
        await s.commit()
    await comparar(lote_id, fonte, consinco, fabrica)
    if sem_transicao:
        async with fabrica() as s:
            lote = await s.get(m.Lote, lote_id)
            lote.mensagem = (f"{lote.mensagem} {sem_transicao} produto(s) do Consinco sem código de transição ficaram "
                             "de fora; compare-os pela Sincronização manual, pelo código de barras.").strip()
            await s.commit()


async def comparar(lote_id: int, fonte: FontePrecos, consinco: SessaoConsinco,
                   fabrica: async_sessionmaker[AsyncSession]) -> None:
    """Roda em segundo plano. Compara os códigos da lista que ainda não foram comparados; pode ser chamada de novo
    para continuar de onde parou."""
    async with fabrica() as s:
        lote = await s.get(m.Lote, lote_id)
        lote.situacao, lote.mensagem = "preparando", ""
        await s.commit()
        try:
            cfg = {**configuracao(await carregar(s)), "enviados": await envios_anteriores(s)}
            todas = (await s.scalars(select(m.Proposta).where(m.Proposta.lote_id == lote_id)
                                     .order_by(m.Proposta.id))).all()
            pendentes = [p for p in todas if p.situacao == m.PENDENTE and not p.comparacao]
            vistos = {p.comparacao.get("id_produto"): p.chave_fonte for p in todas
                      if p.comparacao and p.comparacao.get("id_produto") and p.situacao != m.REPETIDO}
            lote.processados = lote.total - len(pendentes)
            await s.commit()

            ignorados = set()
            for i in range(0, len(pendentes), PARALELO):
                grupo = pendentes[i:i + PARALELO]
                for proposta, r in zip(grupo, await asyncio.gather(*(_examinar(p.chave_fonte, fonte, consinco, cfg)
                                                                     for p in grupo))):
                    id_produto = (r.get("comparacao") or {}).get("id_produto")
                    if id_produto and id_produto in vistos:
                        # Outro código do mesmo produto, que já está na lista: este sai dela (e do total).
                        ignorados.add(proposta.id)
                        await s.delete(proposta)
                        lote.total = max(0, (lote.total or 0) - 1)
                        continue
                    if id_produto:
                        vistos[id_produto] = proposta.chave_fonte
                    for campo, valor in r.items():
                        setattr(proposta, campo, valor)
                    lote.processados += 1
                await s.commit()
            contagem = {}
            for p in todas:
                if p.id not in ignorados:
                    contagem[p.situacao] = contagem.get(p.situacao, 0) + 1
            lote.situacao = "pronto"
            lote.mensagem = (f"{contagem.get(m.PENDENTE, 0)} com preço diferente, "
                             f"{contagem.get(m.SEM_DIVERGENCIA, 0)} com preço igual.")
        except FalhaGeral as e:
            lote.situacao, lote.mensagem = "erro", e.mensagem + " Depois clique em Comparar de novo os que faltam."
        except ErroConector as e:
            lote.situacao, lote.mensagem = "erro", e.mensagem
        except Exception:
            log.exception("falha ao comparar preços no lote %s", lote_id)
            lote.situacao = "erro"
            lote.mensagem = "A comparação parou por um erro inesperado. Clique em Comparar de novo os que faltam; se repetir, avise o suporte."
        await s.commit()


async def gravar_preco(s: AsyncSession, proposta: m.Proposta, novo_preco: float, consinco: SessaoConsinco) -> None:
    """Grava um item marcado pelo operador. Antes, relê o preço no Consinco: se já está igual, não grava.
    Depois, relê de novo para conferir. Sem resposta, o item fica “verificar” e só volta a gravar após nova consulta."""
    if novo_preco <= 0:
        raise ErroConector("O preço precisa ser maior que zero.")

    params = await carregar(s)
    cfg = configuracao(params)
    escritor = escritor_de(params)
    id_produto = proposta.comparacao["id_produto"]
    referencia = referencia_preco(proposta.comparacao.get("chave_na_fonte") or proposta.chave_fonte)

    async with _travas.setdefault(id_produto, asyncio.Lock()):  # dois envios do mesmo item não gravam duas vezes
        await s.refresh(proposta)
        if proposta.situacao not in (m.PENDENTE, m.FALHA, m.VERIFICAR):
            raise ErroConector(f"Este item está como “{m.ROTULOS[proposta.situacao]}” e não pode ser gravado agora.")

        atual, _ = preco_da_embalagem(await consinco.precos(id_produto, cfg["empresa"], cfg["segmento"]),
                                      cfg["embalagem"])
        if atual is not None and abs(atual - novo_preco) < 0.005:
            proposta.situacao = m.GRAVADO if proposta.situacao == m.VERIFICAR else m.SEM_DIVERGENCIA
            proposta.mensagem = f"O Consinco já está com {_brl(atual)}. Nada foi gravado agora."
            await s.commit()
            return

        enviado = (await envios_anteriores(s, referencia)).get(id_produto)
        if aguardando(enviado, cfg["aguardar_horas"]) and abs(enviado["preco"] - novo_preco) < 0.005:
            proposta.situacao = m.GRAVADO
            proposta.mensagem = aviso_base(enviado) + " Nada foi gravado agora."
            await s.commit()
            return

        proposta.aprovada = {"preco": novo_preco, "preco_consinco_antes": atual}
        proposta.atualizado_por = consinco.usuario
        try:
            resultado = await escritor.gravar(
                consinco, id_produto=id_produto, empresa=cfg["empresa"], segmento=cfg["segmento"],
                embalagem=cfg["embalagem"], preco=novo_preco, motivo=cfg["motivo"], referencia=referencia,
            )
        except SessaoExpirada as e:
            proposta.mensagem = e.mensagem
            await s.commit()
            raise
        except ResultadoIncerto as e:
            proposta.situacao, proposta.mensagem = m.VERIFICAR, e.mensagem
            await s.commit()
            raise
        except LimiteDeEscritas as e:  # não foi processada: o item continua como estava
            proposta.mensagem = e.mensagem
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
            depois, _ = preco_da_embalagem(await consinco.precos(id_produto, cfg["empresa"], cfg["segmento"]),
                                           cfg["embalagem"])
        except SessaoExpirada:
            raise
        except ErroConector:
            return
        if depois is None or abs(depois - novo_preco) >= 0.005:
            mostra = _brl(depois) if depois is not None else "nenhum preço"
            proposta.mensagem = (f"Preço base {_brl(novo_preco)} gravado{_registro((resultado or {}).get('seq_log_preco'))}. "
                                 f"O preço de venda ainda mostra {mostra}. {COMO_APLICAR}")
            await s.commit()


# --- gravação dos marcados (em segundo plano) ---

@dataclass
class Gravacao:
    """Andamento da gravação dos preços marcados de um lote. Fica só na memória do C5Facil: o resultado de cada item
    fica na proposta dele, e um item que não chegou a ser gravado continua marcável."""
    total: int
    feitos: int = 0
    gravados: int = 0
    problemas: list[str] = field(default_factory=list)
    situacao: str = "andamento"  # andamento | pronto
    mensagem: str = ""
    aviso: str = ""  # pausa pedida pelo Consinco, enquanto dura


# Vezes que o mesmo preço é tentado quando o Consinco recusa por excesso de gravações (429).
LIMITE_TENTATIVAS = 3


async def gravar_marcados(lote_id: int, itens: list[tuple[int, float]], consinco: SessaoConsinco,
                          fabrica: async_sessionmaker[AsyncSession], gravacao: Gravacao) -> None:
    """Grava, um por um, os preços que o operador marcou (cada marcado é uma aprovação). Cada item passa por
    gravar_preco: consulta o Consinco antes, grava sozinho e confere depois. O conector segura o ritmo abaixo do limite
    de gravações por minuto do Consinco; se ainda assim vier a recusa (429), o item não foi processado e é tentado de
    novo depois da pausa, passando outra vez pela consulta (até LIMITE_TENTATIVAS vezes). Para na sessão expirada e na
    gravação desligada; os que faltam continuam como estavam."""
    parou = ""
    try:
        async with fabrica() as s:
            for proposta_id, preco in itens:
                proposta = await s.get(m.Proposta, proposta_id)
                if proposta is None or proposta.lote_id != lote_id:
                    gravacao.feitos += 1
                    continue
                try:
                    for tentativa in range(1, LIMITE_TENTATIVAS + 1):
                        try:
                            await gravar_preco(s, proposta, preco, consinco)
                            break
                        except LimiteDeEscritas:
                            if tentativa == LIMITE_TENTATIVAS:
                                raise
                            gravacao.aviso = ("O Consinco pediu uma pausa (limite de gravações por minuto). "
                                              "O C5Facil continua sozinho em cerca de um minuto.")
                    gravacao.aviso = ""
                    gravacao.gravados += proposta.situacao == m.GRAVADO
                except LimiteDeEscritas as e:
                    parou = e.mensagem
                    break
                except SessaoExpirada as e:
                    parou = e.mensagem
                    break
                except ErroConector as e:
                    if "não está disponível" in e.mensagem:
                        parou = e.mensagem
                        break
                    gravacao.problemas.append(f"{proposta.resumo or proposta.chave_fonte}: {e.mensagem}")
                gravacao.feitos += 1
    except Exception:
        log.exception("falha ao gravar os preços marcados do lote %s", lote_id)
        parou = "A gravação parou por um erro inesperado. Confira a situação de cada item; se repetir, avise o suporte."
    faltam = gravacao.total - gravacao.feitos
    texto = f"{gravacao.gravados} preço(s) gravado(s)."
    if parou:
        texto += f" A gravação parou: {parou} {faltam} item(ns) não foram enviados e continuam marcáveis."
    if gravacao.problemas:
        texto += (f" Problemas em {len(gravacao.problemas)}: " + " | ".join(gravacao.problemas[:10])
                  + (" | …" if len(gravacao.problemas) > 10 else ""))
    gravacao.situacao, gravacao.mensagem = "pronto", texto


# --- preço do produto recém-importado ---

async def gravar_preco_novo(s: AsyncSession, consinco: SessaoConsinco, *, id_produto: int, chave: str,
                            preco: float) -> dict:
    """Grava o preço aprovado na proposta de importação, depois que o produto existe no Consinco.
    Consulta antes (preço de venda e envios recentes): não manda de novo o que já está lá ou esperando.
    Devolve {"mensagem", "seq_log_preco"}; levanta ErroConector (e ResultadoIncerto) como as outras escritas."""
    params = await carregar(s)
    cfg = configuracao(params)
    escritor = escritor_de(params)
    referencia = referencia_preco(chave)
    atual, _ = preco_da_embalagem(await consinco.precos(id_produto, cfg["empresa"], cfg["segmento"]), cfg["embalagem"])
    if atual is not None and abs(atual - preco) < 0.005:
        return {"mensagem": f"O preço de venda no Consinco já é {_brl(preco)}."}
    enviado = (await envios_anteriores(s, referencia)).get(id_produto)
    if aguardando(enviado, cfg["aguardar_horas"]) and abs(enviado["preco"] - preco) < 0.005:
        return {"mensagem": aviso_base(enviado), "seq_log_preco": enviado.get("seq_log_preco")}
    resultado = await escritor.gravar(consinco, id_produto=id_produto, empresa=cfg["empresa"],
                                      segmento=cfg["segmento"], embalagem=cfg["embalagem"], preco=preco,
                                      motivo=cfg["motivo"], referencia=referencia)
    seq = (resultado or {}).get("seq_log_preco")
    return {"mensagem": f"Preço base {_brl(preco)} gravado{_registro(seq)}. {COMO_APLICAR}", "seq_log_preco": seq}
