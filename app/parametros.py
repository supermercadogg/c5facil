"""Parâmetros de negócio e equivalências. Os valores vivem no banco e são editados na tela Configurações;
aqui ficam só a lista de chaves conhecidas, com o valor inicial e a explicação para o operador."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Equivalencia, Parametro

PADROES: dict[str, tuple[str, str]] = {
    # chave: (valor inicial, descrição)
    "cadastro_produto_api": (
        "smprodutos",
        "Como o produto novo é gravado no Consinco. smprodutos = SMProdutosAPI: um POST cria família, produto e "
        "códigos, e a família recebe ajustes depois (o IPI conforme NCM falha, veja pendências). estruturais = "
        "CadastrosEstruturaisAPI: um POST para cada parte (família, embalagem, divisão, fornecedor, lista de venda, "
        "produto e cada código), com todos os campos já no primeiro envio. Um cadastro começado por um método termina "
        "por ele.",
    ),
    "tributacao_padrao": ("999", "Tributação dos produtos novos. 999 = A DEFINIR; a Mix Fiscal classifica depois."),
    "origem_padrao": (
        "0",
        "Origem da mercadoria (Tabela A do CST) quando a origem não informa. 0 = Nacional.",
    ),
    "divisao_padrao": ("1", "Número da divisão do Consinco onde as famílias novas são criadas. 1 = VAREJO."),
    "comprador_padrao": ("1", "Código do comprador das famílias novas."),
    "finalidade_familia": ("R", "Finalidade das famílias novas. R = Mercadoria para revenda."),
    "forma_abastecimento": ("L", "Forma de abastecimento das famílias novas (código do cadastro do Consinco)."),
    "marca_padrao": ("1", "Marca das famílias novas quando o produto não tem equivalência de marca. 1 = SEM MARCA."),
    "categoria_padrao": (
        "",
        "Categoria (árvore mercadológica) das famílias novas. Vazio = a família fica sem "
        "categoria e é classificada depois, na tela do Consinco.",
    ),
    "permite_multiplicacao": ("N", "Se as famílias novas aceitam multiplicação de quantidade no PDV (S/N)."),
    "familia_ipi_conforme_ncm": (
        "N",
        "Se o IPI das famílias novas é atualizado conforme o NCM (S/N). Sem esse ajuste a API grava S. "
        "Vazio = o C5Facil não mexe nesse campo (ajuste na tela de família do Consinco).",
    ),
    "familia_lista_venda": (
        "1", "Número da lista de venda das famílias novas (obrigatória no Consinco). Vazio = não vincula.",
    ),
    "familia_lista_venda_status": (
        "A", "Status da lista de venda das famílias novas. A = Ativa (na tela, Mix marcado); I = Inativa (Mix desmarcado).",
    ),
    "familia_vasilhame": ("N", "Se as famílias novas são vasilhame (S/N). Sem esse campo a API grava I, e não N."),
    "familia_checa_peso": (
        "S",
        "Se o recebimento compara o peso com o cadastro nas famílias novas: S = Sim; N = Não, produto com peso; "
        "E = Não, produto sem peso. Só no cadastro pelo CadastrosEstruturais.",
    ),
    "familia_fator_atendimento": (
        "1", "Fator de atendimento da divisão das famílias novas. Só no cadastro pelo CadastrosEstruturais.",
    ),
    "familia_margem_lucro": (
        "0", "Margem de lucro (%) da divisão das famílias novas. Só no cadastro pelo CadastrosEstruturais.",
    ),
    "produto_processo_fabricacao": (
        "S",
        "Processo de fabricação dos produtos novos. S = Nenhum processo de produção (revenda). Só no cadastro pelo "
        "CadastrosEstruturais, que exige o campo.",
    ),
    "ncm_inexistente": (
        "impedir",
        "O que fazer quando o NCM da família nova não existe (ou está inativo) no cadastro de NCM do Consinco. "
        "impedir = a proposta não é aprovada até o NCM ser corrigido ou cadastrado no Consinco; avisar = só avisa. "
        "O Consinco grava assim mesmo, mas isso atrapalha outras funções dele.",
    ),
    "pis_cofins_tabela_vf": (
        "Geral",
        "De qual tabela do imposto federal do Varejo Fácil vêm os CSTs de PIS e COFINS: Geral, Varejo, Atacado ou Simples.",
    ),
    "pis_cofins_regime_vf": (
        "",
        "Regime dos CSTs de PIS e COFINS no Varejo Fácil. Vazio = normal (cstEntrada/cstSaida); Presumido = "
        "cstEntradaPresumido/cstSaidaPresumido; Simples = cstEntradaSimples/cstSaidaSimples.",
    ),
    "embalagem_sigla_padrao": ("UN", "Sigla da embalagem quando a unidade do produto não tem equivalência cadastrada."),
    "fornecedor_cnpj_padrao": ("", "CNPJ usado quando o produto de origem não tem fornecedor."),
    "fornecedor_tipo_padrao": (
        "D", "Tipo dos fornecedores novos quando não há equivalência de tipo de fornecedor. D = Distribuidor.",
    ),
    "fornecedor_condicao_frete": ("C", "Condição de frete dos fornecedores novos. C = CIF."),
    "fornecedor_micro_empresa": ("N", "Se os fornecedores novos são microempresa (S/N)."),
    "fornecedor_pais": ("BRASIL", "País dos fornecedores novos, como está no cadastro de cidades do Consinco."),
    "codigo_interno_tipo": (
        "B",
        "Tipo de código com que o código do produto na origem entra no Consinco para venda no caixa, quando o produto "
        "não tem código de barras. B = Interno; E = EAN.",
    ),
    "precos_loja_vf": ("1", "Loja do Varejo Fácil de onde vem o preço (na importação e na sincronização)."),
    "precos_empresa_consinco": ("1", "Número da empresa do Consinco cujo preço é comparado."),
    "precos_segmento_consinco": ("1", "Número do segmento do Consinco cujo preço é comparado."),
    "precos_embalagem_consinco": ("1", "Quantidade da embalagem do Consinco cujo preço é comparado (1 = unidade)."),
    "precos_tolerancia": ("0.00", "Diferença em reais abaixo da qual o preço é considerado igual."),
    "precos_gravacao": (
        "precificacao",
        "Como o preço é gravado no Consinco: precificacao = API de Precificação (na importação, vai logo depois do "
        "produto); indisponivel = não grava (a importação não leva preço e a sincronização só compara).",
    ),
    "precos_aguardar_horas": (
        "48",
        "Horas em que um preço já enviado ao Consinco é tratado como preço base esperando a geração e a validação. "
        "Nesse tempo, o C5Facil não manda o mesmo preço de novo.",
    ),
    "precos_motivo": ("SINCRONIZACAO C5FACIL", "Motivo da alteração de preço que fica registrado no Consinco."),
}

# Tipos de equivalência: (tipo, descrição do valor da origem, descrição do valor no Consinco)
TIPOS_EQUIVALENCIA = {
    "unidade": ("Unidade de venda na origem (ex.: UN, KG)", "Sigla da embalagem no Consinco"),
    "marca": ("Código da marca na origem", "Código da marca no Consinco"),
    "tipo_fornecedor": ("Tipo de fornecedor na origem (ex.: DISTRIBUIDORA)", "Tipo de fornecedor no Consinco (ex.: D)"),
    "tipo_logradouro": ("Primeira palavra do endereço na origem (ex.: RUA, AV)", "Tipo de logradouro no Consinco"),
}


async def semear(s: AsyncSession) -> None:
    """Cria os parâmetros que ainda não existem e atualiza as explicações. Nunca sobrescreve valor já configurado."""
    existentes = {p.chave: p for p in (await s.scalars(select(Parametro))).all()}
    for chave, (valor, descricao) in PADROES.items():
        if chave not in existentes:
            s.add(Parametro(chave=chave, valor=valor, descricao=descricao))
        elif existentes[chave].descricao != descricao:
            existentes[chave].descricao = descricao
    await s.commit()


async def carregar(s: AsyncSession) -> dict[str, str]:
    valores = {chave: valor for chave, (valor, _) in PADROES.items()}
    for p in (await s.scalars(select(Parametro))).all():
        valores[p.chave] = p.valor
    return valores


async def equivalente(s: AsyncSession, tipo: str, fonte: str, valor_fonte) -> str | None:
    if valor_fonte in (None, ""):
        return None
    return await s.scalar(
        select(Equivalencia.valor_consinco).where(
            Equivalencia.tipo == tipo, Equivalencia.fonte == fonte, Equivalencia.valor_fonte == str(valor_fonte)
        )
    )
