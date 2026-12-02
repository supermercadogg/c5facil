"""Natureza da receita da família nova (EFD-Contribuições, tabelas 4.3.10 a 4.3.17).

No Consinco, cada natureza é um item de uma tabela auxiliar de PIS/COFINS (GET /api/v1/Tributacao/tabela-pis-cofins).
A família guarda o código do item em codNatRec (como número: "004" vira 4) e o idItem em seqNatRec. O mesmo código
aparece em mais de uma tabela; quem diz a tabela é o CST de saída do PIS/COFINS. O produto do VF traz só o código
(naturezaDeImpostoFederalId, apesar do nome), e a proposta procura o item de mesmo código nas tabelas do CST.
Testes de 02/12/2026 em docs/testes-postman (família 281: código 918, idItem 530, tabela 4.3.13, CST 06).
"""

from app.conectores.consinco import SessaoConsinco
from app.conectores.erros import ErroConector, SessaoExpirada

# Tabela do SPED (campo `codigo` da tabela no Consinco) -> CSTs de saída que usam a tabela. É o layout da
# EFD-Contribuições, não decisão de negócio; a descrição de cada tabela no Consinco diz o mesmo.
CSTS_DA_TABELA = {
    "4.3.10": ("02", "04"),  # monofásica, alíquotas diferenciadas
    "4.3.11": ("03", "04"),  # monofásica, alíquotas por unidade de medida
    "4.3.12": ("05",),  # substituição tributária
    "4.3.13": ("06",),  # alíquota zero
    "4.3.14": ("07",),  # isenção
    "4.3.15": ("08",),  # sem incidência
    "4.3.16": ("09",),  # suspensão
    "4.3.17": ("02",),  # outros produtos com alíquotas diferenciadas
}
DESCRICAO_MAX = 110  # caracteres da descrição na lista da tela (a do SPED chega a 500)


def numero(codigo) -> int | None:
    """O código como número: o VF tem 4 e o Consinco, "004"."""
    try:
        return int(str(codigo).strip())
    except (TypeError, ValueError):
        return None


def cst_de_saida(campos: dict) -> str:
    """O CST de saída que escolhe a tabela: o do PIS; sem ele, o da COFINS (normalmente são iguais)."""
    return str(campos.get("cst_pis_saida") or "").strip() or str(campos.get("cst_cofins_saida") or "").strip()


def usa_natureza(cst: str) -> bool:
    return any(cst in csts for csts in CSTS_DA_TABELA.values())


def tabelas_do_cst(tabelas: list[dict], cst: str) -> list[dict]:
    """As tabelas do Consinco (com os itens) que valem para o CST, na ordem do SPED."""
    por_codigo = {str(t.get("codigo") or "").strip(): t for t in tabelas}
    return [por_codigo[c] for c, csts in CSTS_DA_TABELA.items() if cst in csts and c in por_codigo]


def _itens(tabela: dict) -> list[dict]:
    return tabela.get("tabelaAuxiliarPCItens") or []


def com_codigo(tabelas: list[dict], codigo) -> list[tuple[dict, dict]]:
    """(tabela, item) de cada item com este código."""
    alvo = numero(codigo)
    return [(t, i) for t in tabelas for i in _itens(t) if alvo is not None and numero(i.get("codigo")) == alvo]


def por_id(tabelas: list[dict], id_item) -> tuple[dict, dict] | None:
    alvo = numero(id_item)
    return next(((t, i) for t in tabelas for i in _itens(t) if alvo is not None and numero(i.get("idItem")) == alvo),
                None)


def proposta_do_vf(tabelas: list[dict], codigo_vf: str) -> str:
    """O idItem do código do VF nas tabelas do CST. Vazio se nenhum item ou mais de um tem esse código (no CST 04, os
    códigos 101 a 113 estão nas duas tabelas): o operador escolhe."""
    achados = com_codigo(tabelas, codigo_vf)
    return str(achados[0][1]["idItem"]) if len(achados) == 1 else ""


def _curta(texto: str) -> str:
    texto = " ".join(str(texto or "").split())
    return texto if len(texto) <= DESCRICAO_MAX else texto[:DESCRICAO_MAX - 1].rstrip() + "…"


def opcoes(tabelas: list[dict]) -> list[dict]:
    """A lista da tela: uma por tabela, com os itens em ordem de código."""
    return [{
        "codigo": str(t.get("codigo") or ""),
        "descricao": _curta(t.get("descricao")),
        "itens": [{"id": str(i.get("idItem")), "codigo": str(i.get("codigo") or "").strip(),
                   "descricao": _curta(i.get("descricao")), "completa": " ".join(str(i.get("descricao") or "").split())}
                  for i in sorted(_itens(t), key=lambda i: (numero(i.get("codigo")) is None, numero(i.get("codigo")) or 0))
                  if i.get("idItem") is not None],
    } for t in tabelas]


def aviso(tabelas: list[dict], cst: str, escolhido: str, codigo_vf: str, vf_lido: bool) -> str | None:
    """O que a tela diz ao lado da lista, ou None se está tudo certo."""
    if escolhido:
        achado = por_id(tabelas, escolhido)
        if achado is None:
            return f"A natureza escolhida não é das tabelas do CST de saída {cst}. Escolha de novo na lista."
        if codigo_vf and numero(codigo_vf) != numero(achado[1].get("codigo")):
            return f"Diferente do Varejo Fácil, que tem a natureza {codigo_vf}."
        return None
    if not vf_lido:
        return ("A natureza do Varejo Fácil não foi lida nesta proposta (preparada antes de 02/12/2026). "
                f"Escolha na lista: o CST de saída {cst} pede uma.")
    if not codigo_vf:
        return f"O Varejo Fácil não tem natureza da receita neste produto. Escolha na lista: o CST de saída {cst} pede uma."
    achados = com_codigo(tabelas, codigo_vf)
    if not achados:
        return (f"A natureza {codigo_vf} do Varejo Fácil não está nas tabelas do CST de saída {cst} no Consinco. "
                "Confira o CST e escolha a natureza na lista.")
    if len(achados) > 1:
        return (f"A natureza {codigo_vf} do Varejo Fácil está em mais de uma tabela do CST de saída {cst} "
                f"({' e '.join(str(t.get('codigo')) for t, _ in achados)}). Escolha qual na lista.")
    return f"Escolha a natureza na lista: o CST de saída {cst} pede uma (no Varejo Fácil é a {codigo_vf})."


async def proposta(consinco: SessaoConsinco, campos: dict, codigo_vf: str) -> str:
    """O idItem que a proposta traz preenchido (vazio se o CST não usa natureza ou o código não decide sozinho)."""
    cst = cst_de_saida(campos)
    if not codigo_vf or not usa_natureza(cst):
        return ""
    try:
        return proposta_do_vf(tabelas_do_cst(await consinco.tabelas_pis_cofins(), cst), codigo_vf)
    except SessaoExpirada:
        raise
    except ErroConector:
        return ""  # a tela diz o que houve (para_tela)


async def para_tela(consinco: SessaoConsinco, campos: dict, dados_fonte: dict | None) -> dict:
    """{"cst", "tabelas" (a lista, vazia se não há o que escolher), "aviso", "mensagem" (quando não há lista)}."""
    cst = cst_de_saida(campos)
    tela = {"cst": cst, "tabelas": [], "aviso": None, "mensagem": ""}
    if not usa_natureza(cst):
        tela["mensagem"] = (f"o CST de saída {cst} não usa; não vai." if cst
                            else "sem CST de saída de PIS/COFINS, não vai.")
        return tela
    try:
        do_cst = tabelas_do_cst(await consinco.tabelas_pis_cofins(), cst)
    except SessaoExpirada:
        raise
    except ErroConector as e:
        tela["mensagem"] = f"não foi possível ler as naturezas no Consinco ({e.mensagem}). Atualize a página."
        return tela
    if not do_cst:
        tabelas = ", ".join(c for c, csts in CSTS_DA_TABELA.items() if cst in csts)
        tela["mensagem"] = f"o Consinco não tem a tabela {tabelas} do CST de saída {cst}; não vai."
        return tela
    dados = dados_fonte or {}
    tela["tabelas"] = opcoes(do_cst)
    tela["aviso"] = aviso(do_cst, cst, str(campos.get("natureza_receita") or "").strip(),
                          str(dados.get("natureza_receita") or ""), "natureza_receita" in dados)
    return tela


async def aprovada(consinco: SessaoConsinco, campos: dict, *, obrigatoria: bool) -> tuple[dict | None, str | None]:
    """A natureza aprovada, conferida no Consinco (leitura nova, sem a cópia da tela). Devolve ({"valor" (código, como
    no Consinco), "id_item", "tabela"} ou None se não vai, erro para o operador ou None)."""
    cst = cst_de_saida(campos)
    escolhido = str(campos.get("natureza_receita") or "").strip()
    if not usa_natureza(cst):
        if escolhido:
            return None, (f"O CST de saída {cst or '(vazio)'} não usa natureza da receita. Deixe a natureza sem "
                          "escolha ou corrija o CST.")
        return None, None
    do_cst = tabelas_do_cst(await consinco.tabelas_pis_cofins(copia=False), cst)
    if not do_cst:
        return None, None  # o Consinco não tem a tabela: não há o que escolher (a tela avisa)
    if not escolhido:
        return None, (f"O CST de saída {cst} pede a natureza da receita. Escolha uma na lista." if obrigatoria else None)
    achado = por_id(do_cst, escolhido)
    if achado is None:
        return None, f"A natureza escolhida não é das tabelas do CST de saída {cst}. Escolha de novo na lista."
    tabela, item = achado
    return {"valor": str(item.get("codigo") or "").strip(), "id_item": item["idItem"],
            "tabela": str(tabela.get("codigo") or "")}, None
