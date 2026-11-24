"""Contrato das fontes. Toda fonte (VF, CSV, XLS, SysPDV, outro Consinco) entrega os mesmos objetos,
e o resto do pipeline não sabe de onde vieram. Fontes são somente leitura."""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ItemFonte:
    chave: str  # código do produto na origem; vira o código de transição (tipo I) no Consinco
    descricao: str
    descricao_reduzida: str = ""
    eans: list[str] = field(default_factory=list)
    outros_codigos: list[str] = field(default_factory=list)
    unidade: str = ""
    unidade_compra: str = ""  # embalagem em que o produto é comprado (ex.: CX)
    qtd_compra: float = 1  # quantas unidades vêm na embalagem de compra
    pesavel: bool = False
    ncm: str = ""
    cest: str = ""
    origem: str = ""  # origem da mercadoria, código da Tabela A do CST ("0" a "8"); vazio se a origem não informa
    marca_fonte: str = ""
    marca_nome: str = ""
    fornecedor_cnpj: str = ""
    fornecedor_nome: str = ""
    fornecedor_dados: dict = field(default_factory=dict)  # cadastro do fornecedor na origem (ver DadosFornecedor)
    familia_fonte: str = ""
    familia_nome: str = ""
    familia_irmaos: list[str] = field(default_factory=list)  # chaves dos outros produtos da mesma família na origem
    # PIS e COFINS: {"PIS": {"id", "descricao", "tabelas": {"Geral": {"cstEntrada", "cstSaida", ...}, ...}}, "COFINS": ...}
    impostos_federais: dict = field(default_factory=dict)
    detalhes: dict = field(default_factory=dict)  # campos originais, só para exibir


# Chaves de ItemFonte.fornecedor_dados: nome, fantasia, documento (só números), tipo_pessoa (J/F),
# inscricao_estadual, contribuinte_icms (bool), produtor_rural (bool), tipo_fornecedor (valor da origem),
# cidade, uf, bairro, logradouro, numero, complemento, cep, email.


@dataclass
class PrecoFonte:
    chave: str
    preco: float
    achado_por: str  # "transicao" ou "ean"


class FonteProdutos(Protocol):
    nome: str
    rotulo: str

    async def ler_item(self, chave: str) -> ItemFonte | None: ...

    async def chaves_por_codigo(self, codigo: str) -> list[str]:
        """Chaves dos produtos que têm este código auxiliar (EAN, código de balança...). Vazio se nenhum."""
        ...


class FontePrecos(Protocol):
    nome: str
    rotulo: str

    async def preco(self, chave: str, eans: list[str]) -> PrecoFonte | None:
        """Procura pelo código de transição; se não achar, pelos EANs."""
        ...
