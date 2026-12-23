# C5Facil

Ferramenta web que simplifica o trabalho de cadastro no Consinco durante a migração do Varejo Fácil (VF).
Lê de fontes externas (hoje só o VF) e grava no Consinco pelas APIs, sempre com aprovação do operador.

## Regras invioláveis

- **Nada é gravado no Consinco sem aprovação do operador.** Todo item aparece numa tela com a proposta em
  campos editáveis; o operador ajusta, aprova ou rejeita. Grava-se exatamente a versão aprovada.
  Não existe gravação em lote sem aprovação item a item.
- **O Consinco é a verdade.** Consulte o Consinco antes de decidir. O banco local guarda só fluxo de trabalho
  (lotes, propostas, auditoria, configuração) e nunca é fonte de cadastro. As exceções são as tabelas `catalogo_*`,
  cópia do Consinco só para a tela de listagem (e para o nome da família na Lista de importação e a Análise
  cadastral, e a família nas comparações de preço feitas antes de 18/12/2026), e `nfe_*`, índice dos XMLs das notas de entrada só para a proposta
  mostrar os dados do fornecedor e sugerir o CNPJ e o código no fornecedor (o operador confere na tela): nenhuma
  decisão de gravação lê delas.
- **Fontes externas são somente leitura.** O conector do VF bloqueia tudo que não for GET (exceto o login).
  Nunca adicione rota de escrita no VF. A pasta de XMLs das NF-e é montada só para leitura: nunca altere, mova ou
  apague um XML.
- **Nada é apagado automaticamente**, nem no Consinco nem no VF. Não use rotas DELETE.
- **Escrita nunca é repetida às cegas.** Depois de qualquer falha, consulte o Consinco pelo código tipo `I`
  antes de tentar de novo. O conector repete só leituras, nunca escritas.
- **Toda escrita é auditada** na tabela `auditoria`, com usuário, payload e resposta.
- **Decisão de negócio fica em configuração** (tabelas `parametro` e `equivalencia`), não no código.

## Convenções

- Código, telas e mensagens em português. Telas sem jargão de sistema; mensagens de erro dizem o que
  aconteceu e o que fazer.
- Arquivos abertos no terminal por SSH (`.env`, `.env.example`, `docker-compose.yml`, `Dockerfile`, scripts)
  ficam só em ASCII: sem acentos nem cedilha, nem nos comentários (ex.: "nao", "sessao", "Varejo Facil").
- Código de transição (`TipoCodigo="I"`) do produto no Consinco = id do produto no VF. É a chave entre os sistemas.
  Na importação, o operador pode digitar o id ou um código auxiliar do VF (EAN, LITERAL). Se o código não é um id,
  o C5Facil procura em `GET /v1/produto/codigos-auxiliares?q=id==...` (o EAN-13 também com o zero na frente, como o
  VF guarda) e a proposta passa a usar o id achado. Código de mais de um produto não é escolhido sozinho. Código de um
  produto que já está na lista é ignorado: sai dela na preparação e o resto segue (desde 10/12/2026; antes ficava
  "Repetido na lista"). Vale também para a sincronização de preços. O id com zeros na frente, como sai no relatório do VF
  ("00000000029554"), também vira o id que o VF devolve ("29554"), na importação e na sincronização de preços. O código
  de transição é sempre o id sem zeros. A consulta pelo `I` também tenta o id com zeros até 14 dígitos, como proteção
  (o produto 23 foi gravado assim em 24/11/2026 e corrigido pela tela).
- Para vender no PDV o produto precisa de pelo menos um código com `IndUtilVenda="S"`. Todo código auxiliar do VF da
  unidade (fator 1, EAN ou LITERAL numérico) vai como `E` com `S`. Sem nenhum, o id do VF vai também como código
  interno com `S`, do tipo do parâmetro `codigo_interno_tipo` (B = Interno). O `I` vai sempre com `N`.
- EAN de outro produto (decisão de 10/12/2026): o produto que não está no Consinco pelo `I`, mas tem um EAN que já é de
  outro produto de lá (cadastrado na tela sem o `I`), fica "Inconsistente" (`m.INCONSISTENTE`), com a causa. O C5Facil
  não grava nem corrige nada: o operador resolve na tela do Consinco (inclui o `I` no produto, se for o mesmo; senão,
  tira o EAN do produto errado). A conferência (`ean_em_outro_produto` em `app/importacao/servico.py`, pelo
  `GET produto-codigo` com `TipoCodigo=E`, código exato) é feita ao preparar, no "Conferir no Consinco" da lista, ao abrir
  a proposta (o item volta a pendente, ou fica migrado, quando foi resolvido) e de novo ao aprovar, com os EANs da tela
  (a aprovação é recusada). Cadastro pelo `estruturais` já começado não passa por ela: cada código é conferido antes do
  POST dele. O Consinco também recusa código repetido (testado em 10/12/2026: 400 com `ORA-00001 ... MAP_PRODCODIGOPK`, e
  o POST do SMProdutos é desfeito inteiro). Se a recusa vier, o C5Facil procura qual é o código (`_codigo_repetido`):
  EAN vira Inconsistente; outro (ex.: o interno `B`) fica Recusado, com o código e o produto dono dele.
- Fornecedor e código no fornecedor (campos da proposta, desde 11/12/2026): os da nota de entrada mais recente do
  produto (`fornecedor_proposto` em `app/importacao/servico.py`; o primeiro bloco de "Dados do fornecedor", abaixo), na
  Lista de importação e na Importação manual. Com o XML na pasta, o código é o `cProd` do item na nota; sem ele (nota só
  no VF), a `referencia` desse fornecedor no VF (com mais de uma, a de quantidade igual à embalagem de compra). Sem nota
  nenhuma, o fornecedor principal do VF e a `referencia` dele, como antes. Fornecedor com CPF vai sem código. É só
  sugestão: a aprovação grava o que está na tela. O código vai como `F` com `N`, na embalagem de compra (1 sem ela), do
  CNPJ do campo, sempre pelo `POST /api/v1/Produto/produto-codigo` do CadastrosEstruturais, com `cgcFornecedor`
  = 8 primeiros dígitos. No método `smprodutos`, vai logo depois do produto (`AJUSTES_DO_PRODUTO` em
  `app/importacao/servico.py`); se falhar, o botão "Completar o cadastro" confere e tenta de novo. Não vai pelo
  SMProdutos: o POST do produto e o `codigo-acesso` gravam a raiz com o zero da frente, e a tela do Consinco não acha o
  fornecedor (testado em 01/12/2026). Fornecedor com CPF não leva código F. O Consinco usa esse código para achar o
  produto na nota do fornecedor. Na família existente (desde 10/12/2026), o F
  só vai se o fornecedor é da família no Consinco (`familiaFornecedor`, lido ao aprovar), na embalagem de compra dela
  (`familiaDivisao[].padraoEmbCompra`); se não for, a aprovação é recusada e o operador apaga o código.
- Tributação dos produtos novos vem do parâmetro `tributacao_padrao` (999, "A DEFINIR"); a Mix Fiscal classifica depois.
- Origem da mercadoria (Tabela A do CST) é sempre `origem_padrao` = 0 (a loja não trabalha com importados; o `tabelaA`
  do VF não é usado; o campo não aparece na tela). Vai num PATCH da divisão da família logo depois do POST do produto (o POST não aceita).
  Só para família nova.
- A família do VF é ignorada por completo (nem é lida): ela só agrupa produtos parecidos e não é a família do Consinco.
  Família nova = uma por produto, com o nome igual à descrição do produto no VF, cortada em 35 caracteres (limite do
  Consinco, conferido nos dois métodos). Para vários produtos na mesma família, o operador aprova o primeiro com família
  nova e, nos outros, escolhe "Família existente".
- Complemento do produto (`complemento` no POST do SMProdutos e do CadastrosEstruturais): até 15 caracteres, em
  maiúsculas. O VF não tem esse campo, então a proposta vem vazia e o operador preenche se quiser; vazio não vai.
- Descrição completa: o Consinco monta com nome da família + complemento e ignora a do POST, por isso não há campo na
  tela. Vai `descricaoCompleta` montada igual (`descricao_completa` em `app/importacao/servico.py`; o
  CadastrosEstruturais exige, até 50); na família existente, o nome é lido no Consinco ao aprovar. A descrição
  genérica do produto fica igual à completa: o SMProdutos preenche sozinho (produto 11), e no `estruturais` vai
  `descricaoGenerica` no POST do produto (até 120, `DESCRICAO_GENERICA_MAX`; sem ela, fica vazia).
- Família nova vai com `IndicadorVasilhame = N` (parâmetro `familia_vasilhame`): sem o campo, a API grava `I`.
  O IPI conforme NCM (`atualizNcmIpi`) não cabe no POST: vai `N` (parâmetro `familia_ipi_conforme_ncm`) num
  `PATCH /api/v1/Familia` logo depois, junto com a origem (`AJUSTES_FAMILIA` em `app/importacao/servico.py`).
  O PATCH do `atualizNcmIpi` dá sempre 400: na 26.01.37 com erro genérico, e na 26.07.020 (09/12/2026) com "O(s)
  campo(s) (/atualizNcmIpi) não pode(m) ser atualizado(s)". A API não deixa mudar o campo depois do POST. Decisão da
  equipe (09/12/2026): continua o `smprodutos`, e o IPI é corrigido na tela do Consinco; o "Completar o cadastro" confere
  e marca o passo como feito. A rota em si funciona com outros campos (`codNatRec` e `seqNatRec`, 200 em 02/12/2026). Com o parâmetro vazio, o passo
  não é feito. Pelo `POST /api/v1/Familia` do CadastrosEstruturais o campo vai direto.
  A lista de venda (obrigatória) vai no mesmo passo, por `POST /api/v1/Familia/lista-venda` (parâmetros
  `familia_lista_venda` = 1 e `familia_lista_venda_status` = A). Para ler a lista, use `Expand=listaVenda`.
  Um 2º POST da mesma lista é recusado (400) e a API não troca o status (PATCH dá 405/400): só pela tela.
- O produto novo é gravado por um de dois métodos, escolhido no parâmetro `cadastro_produto_api`. O método usado fica
  em `auditoria.metodo_cadastro` e em `proposta.aprovada["metodo"]`.
  - `smprodutos` (padrão): um `POST /api/v4/produtos/produto`. A família recebe ajustes depois, num passo à parte, e
    o código no fornecedor vai em seguida.
  - `estruturais`: um POST do CadastrosEstruturais por parte, em `app/importacao/estruturais.py`, nesta ordem:
    família, embalagens, divisão (com a origem), categoria, fornecedor, lista, produto e códigos (o `I` primeiro).
    Família e produto vão sem número; o Consinco tira da sequência. Os dois levam o id do VF em
    `idFamiliaImportacaoERP` e `idProdutoImportacaoERP`, para serem achados de novo. Antes de cada POST, o C5Facil
    confere o Consinco. Cada passo fica salvo, e uma nova tentativa continua de onde parou.
  - Um cadastro começado pelo `estruturais` termina por ele, mesmo que o parâmetro mude.
- CST de PIS e COFINS (entrada e saída) vão no `dadosFamilia` do POST (`cstPISEntrada`, `cstPISSaida`, `cstCOFINSEntrada`,
  `cstCOFINSSaida`). Vêm do VF: `itensImpostosFederais[].id` do produto → `GET /v1/fiscal/impostos-federais/{id}`, na
  tabela e no regime dos parâmetros `pis_cofins_tabela_vf` e `pis_cofins_regime_vf`. Vazio não vai.
- Natureza da receita (só família nova; tabelas 4.3.10 a 4.3.17 da EFD-Contribuições, em `app/importacao/natureza.py`):
  a tabela vem do CST de saída do PIS (sem ele, o da COFINS), pelo `CSTS_DA_TABELA` (layout do SPED, não decisão de
  negócio). O VF traz só o código (`naturezaDeImpostoFederalId`, apesar do nome). A proposta mostra os itens das tabelas
  do CST (`GET /api/v1/Tributacao/tabela-pis-cofins?Expand=tabelaAuxiliarPCItens`; a tela usa uma cópia de 30 minutos,
  a aprovação lê de novo) e vem com o item de mesmo código do VF, comparado como número (4 = "004"); com mais de um, o
  operador escolhe. CST que usa natureza não é aprovado sem ela. Na família vai `codNatRec` = código (número) e
  `seqNatRec` = `idItem`: no `smprodutos`, num `PATCH /api/v1/Familia` só dela, logo depois do produto
  (`AJUSTES_FAMILIA`; o SMProdutos não tem os campos); no `estruturais`, no POST da família.
- NCM: o C5Facil procura o NCM no `GET /api/v1/Ncm` do CadastrosEstruturais ao abrir a proposta (aviso ao lado do
  campo; se existir, não mostra nada) e de novo ao aprovar. O Consinco aceita família com NCM que não existe, mas isso
  atrapalha outras funções da tela dele. Por isso, com o parâmetro `ncm_inexistente` = impedir (padrão), família nova
  com NCM que não existe ou está inativo não é aprovada; com `avisar`, só avisa. Produto em família existente não é
  afetado, nem cadastro pelo CadastrosEstruturais já começado.
- Família existente: na proposta, o operador digita o número ou procura pelo nome. O `GET /api/v1/Familia` não tem
  filtro por nome testado, então a busca lê todas as páginas e filtra do lado do C5Facil (todas as palavras, sem
  diferença de maiúscula ou acento). Só leitura.
- Categoria (árvore mercadológica) não é importada: sem `categoria_padrao`, a família fica sem categoria nenhuma (nos
  dois métodos; não vai para A CLASSIFICAR) e a equipe classifica depois na tela do Consinco.
  Marca sempre vai (é obrigatória): `marca_padrao` = 1, SEM MARCA. Não aparece na tela; a marca do VF nem é lida.
  Origem e marca entram em `campos_fixos` (`app/importacao/servico.py`) ao aprovar.
- Fornecedor: o Consinco só cria pessoa + fornecedor juntos e recusa se a pessoa já existir. Nesse caso a tela
  avisa e o operador decide (tela do Consinco ou excluir a pessoa lá); o C5Facil nunca exclui.
- Preço: o `POST PrecificacaoAPI/api/v1/Preco/inclusao-preco-simples` grava o preço base, que só vira preço praticado
  (o de venda, lido em `GET SMProdutosAPI/api/v4/produtos/precos-produtos`) pela rotina diária do Consinco ou pela tela
  (Preço › Atacado/Varejo › Geração de Preço e depois Validação de Preço). Preço zerado ou diferente no GET logo depois
  do envio é preço base ainda não gerado e validado. Durante `precos_aguardar_horas` o mesmo preço não é reenviado.
  - Na importação, o preço de venda do VF vem num campo da proposta (obrigatório) e vai logo depois do produto
    (`completar_preco` em `app/importacao/servico.py`); se falhar, o botão "Completar o cadastro" tenta de novo.
    Com `precos_gravacao` = indisponivel, não vai.
  - Produto que não está ativo para venda na empresa/segmento do preço é recusado (400 "não tem vínculo com a
    empresa/segmento"). Desde 26/11/2026, quando a divisão passou a ter o segmento ECOMMERCE, isso acontece com o
    produto de família nova. A API não ativa o produto no segmento: a recusa vira `ForaDoSegmento`
    (`app/precos/servico.py`), com aviso para ativar na tela do Consinco e tentar de novo.
  - Menu Preços (desde 18/12/2026): "Sincronização de preços" (`/precos/sincronizacao`, `lote.tipo = "precos_todos"`)
    compara todos os produtos que já estão no Consinco com código `I`, lidos na hora pelo `todos_codigos` (não pela cópia
    da Listagem), um por um, pela mesma comparação da manual (`sincronizar_todos` em `app/precos/servico.py`). Produto
    sem `I` fica de fora, com a contagem na tela. Uma de cada vez. "Sincronização manual" (`/precos`, `lote.tipo =
    "precos"`) recebe uma lista de códigos (id do VF ou código auxiliar), como a importação. Nas duas, o operador marca
    cada preço a gravar, e cada um é conferido de novo no Consinco antes. A tela tem "marcar todos" (desde 18/12/2026,
    a pedido da equipe): marca os preços que podem ser gravados na situação filtrada, e o botão pede confirmação com a
    quantidade. A gravação dos marcados roda em segundo plano (`gravar_marcados`), um item por vez, com o andamento
    na tela; para na sessão expirada, e o que faltou continua marcável. O formulário aceita até 20 mil campos
    (`MAX_CAMPOS` em `app/web/precos.py`): o padrão do Starlette, mil, recusou 633 linhas em 18/12/2026. A auditoria de cada preço usa a referência
    `preco:{id do VF}` nos dois lugares.
- Limite de requisições do Consinco: por usuário e rota. A documentação fala em 2000 leituras e 500 escritas por
  minuto, mas em 18/12/2026 o PrecificacaoAPI recusou (429, "Você atingiu o limite de requisições") a partir da 101ª
  gravação, nas três vezes. Por isso o conector manda no máximo `ESCRITAS_POR_MINUTO` (90) escritas por minuto em
  cada rota, por usuário (`RitmoDeEscrita` em `app/conectores/http.py`), e o 429 de uma escrita vira
  `LimiteDeEscritas`: não foi processada, nada foi gravado, e a rota fica parada um minuto. A gravação dos marcados
  tenta o mesmo preço de novo depois da pausa, passando outra vez pela consulta ao Consinco (até `LIMITE_TENTATIVAS`
  vezes), e depois para. As leituras já esperavam e repetiam no 429.
- Listagem de produtos e famílias (`/listagem`): o botão "Sincronizar com o Consinco" lê tudo, página por página
  (`todas_familias`, `todos_produtos`, `todos_codigos`, `todos_fornecedores`, `todas_tributacoes`, `todas_marcas`, `todos_precos` em `consinco.py`), e troca
  a cópia local (`catalogo_familia`, `catalogo_produto`) numa transação só, quando a leitura inteira deu certo; se
  parar no meio, fica a cópia anterior. O Consinco não garante a ordem entre as páginas (as famílias 940 e 1140 não vieram
  em 23/12/2026): `_todas_paginas` relê com outros tamanhos de página quando vem item repetido, e a família de um produto
  que ainda faltar é lida pelo id. Uma linha por produto com os dados da família; família sem produto aparece
  sozinha. Os dados vão para a tela em JSON (`/listagem/dados`), e busca, filtros, ordenação e páginas são no
  navegador. O preço é o de venda na empresa, segmento e embalagem dos parâmetros `precos_*_consinco`. A tributação é a da divisão da
  família (`familiaDivisao[].idTributacao`, com o nome do `GET /api/v1/Tributacao`); com mais de uma divisão, uma por
  divisão. A marca é o `idMarca` da família, com o nome do `GET /api/v1/Marca`.
- Dados do fornecedor na proposta (`app/nfe/`): um bloco por fornecedor, com a nota mais recente dele em que o
  produto aparece, procurada em todos os XMLs da pasta `NFE_XML_DIR` do servidor (`/srv/nfe-xml`,
  montada em `/dados/nfe-xml:ro`). A fonte do VF guarda em `ItemFonte.entradas` a lista de fornecedores do produto
  (`GET /v1/produto/produtos/{id}/fornecedores`, com a referência = código do produto no fornecedor) e as 10 notas de
  entrada mais recentes de cada fornecedor com chave de NF-e (`GET /v1/compra/notas-fiscais?q=itens.produtoId=={id};
  tipoDeOperacao==ENTRADA`, ordenadas no C5Facil porque o `sort` do VF não foi testado). O produto é achado no XML pela
  chave da nota do VF (item de mesmo número, `nItem` = `sequencial`, conferido pelo código de barras), pelo `cProd`
  igual à referência do fornecedor (também sem os zeros da frente) ou pelo código de barras do produto (só códigos de
  8 dígitos ou mais). Os blocos vêm pela data de emissão da nota, a mais recente primeiro (na mesma data, o principal,
  depois os outros da lista e os de fora dela; sem nota, por último). O botão "Ler a pasta de XMLs" (e cada lista preparada, depois da preparação) lê só os arquivos novos ou
  alterados para `nfe_arquivo` e `nfe_item`, e tira do índice os que saíram da pasta. A proposta mostra `xProd`,
  `cProd`, `cEAN`, `cEANTrib`, `NCM` e `CEST`, com avisos de diferença para o VF (também referência ≠ `cProd`). Fora a
  sugestão do fornecedor e do código no fornecedor (acima), só para conferência: nada é gravado a partir deles.
- Lista de importação (`app/lista/`, `/importacao/varejo-facil/lista`; desenho em `docs/lista-importacao.md`): o que
  migrar do VF e o que já foi. É um lote permanente (`lote.tipo = "lista"`), um por fonte, e cada produto é uma proposta
  dele, uma vez só. Os códigos entram colados, como na Importação manual (`/importacao/varejo-facil/manual`, a tela de
  antes). "Migrado" vem sempre do Consinco (código `I`): na preparação, no botão "Conferir no Consinco" e quando a
  Importação manual grava o mesmo produto (`marcar_na_lista` em `app/importacao/servico.py`). O que já está no Consinco
  também é lido no VF, depois da preparação, para a proposta mostrar os dados (também na Importação manual; a
  proposta antiga, sem eles, lê ao abrir). Item migrado ou com escrita em andamento não sai da lista.
  A coluna "Família no Consinco" mostra embaixo o nome da família (`nomes_das_familias` em `app/lista/servico.py`): da
  cópia da Listagem; a família criada depois da última sincronização, pelo nome que o C5Facil mandou.
  O item migrado também é conferido de novo (desde 14/12/2026), no "Conferir no Consinco" e ao abrir a proposta (também
  na Importação manual; `aplicar_conferencia_migrado` em `app/importacao/servico.py`): se o `I` foi para outro produto,
  passa a apontar para ele; se saiu do Consinco (conserto na tela de lá), volta a pendente e os EANs são conferidos
  (o que ainda estiver noutro produto fica Inconsistente, para não criar o produto em dobro).
  - "Gerar lote de importação" (desde 15/12/2026) cria, com os marcados, um lote igual ao da Importação manual
    (`iniciar_lote` em `app/web/importacao.py`): relê no VF, confere no Consinco e cada produto vira uma proposta, aprovada
    na tela dela. Ficam de fora os migrados, os "Não migrar" e os com gravação em andamento, incerta ou começada pelo
    `estruturais` (`para_o_lote` em `app/lista/servico.py`). Até 1000 itens. O que o lote grava ou acha no Consinco fica
    Migrado na lista (`marcar_na_lista`).
  - A planilha de revisão e o grupo de família ("Mesma família") foram desativados em 15/12/2026, por decisão da equipe:
    não ficaram práticos. O código está no histórico do git. `proposta.rascunho` continua no banco, sem quem grave: fica
    para as sugestões da Análise cadastral.
- Análise cadastral (`/analise`, desde 14/12/2026; desenho em `docs/analise-cadastral.md`): críticas por regra sobre a
  cópia da Listagem e o índice das notas, sem IA e sem nenhuma rota de escrita no Consinco. Roda depois de cada
  sincronização e no botão "Analisar o catálogo". Cada crítica (`analise_achado`) tem uma chave com o alvo, a regra e o
  valor criticado: a que continua igual mantém a decisão (aceita = corrigir na tela do Consinco; rejeitada, com motivo,
  não volta); a que sumiu fica corrigida; se o dado mudar, é outra crítica. As regras da casa são aprendidas do
  catálogo (a maioria vira regra, a partir de 3 famílias; formas do tipo só se juntam no mesmo capítulo do NCM). O
  "Produto sem NCM" é criticado na família (o NCM é dela no Consinco), com os produtos e o NCM das notas. O código F
  é criticado se a raiz do CNPJ dele não é de um fornecedor da família ou a embalagem não é dela (a tela do Consinco
  mostra "fornecedor não encontrado"), e se falta o do fornecedor da nota mais recente; a família, se o principal não é
  a empresa da nota mais recente. A sincronização guarda a raiz do CNPJ de cada código F (`fornecedor`). A
  Listagem mostra quantas críticas abertas cada linha tem.
- Novas fontes (CSV, XLS, SysPDV, outro Consinco) implementam o protocolo em `app/fontes/base.py`
  e reaproveitam o mesmo pipeline de propostas.

## Mapa

- `app/conectores/` — clientes HTTP. `varejofacil.py` (só leitura), `consinco.py` (leitura + escrita auditada).
- `app/fontes/` — fontes de produtos normalizadas para o pipeline.
- `app/importacao/` — prepara propostas de cadastro e grava a versão aprovada (`fornecedor.py`: cadastro do fornecedor;
  `estruturais.py`: cadastro do produto pelo CadastrosEstruturais; `natureza.py`: natureza da receita).
- `app/lista/` — Lista de importação: adicionar, deletar, conferir e escolher os marcados que vão para um lote.
- `app/precos/` — compara preços Consinco × fonte (todos os produtos ou uma lista de códigos) e grava os aprovados.
- `app/listagem/` — sincroniza a cópia de famílias e produtos do Consinco e monta as linhas da listagem.
- `app/analise/` — Análise cadastral: `regras.py` (críticas por regra, puras, e o vocabulário aprendido do catálogo),
  `servico.py` (rodada, achados e decisões).
- `app/nfe/` — lê os XMLs das NF-e de entrada (`xml.py`), mantém o índice e cruza com a última entrada do VF
  (`repositorio.py`).
- `app/web/` + `app/templates/` — telas (FastAPI + Jinja2). `app/web/campos_api.py` diz de que campo JSON do VF vem e
  para que campo do Consinco vai cada campo da tela (ícone "i", macro `templates/_info.html`). Ao mudar um mapeamento,
  um parâmetro ou um campo de tela, atualize esse mapa (`tests/test_campos_api.py` cobra as chaves).
- `docs/apis/` — especificações das APIs (Consinco: autenticação, Cadastros Estruturais, SMProdutos, Precificação,
  Tributação; VF). A de Tributação ainda não é usada pelo C5Facil.
- `docs/pendencias.md` — dúvidas abertas que dependem de testes no Postman.
- `docs/analise-cadastral.md` — desenho do módulo de análise cadastral (críticas por regra e pelo Claude; as críticas
  por regra estão implementadas desde 14/12/2026, o Claude ainda não). Decisões combinadas com a equipe: parta delas e
  não reabra o que já foi decidido.
- `docs/lista-importacao.md` — desenho da Lista de importação (o que migrar e o que já foi; implementado em 10/12/2026;
  a planilha de revisão e o grupo de família saíram em 15/12/2026). Mesmas regras: parta das decisões e não
  reabra o que já foi decidido.
- `docs/testes-postman/` — requisições e respostas do Consinco e do VF; use como referência de formato. O repositório é
  público (desde 22/12/2026): antes de guardar uma resposta, troque por dados fictícios o endereço da instância
  (`SUA-INSTANCIA`, `SUA-LOJA`), usuários (`USUARIO1`), CNPJ, endereço, telefone, e-mail, chave de NF-e e custos.
- `skills/consinco/` e `skills/varejofacil/` — o conhecimento das APIs do Consinco e do VF em formato Agent Skill, uma
  por sistema, para outras IAs e outros projetos (sem host, credencial nem dado pessoal). Ao confirmar um
  comportamento novo de uma API, atualize também o arquivo do assunto em `references/`, com a marca de certeza e a data.

## Comandos

- Subir: `docker compose up -d --build` (app em http://localhost:8000).
- Testes: `docker compose run --rm app python -m pytest` (ou `python -m pytest` num ambiente com as dependências).
- Os testes nunca chamam o Consinco nem o VF de verdade: use `httpx.MockTransport`.
- Fuso horário: os containers usam o `/etc/localtime` do host (`docker-compose.yml`; no Postgres, `timezone=localtime`).
  O banco grava as datas em UTC e as telas mostram no fuso do host (filtro `data_hora`, `no_fuso_local` em
  `app/models.py`).

## Stack

Python 3.12, FastAPI, SQLAlchemy 2 (async), PostgreSQL, httpx (async), Jinja2, Docker Compose.
