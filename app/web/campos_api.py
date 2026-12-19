"""De onde vem (Varejo Fácil) e para onde vai (Consinco) cada campo das telas, em campos JSON das APIs.

Aparece no ícone “i” ao lado de cada campo, para ajudar no debug. Cada entrada tem:
  vf:       lista de (rota, campo) lidos no VF; vazia = não vem do VF.
  consinco: lista de (rota, campo) gravados ou lidos no Consinco; vazia = não vai para o Consinco.
  xml:      lista de (onde, campo) lidos do XML da NF-e de entrada (opcional).
  obs:      observação curta (opcional).
Mantenha em dia quando mudar um mapeamento em app/fontes/, app/importacao/ ou app/precos/.
"""

from app.fontes.varejofacil import DETALHES

# Varejo Fácil
VF_PRODUTO = "GET /v1/produto/produtos/{id}"
VF_CODIGOS = "GET /v1/produto/produtos/{id}/codigos-auxiliares"
VF_FORNECEDORES = "GET /v1/produto/produtos/{id}/fornecedores"
VF_FORNECEDOR = "GET /v1/pessoa/fornecedores/{id}"
VF_PRECO = "GET /v1/produto/precos?q=produtoId=={id};lojaId=={loja}"
VF_EAN = "GET /v1/produto/codigos-auxiliares?q=id=={ean}"
VF_IMPOSTO = "GET /v1/fiscal/impostos-federais/{id}"
VF_NOTAS = "GET /v1/compra/notas-fiscais?q=itens.produtoId=={id};tipoDeOperacao==ENTRADA"

# XML da NF-e de entrada (pasta NFE_XML_DIR), achado pela chave da última entrada no VF
X_ITEM = "NF-e › infNFe › det (o item do produto) › prod"
X_NOTA = "NF-e › infNFe"
X_EMITENTE = "NF-e › infNFe › emit"

# Consinco
C_PRODUTO = "POST SMProdutosAPI/api/v4/produtos/produto"
C_CODIGO = "GET CadastrosEstruturaisAPI/api/v1/Produto/produto-codigo"
C_FAMILIA = "PATCH CadastrosEstruturaisAPI/api/v1/Familia?idFamilia={id}"
C_DIVISAO = "PATCH CadastrosEstruturaisAPI/api/v1/Familia/divisao?idFamilia={id}&idDivisao={div}"
C_LISTA = "POST CadastrosEstruturaisAPI/api/v1/Familia/lista-venda"
C_FORNECEDOR = "POST CadastrosEstruturaisAPI/api/v1/Fornecedor"
C_FORN_BUSCA = "GET CadastrosEstruturaisAPI/api/v1/Fornecedor?CpfCnpjFornecedor={doc}"
C_FAMILIA_LISTA = "GET CadastrosEstruturaisAPI/api/v1/Familia?Page={n}&PageSize=500"
C_NCM_BUSCA = "GET CadastrosEstruturaisAPI/api/v1/Ncm?CodNcm={ncm}"
C_NATUREZAS = "GET CadastrosEstruturaisAPI/api/v1/Tributacao/tabela-pis-cofins?Expand=tabelaAuxiliarPCItens&PageSize=100"
C_PESSOA_BUSCA = "GET CadastrosEstruturaisAPI/api/v1/Pessoa?CPFCNPJ={doc}"
C_PRECO_LER = "GET SMProdutosAPI/api/v4/produtos/precos-produtos"
C_PRECO = "POST PrecificacaoAPI/api/v1/Preco/inclusao-preco-simples"

# Consinco, cadastro pelo CadastrosEstruturaisAPI (parâmetro cadastro_produto_api = estruturais)
E_FAMILIA = "POST CadastrosEstruturaisAPI/api/v1/Familia"
E_EMBALAGEM = "POST CadastrosEstruturaisAPI/api/v1/Familia/embalagem"
E_DIVISAO = "POST CadastrosEstruturaisAPI/api/v1/Familia/divisao"
E_CATEGORIA = "POST CadastrosEstruturaisAPI/api/v1/Familia/categoria"
E_FORNECEDOR = "POST CadastrosEstruturaisAPI/api/v1/Familia/vinculo-fornecedor"
E_PRODUTO = "POST CadastrosEstruturaisAPI/api/v1/Produto"
E_CODIGO = "POST CadastrosEstruturaisAPI/api/v1/Produto/produto-codigo"
E_FAMILIA_ERP = "GET CadastrosEstruturaisAPI/api/v1/Familia?IdFamiliaImportacaoErp={id}"
E_PRODUTO_ERP = "GET CadastrosEstruturaisAPI/api/v1/Produto?IdProdutoImportacaoErp={id}"

DIV = "dadosFamilia.divisoes[0]."


def _c(*campos: str, rota: str = C_PRODUTO) -> list[tuple[str, str]]:
    return [(rota, c) for c in campos]


CAMPOS: dict[str, dict] = {
    # ---- Importação: códigos digitados ----
    "codigos_vf": {
        "vf": [(VF_PRODUTO, "id"), (VF_EAN, "produtoId")],
        "consinco": [(C_CODIGO + "?CodigoAcesso={id}&TipoCodigo=I", "idProduto")],
        "obs": "Vale o código do produto ou um código auxiliar (EAN, código de balança). O C5Facil procura primeiro "
               "como código do produto; se não achar, como código auxiliar (o EAN-13 também com o zero que o VF põe "
               "na frente), e a proposta passa a usar o código do produto. Depois procura no Consinco como código de "
               "transição; os que existem lá são separados.",
    },
    # ---- Produto ----
    "descricao_completa": {
        "vf": [(VF_PRODUTO, "descricao")],
        "consinco": _c("dadosFamilia.familia"),
        "obs": "Vira o nome da família nova (até 35 caracteres).",
    },
    "descricao_consinco": {
        "vf": [],
        "consinco": _c("descricaoCompleta"),
        "obs": "O Consinco monta a descrição completa com o nome da família + o complemento e ignora a que vem no POST. "
               "O C5Facil manda a mesma (o CadastrosEstruturais exige o campo); na família existente, lê o nome dela "
               "no Consinco ao aprovar. A descrição genérica do produto fica igual: o SMProdutos preenche sozinho, e "
               "no CadastrosEstruturais o C5Facil manda descricaoGenerica (até 120 caracteres).",
    },
    "descricao_reduzida": {
        "vf": [(VF_PRODUTO, "descricaoReduzida")],
        "consinco": _c("descricaoReduzida"),
        "obs": "Sem descricaoReduzida no VF, usa a descricao. Até 24 caracteres.",
    },
    "complemento": {
        "vf": [],
        "consinco": _c("complemento"),
        "obs": "O VF não tem complemento do produto: vem vazio. Até 15 caracteres; vazio não vai. Vai também no fim "
               "da descrição completa (nome da família + complemento).",
    },
    "eans": {
        "vf": [(VF_CODIGOS, "id (fator = 1)")],
        "consinco": _c("codigos[].CodigoAcesso", "codigos[].TipoCodigo = E", "codigos[].IndUtilVenda = S"),
        "obs": "O VF guarda o EAN-13 com zero à esquerda (14 dígitos); vai sem o zero.",
    },
    "outros_codigos": {
        "vf": [(VF_CODIGOS, "id (fator ≠ 1 ou com letras)"), (VF_CODIGOS, "fator")],
        "consinco": [],
        "obs": "Só informação: não é enviado.",
    },
    "codigo_transicao": {
        "vf": [(VF_PRODUTO, "id")],
        "consinco": _c("codigos[].CodigoAcesso", "codigos[].TipoCodigo = I", "codigos[].IndUtilVenda = N"),
        "obs": "Sem código de barras, o id vai também com TipoCodigo = codigo_interno_tipo e IndUtilVenda = S.",
    },
    "unidade": {
        "vf": [(VF_PRODUTO, "unidadeDeVenda")],
        "consinco": _c("dadosFamilia.embalagem[0].SiglaEmbalagem"),
        "obs": "Passa pela equivalência “unidade”.",
    },
    "embalagem_sigla": {
        "vf": [(VF_PRODUTO, "unidadeDeVenda")],
        "consinco": _c("dadosFamilia.embalagem[0].SiglaEmbalagem", "dadosFamilia.embalagem[0].QtdEmbalagem = 1"),
        "obs": "Passa pela equivalência “unidade”; sem ela, embalagem_sigla_padrao.",
    },
    "embalagem_compra_sigla": {
        "vf": [(VF_PRODUTO, "unidadeDeCompra")],
        "consinco": _c("dadosFamilia.embalagem[1].SiglaEmbalagem"),
    },
    "embalagem_compra_qtd": {
        "vf": [(VF_PRODUTO, "itensEmbalagem")],
        "consinco": _c("dadosFamilia.embalagem[1].QtdEmbalagem", "dadosFamilia.embalagem[1].QtdUnitEmbalagem",
                       DIV + "embalagemCompraPadrao"),
    },
    "pesavel": {
        "vf": [(VF_PRODUTO, "enviaBalanca"), (VF_PRODUTO, "unidadeDeVenda = KG")],
        "consinco": _c("dadosFamilia.pesavel"),
    },
    "permite_decimal": {
        "vf": [(VF_PRODUTO, "enviaBalanca"), (VF_PRODUTO, "unidadeDeVenda = KG")],
        "consinco": _c("dadosFamilia.permiteDecimal"),
    },
    "ncm": {
        "vf": [(VF_PRODUTO, "ncmId")],
        "consinco": _c("dadosFamilia.codigoNBMSH") + [(C_NCM_BUSCA, "codNcm, status")],
        "obs": "O C5Facil procura o NCM no cadastro de NCM do Consinco ao abrir a proposta e de novo ao aprovar. Se não "
               "existir ou estiver inativo, a família nova não é aprovada (parâmetro ncm_inexistente). Só para família "
               "nova.",
    },
    "cest": {"vf": [(VF_PRODUTO, "cest")], "consinco": _c("dadosFamilia.cestCodigo")},
    **{campo: {
        "vf": [(VF_PRODUTO, "itensImpostosFederais[].id"), (VF_IMPOSTO, f"tipoImposto = {imposto}"),
               (VF_IMPOSTO, f"impostoFederal<tabela>.cst{sentido}<regime>")],
        "consinco": _c(f"dadosFamilia.{api}"),
        "obs": "Tabela e regime vêm de pis_cofins_tabela_vf e pis_cofins_regime_vf. Só para família nova.",
    } for campo, imposto, sentido, api in (
        ("cst_pis_entrada", "PIS", "Entrada", "cstPISEntrada"), ("cst_pis_saida", "PIS", "Saida", "cstPISSaida"),
        ("cst_cofins_entrada", "COFINS", "Entrada", "cstCOFINSEntrada"),
        ("cst_cofins_saida", "COFINS", "Saida", "cstCOFINSSaida"))},
    "vf:PIS": {"vf": [(VF_PRODUTO, "itensImpostosFederais[].id"), (VF_IMPOSTO, "tipoImposto = PIS, descricao"),
                      (VF_IMPOSTO, "impostoFederalGeral|Varejo|Atacado|Simples.cstEntrada, cstSaida (e Presumido, Simples)")],
               "consinco": _c("dadosFamilia.cstPISEntrada", "dadosFamilia.cstPISSaida")},
    "vf:COFINS": {"vf": [(VF_PRODUTO, "itensImpostosFederais[].id"), (VF_IMPOSTO, "tipoImposto = COFINS, descricao"),
                         (VF_IMPOSTO, "impostoFederalGeral|Varejo|Atacado|Simples.cstEntrada, cstSaida (e Presumido, Simples)")],
                  "consinco": _c("dadosFamilia.cstCOFINSEntrada", "dadosFamilia.cstCOFINSSaida")},
    "natureza_receita": {
        "vf": [(VF_PRODUTO, "naturezaDeImpostoFederalId (é o código da natureza, não o id)")],
        "consinco": [(C_NATUREZAS, "codigo da tabela (4.3.10 a 4.3.17, pelo CST de saída), "
                                   "tabelaAuxiliarPCItens[].idItem, codigo, descricao"),
                     (C_FAMILIA, "codNatRec (o código, como número)"), (C_FAMILIA, "seqNatRec (o idItem)")],
        "obs": "Só para família nova. A tabela vem do CST de saída do PIS (sem ele, o da COFINS): 4.3.10 (02 e 04), "
               "4.3.11 (03 e 04), 4.3.12 (05), 4.3.13 (06), 4.3.14 (07), 4.3.15 (08), 4.3.16 (09), 4.3.17 (02). A "
               "proposta vem com o item de mesmo código do VF (comparado como número: 4 = 004); com mais de um, o "
               "operador escolhe. CST que usa natureza não é aprovado sem ela. SMProdutos: vai num PATCH logo depois "
               "do produto; se falhar, o botão Completar o cadastro confere e tenta de novo.",
    },
    "vf:natureza_receita": {
        "vf": [(VF_PRODUTO, "naturezaDeImpostoFederalId")],
        "consinco": [],
        "obs": "Apesar do nome, é o código da natureza (918), não o id da lista GET /v1/fiscal/natureza-impostos-"
               "federais. 0 = o produto não tem. Vem pré-escolhido no campo Natureza da receita.",
    },
    "origem": {
        "vf": [],
        "consinco": [(C_DIVISAO, "codOrigemTrib")],
        "obs": "Não aparece na tela: vale sempre origem_padrao (0 = Nacional; o tabelaA do VF não é usado). SMProdutos: "
               "vai num PATCH logo depois do produto; CadastrosEstruturais: vai no POST da divisão.",
    },
    "id_marca": {
        "vf": [],
        "consinco": _c("dadosFamilia.idMarca"),
        "obs": "Não aparece na tela: vale sempre marca_padrao (1 = SEM MARCA). A marca do VF não é usada.",
    },
    "fornecedor": {
        "vf": [(VF_FORNECEDORES, "fornecedorId (nivel = PRINCIPAL primeiro)"), (VF_FORNECEDOR, "nome"),
               (VF_FORNECEDOR, "numeroDoDocumento")],
        "consinco": [],
    },
    "fornecedor_cnpj": {
        "vf": [(VF_NOTAS, "documentoDaPessoa (da nota mais recente)"),
               (VF_FORNECEDORES, "fornecedorId (nivel = PRINCIPAL, só sem nota)"), (VF_FORNECEDOR, "numeroDoDocumento")],
        "xml": [(X_EMITENTE, "CNPJ (da nota mais recente com o produto)")],
        "consinco": _c("dadosFamilia.fornecedores[0].cnpj", "dadosFamilia.fornecedores[0].fornecedorPrincipal = S"),
        "obs": "Sugestão: o fornecedor da nota de entrada mais recente do produto (XML da pasta ou entrada do VF, o "
               "primeiro bloco de Dados do fornecedor); sem nota, o principal do VF. Família nova: o fornecedor "
               "principal dela. Família existente: só o do código no fornecedor (F).",
    },
    "codigo_fornecedor": {
        "vf": [(VF_FORNECEDORES, "referencia do fornecedor da nota mais recente, quando o XML não está na pasta "
                                 "(sem nota, a do PRINCIPAL; com mais de uma, a de quantidade = itensEmbalagem)")],
        "xml": [(X_ITEM, "cProd (do item na nota mais recente)")],
        "consinco": [(C_CODIGO + "?CodigoAcesso={codigo}&TipoCodigo=F", "idProduto, cgcFornecedor (confere antes)"),
                     *_c("codigoAcesso", "tipoCodigo = F", "indUtilVenda = N", "qtdPorEmbalagem (= embalagem de compra)",
                         "cgcFornecedor (8 primeiros dígitos do CNPJ do principal)",
                         "idProduto, idFamilia (os do produto gravado)", rota=E_CODIGO)],
        "obs": "Só com fornecedor com CNPJ; vazio não vai. Na família existente, só se o fornecedor é da família no Consinco, na embalagem de compra dela "
               "(familiaFornecedor, familiaDivisao[].padraoEmbCompra, lidos ao aprovar). O Consinco usa para achar o "
               "produto na nota desse fornecedor. Não vai no POST do SMProdutos: ele grava a raiz do CNPJ com o zero da frente e "
               "a tela do Consinco não acha o fornecedor. Vai logo depois do produto, pelo CadastrosEstruturais; se "
               "falhar, o botão Completar o cadastro tenta de novo.",
    },
    "familia_existente": {
        "vf": [],
        "consinco": [(C_PRODUTO, "seqFamilia")],
        "obs": "Com família existente, dadosFamilia não é enviado. A família do VF não é usada.",
    },
    "seq_familia": {"vf": [], "consinco": _c("seqFamilia")},
    "busca_familia": {
        "vf": [],
        "consinco": [(C_FAMILIA_LISTA, "idFamilia, nomeFamilia")],
        "obs": "Lê todas as famílias do Consinco, página por página, e mostra as que têm todas as palavras digitadas no "
               "nome (sem diferença de maiúscula ou acento). Usar preenche o número da família. Só leitura.",
    },
    "familia_nova": {
        "vf": [],
        "consinco": [(C_PRODUTO, "dadosFamilia"), (C_DIVISAO, "codOrigemTrib"), (C_FAMILIA, "atualizNcmIpi"),
                     (C_LISTA, "idLista, status")],
        "obs": "SMProdutos: depois do POST, “Completar o cadastro” grava origem, IPI conforme NCM e lista de venda. "
               "CadastrosEstruturais: tudo vai já nos POSTs de cada parte.",
    },
    "familia_nome": {
        "vf": [(VF_PRODUTO, "descricao")],
        "consinco": _c("dadosFamilia.familia"),
        "obs": "A descrição do produto no VF, cortada em 35 caracteres. Com o complemento, vira a descrição completa "
               "do produto no Consinco. A família do VF não é usada.",
    },
    "preco_vf": {"vf": [(VF_PRECO, "precoVenda1 (loja = precos_loja_vf)")], "consinco": []},
    # Dados do fornecedor, do XML da nota mais recente de cada fornecedor (só para conferência; nada vai para o Consinco).
    "nfe:pasta": {"vf": [], "consinco": [], "xml": [(X_NOTA, "Id (chave)"), (X_EMITENTE, "CNPJ ou CPF, xNome"),
                                                    (X_ITEM, "cProd, xProd, cEAN, cEANTrib, NCM, CEST")],
                  "obs": "Lê os .xml da pasta NFE_XML_DIR (também as subpastas) e guarda no C5Facil só esses campos, "
                         "para achar o item de cada proposta. Os arquivos não são alterados."},
    "nfe:nota": {"vf": [(VF_FORNECEDORES, "fornecedorId, referencia, nivel"), (VF_FORNECEDOR, "nome, numeroDoDocumento"),
                        (VF_NOTAS, "fornecedorId, chaveDaNfe, numeroNota, serie, dataEmissao, dataOperacao, "
                                   "itens[].sequencial")],
                 "consinco": [], "xml": [(X_NOTA, "Id (chave)"), (X_EMITENTE, "CNPJ ou CPF"),
                                         ("NF-e › infNFe › det", "nItem, prod › cProd, cEAN, cEANTrib")],
                 "obs": "Um bloco por fornecedor da lista do produto no VF e por outro que aparecer nas notas. De cada "
                        "um, a nota mais recente com o produto entre todos os XMLs da pasta, achado pela nota de "
                        "entrada do VF (item de mesmo número, nItem = sequencial, conferido pelo código de barras), "
                        "pelo cProd igual à referência do fornecedor no VF ou pelo código de barras do produto. Os "
                        "blocos vêm pela data de emissão, a nota mais recente primeiro (na mesma data, o fornecedor "
                        "principal antes)."},
    "nfe:descricao": {"vf": [], "consinco": [], "xml": [(X_ITEM, "xProd")]},
    "nfe:codigo": {"vf": [(VF_FORNECEDORES, "referencia")], "consinco": [], "xml": [(X_ITEM, "cProd")],
                   "obs": "Aviso quando for diferente da referência do fornecedor no VF."},
    "nfe:ean": {"vf": [], "consinco": [], "xml": [(X_ITEM, "cEAN, uCom, qCom")],
                "obs": "EAN da embalagem comercial (a de compra). Entre parênteses, quantas unidades tributáveis "
                       "vêm nela (qTrib ÷ qCom)."},
    "nfe:ean_tributado": {"vf": [], "consinco": [], "xml": [(X_ITEM, "cEANTrib, uTrib")],
                          "obs": "EAN da unidade tributável (a de venda)."},
    "nfe:ncm": {"vf": [], "consinco": [], "xml": [(X_ITEM, "NCM, CEST")],
                "obs": "Aviso quando for diferente do NCM ou do CEST do Varejo Fácil."},
    "preco": {
        "vf": [(VF_PRECO, "precoVenda1 (loja = precos_loja_vf)")],
        "consinco": _c("preco", "seqProduto", "qtdEmbalagem", "nroEmpresa", "nroSegmento", "motivoAltManual",
                       rota=C_PRECO),
        "obs": "Vai logo depois do produto, como preço base. Antes, o C5Facil confere o preço de venda e os envios "
               "recentes. Vira preço de venda no dia seguinte ou pela Geração e Validação de Preço no Consinco.",
    },
    "tributacao_categoria": {
        "vf": [],
        "consinco": _c(DIV + "numeroTributacao", DIV + "idCategoria", "dadosFamilia.IndicadorVasilhame",
                       "dadosFamilia.permiteMultiplicacao"),
        "obs": "Vêm das Configurações, não da tela.",
    },
    "id_consinco": {"vf": [], "consinco": [(C_PRODUTO, "resposta: seqProduto"), (C_CODIGO, "idProduto")]},
    "inconsistente": {
        "vf": [(VF_CODIGOS, "id (fator = 1)")],
        "consinco": [(C_CODIGO, "codigoAcesso (tipoCodigo = E), idProduto, idFamilia")],
        "obs": "O produto não está no Consinco pelo código de transição (tipo I), mas um EAN dele já é de outro produto "
               "de lá. O C5Facil não grava nem corrige: o operador resolve na tela do Consinco (inclui o I no produto, "
               "se for o mesmo, ou tira o EAN do produto errado). Conferido ao preparar, no Conferir no Consinco da "
               "lista, ao abrir a proposta e ao aprovar.",
    },
    "metodo_cadastro": {
        "vf": [],
        "consinco": [(C_PRODUTO, "(smprodutos: um POST)"), (E_FAMILIA, "(estruturais: um POST por parte)"),
                     (E_PRODUTO, "(estruturais)")],
        "obs": "Vem do parâmetro cadastro_produto_api. Um cadastro começado pelo CadastrosEstruturais termina por ele. "
               "Fica na coluna metodo_cadastro da auditoria.",
    },
    "pendentes_estruturais": {
        "vf": [],
        "consinco": [(E_FAMILIA_ERP, "idFamilia"),
                     ("GET CadastrosEstruturaisAPI/api/v1/Familia?IdFamilia={id}&Expand=familiaEmbalagem,familiaDivisao,"
                      "familiaCategoria,familiaFornecedor,listaVenda", "familiaEmbalagem[], familiaDivisao[], ..."),
                     (E_PRODUTO_ERP, "idProduto"), (C_CODIGO + "?CodigoAcesso={codigo}&TipoCodigo={tipo}", "idProduto")],
        "obs": "Antes de cada POST que falta, confere com estes GETs; só grava o que não está lá.",
    },
    "pendentes_familia": {
        "vf": [],
        "consinco": [("GET CadastrosEstruturaisAPI/api/v1/Familia?IdFamilia={id}&Expand=familiaDivisao,listaVenda",
                      "familiaDivisao[].codOrigemTrib, atualizNcmIpi, codNatRec, seqNatRec, listaVenda[]"),
                     (C_DIVISAO, "codOrigemTrib"), (C_FAMILIA, "atualizNcmIpi"), (C_FAMILIA, "codNatRec, seqNatRec"),
                     (C_LISTA, "idLista, status"),
                     (C_CODIGO + "?CodigoAcesso={codigo}&TipoCodigo=F", "idProduto, cgcFornecedor"),
                     (E_CODIGO, "código no fornecedor (F)")],
        "obs": "Confere com os GETs antes; só grava o que falta.",
    },
    # ---- Fornecedor ----
    "forn:situacao": {
        "vf": [(VF_FORNECEDORES, "fornecedorId"), (VF_FORNECEDOR, "numeroDoDocumento")],
        "consinco": [(C_FORN_BUSCA, "idFornecedor"), (C_PESSOA_BUSCA, "idPessoa, nomeRazaoSocial")],
    },
    "forn:documento": {
        "vf": [(VF_FORNECEDOR, "numeroDoDocumento"), (VF_FORNECEDOR, "tipoDePessoa")],
        "consinco": _c("pessoa.numeroCPFCNPJ (sem os 2 dígitos)", "pessoa.digitoCPFCNPJ", "pessoa.tipoPessoa",
                       rota=C_FORNECEDOR),
    },
    "forn:razao_social": {"vf": [(VF_FORNECEDOR, "nome")], "consinco": _c("pessoa.nomeRazaoSocial", rota=C_FORNECEDOR)},
    "forn:fantasia": {"vf": [(VF_FORNECEDOR, "fantasia")], "consinco": _c("pessoa.fantasia", rota=C_FORNECEDOR)},
    "forn:inscricao_estadual": {
        "vf": [(VF_FORNECEDOR, "numeroDeIdentificacao")],
        "consinco": _c("pessoa.inscricaoEstadualRG", rota=C_FORNECEDOR),
    },
    "forn:contribuinte_icms": {
        "vf": [(VF_FORNECEDOR, "tipoContribuinte = CONTRIBUINTE")],
        "consinco": _c("pessoa.contribuinteICMS", rota=C_FORNECEDOR),
    },
    "forn:produtor_rural": {
        "vf": [(VF_FORNECEDOR, "produtorRural")], "consinco": _c("pessoa.produtorRural", rota=C_FORNECEDOR),
    },
    "forn:tipo": {
        "vf": [(VF_FORNECEDOR, "tipoDeFornecedor")],
        "consinco": _c("tipo", rota=C_FORNECEDOR),
        "obs": "Passa pela equivalência “tipo_fornecedor”; sem ela, fornecedor_tipo_padrao.",
    },
    "forn:cep": {"vf": [(VF_FORNECEDOR, "endereco.cep")], "consinco": _c("pessoa.cep", rota=C_FORNECEDOR)},
    "forn:cidade": {"vf": [(VF_FORNECEDOR, "endereco.municipio")], "consinco": _c("pessoa.nomeCidade", rota=C_FORNECEDOR)},
    "forn:uf": {"vf": [(VF_FORNECEDOR, "endereco.uf")], "consinco": _c("pessoa.ufCidade", rota=C_FORNECEDOR)},
    "forn:bairro": {"vf": [(VF_FORNECEDOR, "endereco.bairro")], "consinco": _c("pessoa.nomeBairro", rota=C_FORNECEDOR)},
    "forn:tipo_logradouro": {
        "vf": [(VF_FORNECEDOR, "endereco.logradouro (primeira palavra)")],
        "consinco": _c("pessoa.tipoLogradouro", rota=C_FORNECEDOR),
        "obs": "Passa pela equivalência “tipo_logradouro”.",
    },
    "forn:logradouro": {
        "vf": [(VF_FORNECEDOR, "endereco.logradouro")],
        "consinco": _c("pessoa.nomeLogradouro", rota=C_FORNECEDOR),
        "obs": "Sem o tipo, quando a primeira palavra tem equivalência.",
    },
    "forn:numero": {"vf": [(VF_FORNECEDOR, "endereco.numero")], "consinco": _c("pessoa.numeroLogradouro", rota=C_FORNECEDOR)},
    "forn:complemento": {
        "vf": [(VF_FORNECEDOR, "endereco.complemento")], "consinco": _c("pessoa.complementoLogradouro", rota=C_FORNECEDOR),
    },
    "forn:email": {"vf": [(VF_FORNECEDOR, "email")], "consinco": _c("pessoa.email", rota=C_FORNECEDOR)},
    # ---- Preços ----
    "preco:codigos": {
        "vf": [(VF_EAN, "produtoId (quando o código não é o código de transição)")],
        "consinco": [(C_CODIGO + "?CodigoAcesso={código}&TipoCodigo=I", "idProduto"),
                     (C_CODIGO + "?CodigoAcesso={código}&TipoCodigo=E", "idProduto (produto sem código de transição)")],
        "obs": "Um código por linha: o código do produto no VF (código de transição no Consinco) ou um código "
               "auxiliar (EAN, LITERAL), como na importação.",
    },
    "preco:todos": {
        "vf": [(VF_PRECO, "precoVenda1 (um produto por vez, loja do parâmetro precos_loja_vf)")],
        "consinco": [(C_CODIGO, "idProduto, codigoAcesso (todas as páginas; só tipoCodigo = I)"),
                     (C_PRECO_LER, "PrecoVenda (um produto por vez)")],
        "obs": "Lê no Consinco, na hora, os produtos com código de transição (não usa a cópia da Listagem) e compara "
               "cada um como na Sincronização manual. Produto sem código de transição fica de fora.",
    },
    "preco:produto": {
        "vf": [],
        "consinco": [(C_PRECO_LER, "DescCompleta")],
    },
    "preco:id_produto": {
        "vf": [],
        "consinco": [(C_CODIGO + "?TipoCodigo=I", "idProduto (pelo código de transição, ou pelo código de barras)")],
    },
    "preco:id_familia": {
        "vf": [],
        "consinco": [(C_CODIGO + "?TipoCodigo=I", "idFamilia (pelo código de transição, ou pelo código de barras)")],
        "obs": "Nas comparações feitas antes de 18/12/2026, vem da cópia da Listagem (última sincronização). Só "
               "para conferência: a gravação do preço não usa a família.",
    },
    "preco:codigo_vf": {
        "vf": [(VF_PRECO, "produtoId"), (VF_EAN, "produtoId (quando digitado um código auxiliar)")],
        "consinco": [(C_CODIGO + "?TipoCodigo=I", "codigoAcesso")],
    },
    "preco:consinco": {
        "vf": [],
        "consinco": [(C_PRECO_LER, "PrecoVenda (linha com Embalagem = precos_embalagem_consinco)")],
        "obs": "É o preço praticado (o de venda). Zerado ou diferente do enviado: o preço base ainda não foi gerado e "
               "validado no Consinco.",
    },
    "preco:vf": {"vf": [(VF_PRECO, "precoVenda1")], "consinco": [], "obs": "precoOferta1 (oferta) não entra."},
    "preco:gravar": {
        "vf": [(VF_PRECO, "precoVenda1")],
        "consinco": _c("preco", "seqProduto", "qtdEmbalagem", "nroEmpresa", "nroSegmento", "motivoAltManual",
                       rota=C_PRECO),
        "obs": "Grava o preço base. Ele vira preço de venda no dia seguinte, pela rotina diária do Consinco, ou na "
               "hora, pela tela: Preço › Atacado/Varejo › Geração de Preço e depois Validação de Preço.",
    },
    # ---- Configurações: parâmetros ----
    "param:tributacao_padrao": {"vf": [], "consinco": _c(DIV + "numeroTributacao")},
    "param:origem_padrao": {"vf": [], "consinco": [(C_DIVISAO, "codOrigemTrib")]},
    "param:divisao_padrao": {"vf": [], "consinco": _c(DIV + "numeroDivisao")},
    "param:comprador_padrao": {"vf": [], "consinco": _c(DIV + "idComprador")},
    "param:finalidade_familia": {"vf": [], "consinco": _c(DIV + "finalidadeFamilia")},
    "param:forma_abastecimento": {"vf": [], "consinco": _c(DIV + "formaAbastecimento")},
    "param:marca_padrao": {"vf": [], "consinco": _c("dadosFamilia.idMarca")},
    "param:categoria_padrao": {"vf": [], "consinco": _c(DIV + "idCategoria")},
    "param:permite_multiplicacao": {"vf": [], "consinco": _c("dadosFamilia.permiteMultiplicacao")},
    "param:familia_ipi_conforme_ncm": {"vf": [], "consinco": [(C_FAMILIA, "atualizNcmIpi")]},
    "param:familia_lista_venda": {"vf": [], "consinco": [(C_LISTA, "idLista")]},
    "param:familia_lista_venda_status": {"vf": [], "consinco": [(C_LISTA, "status")]},
    "param:familia_vasilhame": {"vf": [], "consinco": _c("dadosFamilia.IndicadorVasilhame")},
    "param:pis_cofins_tabela_vf": {"vf": [(VF_IMPOSTO, "impostoFederal<tabela>")], "consinco": []},
    "param:pis_cofins_regime_vf": {"vf": [(VF_IMPOSTO, "cstEntrada<regime>, cstSaida<regime>")], "consinco": []},
    "param:embalagem_sigla_padrao": {"vf": [], "consinco": _c("dadosFamilia.embalagem[0].SiglaEmbalagem")},
    "param:fornecedor_cnpj_padrao": {"vf": [], "consinco": _c("dadosFamilia.fornecedores[0].cnpj")},
    "param:fornecedor_tipo_padrao": {"vf": [], "consinco": _c("tipo", rota=C_FORNECEDOR)},
    "param:fornecedor_condicao_frete": {"vf": [], "consinco": _c("condicaoFrete", rota=C_FORNECEDOR)},
    "param:fornecedor_micro_empresa": {
        "vf": [], "consinco": _c("microEmpresa", "pessoa.microEmpresa", rota=C_FORNECEDOR),
    },
    "param:fornecedor_pais": {"vf": [], "consinco": _c("pessoa.paisCidade", rota=C_FORNECEDOR)},
    "param:codigo_interno_tipo": {"vf": [(VF_PRODUTO, "id")], "consinco": _c("codigos[].TipoCodigo")},
    "param:precos_loja_vf": {"vf": [(VF_PRECO, "lojaId")], "consinco": []},
    "param:precos_empresa_consinco": {
        "vf": [], "consinco": [(C_PRECO_LER, "modelo.nroEmpresa"), (C_PRECO, "nroEmpresa")],
    },
    "param:precos_segmento_consinco": {
        "vf": [], "consinco": [(C_PRECO_LER, "modelo.numeroSegmento"), (C_PRECO, "nroSegmento")],
    },
    "param:precos_embalagem_consinco": {"vf": [], "consinco": [(C_PRECO_LER, "Embalagem"), (C_PRECO, "qtdEmbalagem")]},
    "param:precos_tolerancia": {"vf": [(VF_PRECO, "precoVenda1")], "consinco": [(C_PRECO_LER, "PrecoVenda")],
                                "obs": "Só compara; não é enviado."},
    "param:precos_gravacao": {"vf": [], "consinco": [(C_PRECO, "(rota usada)")]},
    "param:precos_aguardar_horas": {"vf": [], "consinco": [(C_PRECO, "(envios anteriores, pela auditoria)")]},
    "param:precos_motivo": {"vf": [], "consinco": _c("motivoAltManual", rota=C_PRECO)},
    # ---- Configurações: equivalências ----
    "equiv:unidade": {
        "vf": [(VF_PRODUTO, "unidadeDeVenda"), (VF_PRODUTO, "unidadeDeCompra")],
        "consinco": _c("dadosFamilia.embalagem[].SiglaEmbalagem"),
    },
    "equiv:tipo_fornecedor": {"vf": [(VF_FORNECEDOR, "tipoDeFornecedor")], "consinco": _c("tipo", rota=C_FORNECEDOR)},
    "equiv:tipo_logradouro": {
        "vf": [(VF_FORNECEDOR, "endereco.logradouro (primeira palavra)")],
        "consinco": _c("pessoa.tipoLogradouro", rota=C_FORNECEDOR),
    },
}

# Para onde vai cada campo no cadastro pelo CadastrosEstruturaisAPI (aparece junto com o SMProdutos).
_ESTRUTURAIS = {
    "codigos_vf": [(E_PRODUTO_ERP, "idProdutoImportacaoERP")],
    "descricao_completa": [(E_FAMILIA, "nomeFamilia (até 35)")],
    "descricao_consinco": [(E_PRODUTO, "descricaoCompleta"), (E_PRODUTO, "descricaoGenerica (a mesma, até 120)")],
    "descricao_reduzida": [(E_PRODUTO, "descricaoReduzida")],
    "complemento": [(E_PRODUTO, "complemento")],
    "eans": [(E_CODIGO, "codigoAcesso"), (E_CODIGO, "tipoCodigo = E"), (E_CODIGO, "indUtilVenda = S")],
    "codigo_transicao": [(E_CODIGO, "codigoAcesso"), (E_CODIGO, "tipoCodigo = I"), (E_CODIGO, "indUtilVenda = N"),
                         (E_PRODUTO, "idProdutoImportacaoERP"), (E_FAMILIA, "idFamiliaImportacaoERP")],
    "unidade": [(E_EMBALAGEM, "embalagem")],
    "embalagem_sigla": [(E_EMBALAGEM, "embalagem"), (E_EMBALAGEM, "qtdPorEmbalagem = 1")],
    "embalagem_compra_sigla": [(E_EMBALAGEM, "embalagem (2º POST)")],
    "embalagem_compra_qtd": [(E_EMBALAGEM, "qtdPorEmbalagem, qtdUnidEmbalagem (2º POST)"), (E_DIVISAO, "padraoEmbCompra")],
    "pesavel": [(E_FAMILIA, "pesavel")],
    "permite_decimal": [(E_FAMILIA, "pmtDecimal")],
    "ncm": [(E_FAMILIA, "codNbmsh")],
    "cest": [(E_FAMILIA, "codCest")],
    "cst_pis_entrada": [(E_FAMILIA, "situacaoNfPis")],
    "cst_pis_saida": [(E_FAMILIA, "situacaoNfPisSai")],
    "cst_cofins_entrada": [(E_FAMILIA, "situacaoNfCofins")],
    "cst_cofins_saida": [(E_FAMILIA, "situacaoNfCofinsSai")],
    "natureza_receita": [(E_FAMILIA, "codNatRec, seqNatRec")],
    "vf:PIS": [(E_FAMILIA, "situacaoNfPis, situacaoNfPisSai")],
    "vf:COFINS": [(E_FAMILIA, "situacaoNfCofins, situacaoNfCofinsSai")],
    "origem": [(E_DIVISAO, "codOrigemTrib")],
    "id_marca": [(E_FAMILIA, "idMarca")],
    "fornecedor_cnpj": [(C_FORN_BUSCA, "idFornecedor"), (E_FORNECEDOR, "idFornecedor"), (E_FORNECEDOR, "principal = S")],
    "familia_existente": [(E_PRODUTO, "idFamilia")],
    "seq_familia": [(E_PRODUTO, "idFamilia")],
    "familia_nova": [(E_FAMILIA, "(sem idFamilia: o Consinco tira da sequência)"), (E_EMBALAGEM, "..."),
                     (E_DIVISAO, "..."), (E_FORNECEDOR, "..."), (C_LISTA, "...")],
    "familia_nome": [(E_FAMILIA, "nomeFamilia (até 35)")],
    "preco": [(C_PRECO, "(o mesmo POST, depois dos códigos)")],
    "tributacao_categoria": [(E_DIVISAO, "idTributacao"), (E_CATEGORIA, "idCategoria"), (E_FAMILIA, "indVasilhame"),
                             (E_FAMILIA, "pmtMultiplicacao")],
    "id_consinco": [(E_PRODUTO, "resposta: idProduto")],
    "param:tributacao_padrao": [(E_DIVISAO, "idTributacao")],
    "param:origem_padrao": [(E_DIVISAO, "codOrigemTrib")],
    "param:divisao_padrao": [(E_DIVISAO, "idDivisao")],
    "param:comprador_padrao": [(E_DIVISAO, "idComprador")],
    "param:finalidade_familia": [(E_DIVISAO, "finalidadeFamilia")],
    "param:forma_abastecimento": [(E_DIVISAO, "formaAbastecimento")],
    "param:marca_padrao": [(E_FAMILIA, "idMarca")],
    "param:categoria_padrao": [(E_CATEGORIA, "idCategoria")],
    "param:permite_multiplicacao": [(E_FAMILIA, "pmtMultiplicacao")],
    "param:familia_ipi_conforme_ncm": [(E_FAMILIA, "atualizNcmIpi")],
    "param:familia_vasilhame": [(E_FAMILIA, "indVasilhame")],
    "param:embalagem_sigla_padrao": [(E_EMBALAGEM, "embalagem")],
    "param:fornecedor_cnpj_padrao": [(E_FORNECEDOR, "idFornecedor (do CNPJ)")],
    "param:codigo_interno_tipo": [(E_CODIGO, "tipoCodigo")],
    "equiv:unidade": [(E_EMBALAGEM, "embalagem")],
}
CAMPOS.update({
    "param:cadastro_produto_api": {"vf": [], "consinco": [(C_PRODUTO, "smprodutos"), (E_FAMILIA, "estruturais"),
                                                          (E_PRODUTO, "estruturais")]},
    "param:familia_checa_peso": {"vf": [], "consinco": [(E_FAMILIA, "checaPeso")]},
    "param:familia_fator_atendimento": {"vf": [], "consinco": [(E_DIVISAO, "fatorAtendimento")]},
    "param:familia_margem_lucro": {"vf": [], "consinco": [(E_DIVISAO, "margemLucroDivisao")]},
    "param:produto_processo_fabricacao": {"vf": [], "consinco": [(E_PRODUTO, "processoFabricacao")]},
    "param:ncm_inexistente": {"vf": [], "consinco": [(C_NCM_BUSCA, "codNcm, status")]},
})
for _chave, _pares in _ESTRUTURAIS.items():
    CAMPOS[_chave]["consinco"] = CAMPOS[_chave]["consinco"] + _pares

# Detalhes do produto no VF que aparecem como estão no JSON (ItemFonte.detalhes).
for _k in DETALHES:
    CAMPOS[f"vf:{_k}"] = {"vf": [(VF_PRODUTO, _k)], "consinco": [], "obs": "Só informação: não é enviado."}
CAMPOS["vf:referencia no fornecedor"] = {
    "vf": [(VF_FORNECEDORES, "referencia")], "consinco": [],
    "obs": "A do fornecedor principal. Vem no campo “Código no fornecedor”, que vai como TipoCodigo F.",
}

# Listagem de produtos e famílias (app/listagem/servico.py): só leitura do Consinco, página por página.
L_FAMILIA = "GET CadastrosEstruturaisAPI/api/v1/Familia?Expand=familiaEmbalagem,familiaFornecedor,familiaDivisao&Page={n}&PageSize=500"
L_PRODUTO = "GET CadastrosEstruturaisAPI/api/v1/Produto?Page={n}&PageSize=500"
L_CODIGO = "GET CadastrosEstruturaisAPI/api/v1/Produto/produto-codigo?Page={n}&PageSize=500"
L_MARCA = "GET CadastrosEstruturaisAPI/api/v1/Marca?Page={n}&PageSize=500"
L_TRIBUTACAO = "GET CadastrosEstruturaisAPI/api/v1/Tributacao?Page={n}&PageSize=500"
L_FORNECEDOR = "GET CadastrosEstruturaisAPI/api/v1/Fornecedor?Page={n}&PageSize=500"
L_PRECO = ("GET SMProdutosAPI/api/v4/produtos/precos-produtos?modelo.nroEmpresa={emp}&modelo.numeroSegmento={seg}"
           "&modelo._pageNo={n}&modelo._pageSize=500")
_LISTA = {
    "familia": ([(L_FAMILIA, "idFamilia"), (L_PRODUTO, "idFamilia")], ""),
    "familia_nome": ([(L_FAMILIA, "nomeFamilia")], ""),
    "produto": ([(L_PRODUTO, "idProduto")], "Família sem produto aparece numa linha com o produto vazio."),
    "descricao_completa": ([(L_PRODUTO, "descricaoCompleta")], ""),
    "descricao_reduzida": ([(L_PRODUTO, "descricaoReduzida")], ""),
    "preco": ([(L_PRECO, "PrecoVenda (IdProduto, Embalagem)")],
              "Preço de venda na empresa, segmento e embalagem dos parâmetros precos_empresa_consinco, "
              "precos_segmento_consinco e precos_embalagem_consinco."),
    "codigos": ([(L_CODIGO, "codigoAcesso, tipoCodigo, qtdPorEmbalagem, cgcFornecedor (idProduto)")],
                "Entre parênteses, o tipo do código (E = EAN, I = transição, B = interno, F = fornecedor), a "
                "embalagem quando não é 1 e, no código F, a raiz do CNPJ do fornecedor (forn.)."),
    "embalagens": ([(L_FAMILIA, "familiaEmbalagem[].embalagem, qtdPorEmbalagem, status")], ""),
    "fornecedores": ([(L_FAMILIA, "familiaFornecedor[].idFornecedor, principal"),
                      (L_FORNECEDOR, "fornecedor, pessoa.nomeRazaoSocial")], ""),
    "marca": ([(L_FAMILIA, "idMarca"), (L_MARCA, "nomeMarca")], "Número e nome da marca da família."),
    "ncm": ([(L_FAMILIA, "codNbmsh")], ""),
    "cest": ([(L_FAMILIA, "codCest")], ""),
    "tributacao": ([(L_FAMILIA, "familiaDivisao[].idTributacao, idDivisao"), (L_TRIBUTACAO, "descricao")],
                   "Número e nome da tributação. Família em mais de uma divisão mostra uma por divisão (div. N)."),
    "cst_pis_entrada": ([(L_FAMILIA, "situacaoNfPis")], ""),
    "cst_cofins_entrada": ([(L_FAMILIA, "situacaoNfCofins")], ""),
    "cst_pis_saida": ([(L_FAMILIA, "situacaoNfPisSai")], ""),
    "cst_cofins_saida": ([(L_FAMILIA, "situacaoNfCofinsSai")], ""),
    "natureza_receita": ([(L_FAMILIA, "codNatRec")], ""),
}
for _k, (_pares, _obs) in _LISTA.items():
    CAMPOS[f"lista:{_k}"] = {"vf": [], "consinco": _pares,
                             "obs": ("Lido do Consinco na sincronização. " + _obs).strip()}
CAMPOS["lista:criticas"] = {"vf": [], "consinco": [],
                            "obs": "Críticas abertas da Análise cadastral para a família e o produto da linha. A análise "
                                   "roda depois de cada sincronização; veja e decida em Análise cadastral."}

# Análise cadastral (app/analise/, docs/analise-cadastral.md)
CAMPOS["analise:inicio"] = {
    "vf": [], "consinco": [(L_FAMILIA, "nomeFamilia, idMarca, NCM, CEST, CSTs"),
                           (L_PRODUTO, "descricaoCompleta, descricaoReduzida"), (L_MARCA, "nomeMarca")],
    "obs": "Lê a cópia do Consinco da Listagem (última sincronização) e as notas de entrada (pasta de XMLs). Não "
           "grava nada no Consinco. As regras da casa (o tipo escrito como a maioria, os tipos que têm gramatura) "
           "são aprendidas do próprio catálogo."}


# Lista de importação (app/lista/servico.py, docs/lista-importacao.md). As colunas do Varejo Fácil usam as chaves da
# proposta (quadro "Como está no Varejo Fácil"); estas são as do C5Facil.
_LISTA_IMP = {
    "lista": ([], [], "Lote permanente do C5Facil: cada produto entra uma vez só. Migrado = achado no Consinco pelo "
                      "código de transição (tipo I)."),
    "situacao": ([], [(C_CODIGO, "codigoAcesso (tipoCodigo = I)"), (C_CODIGO, "idProduto (tipoCodigo = E)")],
                 "Situação no C5Facil. Migrado vem do Consinco, pelo código de transição; falta completar = algum "
                 "ajuste depois do produto não gravou; Inconsistente = um EAN dele já é de outro produto no "
                 "Consinco, sem o código de transição."),
    "produto_consinco": ([], [(C_CODIGO, "idProduto (tipoCodigo = I)")], ""),
    "familia_consinco": ([], [(C_CODIGO, "idFamilia (tipoCodigo = I)"), (L_FAMILIA, "nomeFamilia")],
                         "Embaixo, o nome da família: da cópia do Consinco da Listagem (última sincronização); a "
                         "família criada depois dela, pelo nome que o C5Facil mandou ao criá-la."),
    "lido_em": ([(VF_PRODUTO, "(data da leitura)")], [], "Última leitura do produto no Varejo Fácil."),
    "adicionado": ([], [], "Quando e por quem o código foi colado na lista."),
    "mensagem": ([], [], "O que aconteceu na última conferência ou gravação."),
}
for _k, (_vf, _consinco, _obs) in _LISTA_IMP.items():
    CAMPOS[f"lista_imp:{_k}"] = {"vf": _vf, "consinco": _consinco, "obs": _obs}


def _agrupar(pares: list[tuple[str, str]]) -> list[tuple[str, list[str]]]:
    """Junta os campos da mesma rota, na ordem em que aparecem."""
    grupos: dict[str, list[str]] = {}
    for rota, campo in pares:
        grupos.setdefault(rota, []).append(campo)
    return list(grupos.items())


# Forma usada pelas telas (macro info em templates/_info.html).
CAMPOS_TELA = {chave: {"vf": _agrupar(c["vf"]), "consinco": _agrupar(c["consinco"]),
                        "xml": _agrupar(c.get("xml", [])), "obs": c.get("obs", "")}
               for chave, c in CAMPOS.items()}
