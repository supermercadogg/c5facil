"""O ícone "i" de cada campo: toda chave usada nas telas precisa estar no mapa de campos das APIs."""

import re
from pathlib import Path

from app.importacao.fornecedor import LIMITES
from app.parametros import PADROES, TIPOS_EQUIVALENCIA
from app.web.campos_api import CAMPOS, CAMPOS_TELA
from app.web.importacao import CAMPOS as CAMPOS_PROPOSTA

TEMPLATES = Path(__file__).parent.parent / "app" / "templates"


def test_toda_chave_fixa_das_telas_esta_no_mapa():
    usadas = {chave for arquivo in TEMPLATES.rglob("*.html")
              for chave in re.findall(r"info\('([^']+)'\)", arquivo.read_text(encoding="utf-8"))}
    assert usadas and usadas <= set(CAMPOS), usadas - set(CAMPOS)


def test_campos_montados_nas_telas_estao_no_mapa():
    esperadas = {c for c in CAMPOS_PROPOSTA if c != "familia_modo"}  # o rádio tem um "i" em cada opção
    esperadas |= {f"forn:{c}" for c in [*LIMITES, "documento", "contribuinte_icms", "produtor_rural", "tipo", "uf"]}
    esperadas |= {f"param:{c}" for c in PADROES} | {f"equiv:{t}" for t in TIPOS_EQUIVALENCIA}
    assert esperadas <= set(CAMPOS), esperadas - set(CAMPOS)


def test_mesma_rota_aparece_uma_vez_com_os_campos_juntos():
    assert CAMPOS_TELA["embalagem_compra_qtd"]["consinco"] == [
        ("POST SMProdutosAPI/api/v4/produtos/produto",
         ["dadosFamilia.embalagem[1].QtdEmbalagem", "dadosFamilia.embalagem[1].QtdUnitEmbalagem",
          "dadosFamilia.divisoes[0].embalagemCompraPadrao"]),
        ("POST CadastrosEstruturaisAPI/api/v1/Familia/embalagem", ["qtdPorEmbalagem, qtdUnidEmbalagem (2º POST)"]),
        ("POST CadastrosEstruturaisAPI/api/v1/Familia/divisao", ["padraoEmbCompra"]),
    ]



def test_colunas_da_lista_de_importacao_estao_no_mapa():
    from app.lista.servico import COLUNAS

    assert {c[3] for c in COLUNAS} <= set(CAMPOS), {c[3] for c in COLUNAS} - set(CAMPOS)
