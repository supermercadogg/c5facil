"""Leitura do XML de uma NF-e (nota completa, com ou sem o protocolo da SEFAZ). Só lê: o arquivo não é alterado.

Devolve só o que a proposta de importação mostra: chave, número, emitente e, de cada item, código, descrição, EANs,
unidades, NCM e CEST. O resumo da SEFAZ (resNFe, que vem antes da manifestação do destinatário) não tem itens."""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

NS = "{http://www.portalfiscal.inf.br/nfe}"
TAMANHO_MAXIMO = 20 * 1024 * 1024  # uma NF-e tem bem menos que isso; arquivo maior não é NF-e


@dataclass
class ItemNfe:
    n_item: int
    codigo: str = ""
    descricao: str = ""
    ean: str = ""
    unidade: str = ""
    quantidade: float | None = None
    ean_tributado: str = ""
    unidade_tributada: str = ""
    quantidade_tributada: float | None = None
    ncm: str = ""
    cest: str = ""


@dataclass
class Nfe:
    """situacao: nota | resumo | ignorado (XML que não é NF-e, ex.: evento) | invalido (não deu para ler)."""

    situacao: str
    mensagem: str = ""
    chave: str = ""
    numero: str = ""
    serie: str = ""
    data_emissao: str = ""
    emitente_documento: str = ""
    emitente_nome: str = ""
    itens: list[ItemNfe] = field(default_factory=list)


def _texto(no, caminho: str) -> str:
    achado = no.find(caminho) if no is not None else None
    return (achado.text or "").strip() if achado is not None else ""


def _digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto or "")


def gtin(texto: str) -> str:
    """O EAN como vem no XML: "SEM GTIN" (ou qualquer coisa que não seja número) conta como vazio."""
    texto = (texto or "").strip()
    return texto if texto.isdigit() else ""


def _numero(texto: str) -> float | None:
    try:
        return float(texto)
    except (TypeError, ValueError):
        return None


def _chave(raiz, inf) -> str:
    chave = _digitos((inf.get("Id") or "") if inf is not None else "")
    if len(chave) != 44:
        chave = _digitos(_texto(raiz, f".//{NS}protNFe/{NS}infProt/{NS}chNFe"))
    return chave if len(chave) == 44 else ""


def ler_nfe(conteudo: bytes) -> Nfe:
    if len(conteudo) > TAMANHO_MAXIMO:
        return Nfe("ignorado", "Arquivo grande demais para ser uma NF-e.")
    try:
        # O expat do Python não busca entidades externas (sem XXE) e limita a expansão de entidades.
        raiz = ET.fromstring(conteudo)
    except ET.ParseError as e:
        return Nfe("invalido", f"Não é um XML válido ({e}).")

    if raiz.tag == f"{NS}resNFe":
        chave = _digitos(_texto(raiz, f"{NS}chNFe"))
        return Nfe("resumo", "Só o resumo da nota, sem os itens (falta a manifestação do destinatário na SEFAZ).",
                   chave=chave if len(chave) == 44 else "", emitente_documento=_texto(raiz, f"{NS}CNPJ") or _texto(raiz, f"{NS}CPF"),
                   emitente_nome=_texto(raiz, f"{NS}xNome"), data_emissao=_texto(raiz, f"{NS}dhEmi")[:10])

    inf = raiz.find(f".//{NS}infNFe")
    if inf is None:
        return Nfe("ignorado", "O XML não é de uma NF-e (pode ser um evento ou outro documento).")
    chave = _chave(raiz, inf)
    if not chave:
        return Nfe("invalido", "A NF-e não tem uma chave de 44 dígitos.")

    ide, emit = inf.find(f"{NS}ide"), inf.find(f"{NS}emit")
    nota = Nfe(
        "nota",
        chave=chave,
        numero=_texto(ide, f"{NS}nNF"),
        serie=_texto(ide, f"{NS}serie"),
        data_emissao=(_texto(ide, f"{NS}dhEmi") or _texto(ide, f"{NS}dEmi"))[:10],
        emitente_documento=_texto(emit, f"{NS}CNPJ") or _texto(emit, f"{NS}CPF"),
        emitente_nome=_texto(emit, f"{NS}xNome"),
    )
    for det in inf.findall(f"{NS}det"):
        prod = det.find(f"{NS}prod")
        try:
            n_item = int(det.get("nItem") or 0)
        except ValueError:
            n_item = 0
        if prod is None or n_item <= 0:
            continue
        nota.itens.append(ItemNfe(
            n_item=n_item,
            codigo=_texto(prod, f"{NS}cProd"),
            descricao=_texto(prod, f"{NS}xProd"),
            ean=gtin(_texto(prod, f"{NS}cEAN")),
            unidade=_texto(prod, f"{NS}uCom").upper(),
            quantidade=_numero(_texto(prod, f"{NS}qCom")),
            ean_tributado=gtin(_texto(prod, f"{NS}cEANTrib")),
            unidade_tributada=_texto(prod, f"{NS}uTrib").upper(),
            quantidade_tributada=_numero(_texto(prod, f"{NS}qTrib")),
            ncm=_digitos(_texto(prod, f"{NS}NCM")),
            cest=_digitos(_texto(prod, f"{NS}CEST")),
        ))
    if not nota.itens:
        nota.mensagem = "A NF-e não tem itens."
    return nota
