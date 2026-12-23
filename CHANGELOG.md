# Changelog

Todas as mudanças importantes do C5Facil ficam neste arquivo.

O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/), e as versões seguem o
[Versionamento Semântico](https://semver.org/lang/pt-BR/).

## Não lançado

### Adicionado

- Pacotes de conhecimento das APIs do Consinco (`skills/consinco/`) e do Varejo Fácil (`skills/varejofacil/`), em
  formato Agent Skill, um por sistema, para usar em outras IAs e outros projetos: rotas, formatos, comportamentos
  confirmados, limites e armadilhas, com o grau de certeza de cada fato. Sem host, credencial nem dado pessoal.
- Análise cadastral (menu Análise cadastral), primeira entrega: críticas por regra ao cadastro de famílias e produtos,
  sobre a cópia da Listagem e as notas de entrada, sem IA. Aponta tamanho acima do limite, acento, espaço sobrando,
  família sem marca, marca fora do nome, tipo fora do jeito da casa (aprendido do catálogo: REFRIGERANTE em vez de
  REFRI), família sem gramatura, gramatura no complemento, descrição repetida, preço diferente na família, famílias
  candidatas a uma só e NCM diferente das notas. A equipe aceita (e corrige na tela do Consinco) ou rejeita, com o
  motivo; a rejeitada não volta enquanto o dado for o mesmo, e a corrigida fecha sozinha. Roda depois de cada
  sincronização da Listagem e no botão "Analisar o catálogo". Nada é gravado no Consinco.
- Análise cadastral: crítica "Produto sem NCM". Como no Consinco o NCM é da família, ela aparece na família, com os
  produtos que ficam sem NCM e, quando há, o NCM mais comum nas notas de entrada como sugestão.
- Análise cadastral: críticas de fornecedor. "Código do fornecedor inválido" (o código F é de um fornecedor que não é
  da família, ou de uma embalagem que ela não tem: a tela do Consinco mostra "fornecedor não encontrado"), "Código do
  fornecedor ausente" (falta o do fornecedor da nota de entrada mais recente, com o código da nota como sugestão) e
  "Fornecedor principal não é o das notas mais recentes". A sincronização da Listagem passa a guardar o CNPJ raiz de
  cada código F, e a coluna de códigos mostra o fornecedor.
- Listagem de produtos e famílias: coluna "Críticas abertas", com as da família e do produto de cada linha.
- Especificação da API de Tributação do Consinco, versão 26.07 (`docs/apis/`). O C5Facil ainda não usa essa API.
- Sincronização de preços (Importação › Preços): compara o preço de venda de todos os produtos que já estão no
  Consinco com código de transição com o do Varejo Fácil, lidos na hora, e lista os diferentes para você marcar quais
  gravar, como na sincronização por códigos. A tela de cada sincronização filtra pela situação (ex.: só os diferentes).
- Telas de preço: caixa "marcar todos" no cabeçalho, que marca os preços que podem ser gravados na situação escolhida.
  O botão "Gravar os marcados" mostra quantos estão marcados e pede confirmação.

### Corrigido

- Listagem: algumas famílias apareciam só com o número, sem nome nem dados fiscais (940 e 1140 em 23/12/2026). A leitura
  do Consinco por páginas pode repetir um item e pular outro. Agora o C5Facil percebe a repetição e lê de novo, e a
  família de um produto que mesmo assim faltar é lida pelo número. Vale também para as outras leituras completas
  (produtos, códigos, preços) e para a busca de família pelo nome.
- Telas de preço: gravar mais de 500 preços marcados de uma vez dava "Too many fields" e não gravava nada. A gravação
  passou a rodar em segundo plano, com o andamento na tela, porque centenas de preços levam minutos.
- Telas de preço: o Consinco recusa mais de 100 gravações por minuto ("Você atingiu o limite de requisições"), e o
  C5Facil marcava como falha todos os preços depois do 100º, com a mensagem "Corrija os campos indicados". Agora ele
  manda no máximo 90 por minuto (500 preços levam uns 6 minutos). Se a recusa vier mesmo assim, espera um minuto,
  confere o preço no Consinco de novo e continua. A mensagem diz que nada foi gravado e que é só esperar.
- Sincronização de preços: a coluna "Código VF" aparecia duas vezes. Agora aparece uma vez, e o produto e a família do
  Consinco ganharam colunas próprias ("Produto no Consinco" e "Família no Consinco"); a descrição fica sozinha na
  coluna "Descrição". Nas sincronizações feitas antes, a família vem da cópia da Listagem.

### Mudado

- Dados da instância e da empresa trocados por fictícios em todo o repositório, que agora é público: `.env.example`,
  testes das APIs, documentação e testes automáticos. A pasta padrão dos XMLs no `docker-compose.yml` passou a ser
  `/srv/nfe-xml`; quem usa outra define `NFE_XML_DIR` no `.env`.
- Importação manual: a proposta do produto que já está no Consinco mostra também como ele está no Varejo Fácil e
  as notas dos fornecedores, como a do produto que o C5Facil gravou. A preparação lê esses dados no VF depois de
  examinar a lista (como já fazia a Lista de importação), e a proposta antiga, sem eles, lê ao abrir.
- Lista de importação: o botão "Migrar marcados" virou "Gerar lote de importação". Os marcados (até 1000) viram um lote
  igual ao da Importação manual: o C5Facil lê de novo no Varejo Fácil, confere no Consinco e cada produto vira uma
  proposta, aprovada na tela dela. Migrados, "Não migrar" e itens com gravação em andamento ficam de fora, com aviso.
- O produto que um lote acha já cadastrado no Consinco passa a Migrado também na Lista de importação.
- As listas da Importação manual passam a se chamar lotes nas telas, para não confundir com a Lista de importação.
- A sincronização de preços por lista de códigos passa a se chamar Sincronização manual, no mesmo endereço (`/precos`).

### Removido

- Planilha de revisão e grupo de família ("Mesma família", "Separar", "Tornar líder") da Lista de importação, que não
  ficaram práticos. Para pôr vários produtos na mesma família, aprove o primeiro com família nova e, nos outros, escolha
  "Família existente". A coluna "Grupo de família" saiu da lista.

## 0.2.0 - 2026-12-14

A Lista de importação guarda no C5Facil o que migrar do Varejo Fácil e o que já foi, com a planilha de revisão para
vários itens e o grupo de família. Continua valendo: nada é gravado no Consinco sem a aprovação do operador, linha a
linha.

### Adicionado

- Lista de importação (Importação › Varejo Fácil › Listagem): guarda no C5Facil o que migrar do Varejo Fácil e o que já
  foi, cada produto uma vez só, com os dados do Varejo Fácil em colunas, busca, filtros e seleção de vários itens.
  "Migrado" vem do Consinco, pelo código de transição. Botões para conferir no Consinco, ler de novo no Varejo Fácil e
  deletar (só no C5Facil; item migrado não sai).
- Planilha de revisão: os itens marcados numa tabela editável, com o valor do Varejo Fácil ao lado. Cada linha grava
  sozinha, no botão Aprovar dela, e o que foi editado fica salvo como rascunho.
- Grupo de família: vários produtos na mesma família nova. O primeiro cria a família, e os outros entram nela depois,
  com o número lido no Consinco. A planilha sugere o nome da família e os complementos.
- Colunas da Lista de importação e da Listagem de produtos e famílias: o botão "Colunas…" escolhe quais aparecem e
  muda a ordem pelas setas, e também dá para arrastar a coluna pelo ⋮⋮ do título. A escolha fica no navegador de cada
  pessoa. Ao esconder uma coluna, o filtro dela é limpo; a busca rápida continua procurando nas colunas escondidas.
- Situação "Inconsistente": o produto não está no Consinco pelo código de transição, mas um EAN dele já é de outro
  produto de lá (cadastrado na tela sem o código de transição). A causa aparece no item, e o operador resolve na tela do
  Consinco. Conferido ao preparar, no "Conferir no Consinco", ao abrir a proposta e ao aprovar (a aprovação é recusada
  enquanto o conflito existir; no método `estruturais`, isso evita criar a família e o produto sem o EAN).
- Quando o Consinco recusa o produto por código repetido (`ORA-00001` em `MAP_PRODCODIGOPK`), a mensagem diz qual é o
  código e de que produto ele é, no lugar do erro do banco de dados. Se for um EAN, o item fica Inconsistente.
- Desenho do módulo de Análise cadastral (`docs/analise-cadastral.md`), com as decisões da equipe. Ainda não
  implementado.

### Mudado

- A tela de antes virou Importação › Varejo Fácil › Importação manual (`/importacao/varejo-facil/manual`); o endereço
  antigo leva para ela. O quadro das notas fiscais de entrada (XML) foi para a Lista de importação.
- Item migrado também é conferido de novo no Consinco, no "Conferir no Consinco" da lista e ao abrir a proposta.
  Se o código de transição saiu do produto na tela do Consinco, o item volta a pendente (ou fica Inconsistente, se um
  EAN dele ainda está noutro produto); se foi para outro produto, passa a apontar para ele.
- A proposta sugere o CNPJ e o código no fornecedor da nota de entrada mais recente do produto, e não mais do
  fornecedor principal do Varejo Fácil (Lista de importação e Importação manual). Com o XML na pasta, o código é o do
  produto na nota (`cProd`); sem ele, a referência desse fornecedor no Varejo Fácil. Sem nota nenhuma, continua o
  fornecedor principal.
- O código no fornecedor (tipo `F`) também vai com família existente, se o fornecedor é da família no Consinco.
- Código de um produto que já está na lista (ex.: o EAN de um produto colado também pelo id) é ignorado: sai da lista
  na preparação, e os outros itens seguem. Antes ficava como "Repetido na lista". Vale para a Lista de importação, a
  Importação manual e a sincronização de preços. Se isso só aparece ao abrir o item, a tela abre o item que já estava.
- Lista de importação: a coluna "Família" virou "Grupo de família" e fica vazia no item migrado; a coluna "Família no
  Consinco" mostra o nome da família embaixo do número, em letra pequena, e a busca rápida também acha por ele.
- As telas usam a largura toda (o `main` não tem mais `max-width`).
- Especificações das APIs do Consinco atualizadas para a versão 26.07 (`docs/apis/`).

### Corrigido

- A tela de espera do "Migrar marcados" (e da sincronização da Listagem e da leitura da pasta de XMLs) recarregava a
  página a cada 2 segundos depois de terminar, até esgotar as conexões do banco e travar o app. Agora recarrega uma
  vez só.
- No método `estruturais`, o produto ficava sem descrição genérica. Agora vai `descricaoGenerica` igual à
  descrição completa (até 120 caracteres), como o SMProdutos já preenche sozinho.

### Limitações conhecidas

- O PATCH do IPI conforme NCM (`atualizNcmIpi`) continua recusado no Consinco 26.07.020 ("não pode ser atualizado").
  Decisão da equipe: o IPI é corrigido na tela do Consinco, e o "Completar o cadastro" confere e marca o passo como
  feito.
- A conferência de descrição completa repetida no grupo de família usa o filtro `DescricaoCompleta` do
  `GET /api/v1/Produto`, ainda não testado no Postman (item 10 de `docs/pendencias.md`).
- O nome da família na Lista de importação vem da cópia da Listagem: família criada pela tela do Consinco depois da
  última sincronização aparece só com o número até a próxima.

## 0.1.0 - 2026-12-05

Primeira versão. O C5Facil lê os produtos do Varejo Fácil (somente leitura) e grava no Consinco pelas APIs, item a
item, só depois da aprovação do operador, com toda escrita auditada.

### Adicionado

#### Importação de produtos

- Lista de códigos do Varejo Fácil vira uma proposta por produto, em campos editáveis: o operador ajusta, aprova ou
  rejeita. Aceita o id do produto ou um código auxiliar (EAN, LITERAL), também com zeros na frente. Código de mais de
  um produto não é escolhido sozinho, e produto que já está na lista fica "Repetido na lista".
- Antes de gravar, o C5Facil consulta o Consinco pelo código de transição (tipo `I` = id do produto no Varejo Fácil).
  Depois de uma falha, a escrita nunca é repetida às cegas: o Consinco é conferido primeiro.
- Dois métodos de cadastro, escolhidos no parâmetro `cadastro_produto_api`: SMProdutos (um POST, o padrão) ou
  CadastrosEstruturais (um POST por parte, que continua de onde parou). O método usado fica na auditoria.
- Família nova, uma por produto, com o nome da descrição do Varejo Fácil (até 35 caracteres), ou família existente,
  pelo número ou pela busca por nome.
- Complemento do produto (até 15 caracteres) e descrição completa montada como o Consinco monta (família +
  complemento).
- Códigos do produto: os códigos auxiliares do Varejo Fácil vão como EAN de venda; sem nenhum, o id vai também como
  código interno de venda. O código no fornecedor (tipo `F`) vem da referência do fornecedor principal.
- Tributação, origem e marca dos parâmetros (`tributacao_padrao`, `origem_padrao`, `marca_padrao`). A família nova
  vai sem vasilhame, com a lista de venda e o IPI conforme NCM.
- CST de PIS e COFINS (entrada e saída) vindos do Varejo Fácil.
- Natureza da receita (tabelas 4.3.10 a 4.3.17 da EFD-Contribuições): a proposta mostra as naturezas do CST de saída,
  já com a do Varejo Fácil escolhida. É obrigatória quando o CST pede.
- NCM conferido no Consinco ao abrir e ao aprovar. Com `ncm_inexistente` = impedir, família nova com NCM que não
  existe ou está inativo não é aprovada.
- Preço de venda do Varejo Fácil na proposta, enviado ao Consinco como preço base logo depois do produto.
- Botão "Completar o cadastro" para os passos que ficaram faltando (ajustes da família, código no fornecedor, preço),
  sempre conferindo no Consinco antes.
- Cadastro do fornecedor (pessoa + fornecedor) quando ele ainda não existe no Consinco.

#### Notas dos fornecedores (NF-e)

- Índice dos XMLs das NF-e de entrada da pasta do servidor, montada só para leitura. O botão "Ler a pasta de XMLs"
  lê só os arquivos novos ou alterados.
- Na proposta, um bloco por fornecedor com a nota mais recente em que o produto aparece, achada pela nota de entrada
  do Varejo Fácil, pela referência do fornecedor ou pelo código de barras. Os blocos vêm pela data de emissão, a mais
  recente primeiro, com avisos de diferença de NCM, CEST, código de barras e referência. Só para conferência.

#### Preços

- Sincronização de preços por lista de códigos: compara o preço do Consinco com o do Varejo Fácil e grava os
  aprovados como preço base. O mesmo preço não é reenviado durante `precos_aguardar_horas`, enquanto espera a geração
  e a validação no Consinco.
- Produto fora do segmento do preço recebe um aviso para ativar na tela do Consinco e tentar de novo.

#### Listagem

- Tela de listagem com a cópia das famílias e dos produtos do Consinco (tributação, marca, fornecedores, códigos e
  preço), atualizada pelo botão "Sincronizar com o Consinco", com busca, filtros, ordenação e páginas.

#### Geral

- Toda escrita no Consinco fica na auditoria, com usuário, o que foi enviado e o que voltou, e tem tela própria.
- Decisões de negócio em parâmetros e equivalências. O ícone "i" de cada campo mostra de que campo do Varejo Fácil
  ele vem e para que campo do Consinco vai.
- Docker Compose com o app e o PostgreSQL, usando o fuso horário do host nos containers e nas telas.
- Especificações das APIs, testes reais do Postman e pendências em `docs/`.

### Limitações conhecidas

- O PATCH do IPI conforme NCM (`atualizNcmIpi`) dá sempre 400 no Consinco 26.01.37: o ajuste fica pendente e é feito
  pela tela do Consinco.
- A API não ativa o produto de família nova no segmento ECOMMERCE: o preço é recusado até ativar pela tela do
  Consinco.
- O status da lista de venda não muda pela API, só pela tela do Consinco.
- A categoria (árvore mercadológica) não é importada: a equipe classifica na tela do Consinco.
- A natureza da receita ainda não foi conferida numa família gravada pelo C5Facil no Consinco de verdade.
- As dúvidas que dependem de testes no Postman estão em `docs/pendencias.md`.
