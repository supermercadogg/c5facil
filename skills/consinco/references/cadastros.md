# Consinco: cadastro de família, produto e códigos

Cadastro de produto no Consinco pelas APIs **CadastrosEstruturaisAPI** (`/CadastrosEstruturaisAPI/api/v1/...`) e
**SMProdutosAPI** (`/SMProdutosAPI/api/v4/...`). Autenticação, paginação, `Expand` em geral, formatos de erro e o limite
de requisições estão em [geral.md](geral.md). Preço, CST de PIS/COFINS no detalhe, natureza da
receita (`codNatRec`/`seqNatRec`), tabela PIS/COFINS e TributacaoAPI estão em
[precos-tributacao.md](precos-tributacao.md).

Versões: testes até 09/12/2026 na **26.01.37**; depois, na **26.07.020**. As especificações citadas são as da 26.07.

Grau de certeza: **Confirmado** (com a data do teste), **Confirmado pelo uso** (funciona em produção numa integração,
sem teste isolado guardado), **Só na documentação**, **Não testado**.

Exemplos: `{host_consinco}` no lugar do host (ex.: `https://{host_consinco}:8343/CadastrosEstruturaisAPI/api/v1/Familia`),
`USUARIO` no lugar do usuário, zeros no lugar de CNPJ. Os números de família e produto são os reais dos testes.

## Rotas

| Método e caminho | Para que serve | Certeza |
|---|---|---|
| `GET CE/Familia` | Família por `IdFamilia`; lista paginada; `Expand` das partes | Confirmado (01/11 a 09/12/2026); filtro `IdFamiliaImportacaoErp` não testado |
| `POST CE/Familia` | Cria família (sem `idFamilia`: o Consinco tira da sequência) | Confirmado (20/11/2026) |
| `PATCH CE/Familia?idFamilia=N` | JSON Patch nos campos da família; recusa `atualizNcmIpi` e `listaVenda` | Confirmado (17/11 a 09/12/2026) |
| `GET/POST/PATCH CE/Familia/divisao` | Divisão da família (comprador, tributação, origem, embalagem de compra) | POST e PATCH confirmados; GET só na doc. |
| `POST CE/Familia/embalagem` | Embalagem da família | Confirmado (20/11/2026) |
| `POST CE/Familia/vinculo-fornecedor` | Liga um fornecedor (pelo `idFornecedor`) à família | Confirmado (20/11/2026) |
| `POST CE/Familia/categoria` | Liga a família a uma categoria | Não testado |
| `POST CE/Familia/lista-venda` | Liga a família à lista de venda (o "Mix" da tela) | Confirmado (17/11/2026) |
| `GET CE/Categoria`, `GET CE/Categoria/arvore-familia` | Categoria (árvore mercadológica) e o caminho da família | Confirmado (23/11/2026) |
| `POST CE/Produto` | Cria produto numa família que já existe | Confirmado (20/11/2026) |
| `GET CE/Produto` | Produto por `IdProduto`, `IdProdutoImportacaoErp`, `CodigoAcesso`; lista paginada | Lista: confirmado pelo uso; `IdProdutoImportacaoErp`: não testado |
| `GET CE/Produto/produto-codigo` | Códigos de acesso (EAN, interno, transição, fornecedor) | Confirmado (01/11, 10/12, 14/12/2026) |
| `POST CE/Produto/produto-codigo` | Inclui um código num produto | Confirmado (20/11 e 01/12/2026) |
| `POST SM/produtos/produto` | Cria produto e, se quiser, a família junto, num POST só | Confirmado (01/11/2026 em diante) |
| `POST SM/produtos/codigo-acesso` | Inclui código pelo SMProdutos | Confirmado (01/12/2026); grava mal o código `F` |
| `GET/POST CE/Fornecedor` | Fornecedor; o POST cria pessoa + fornecedor juntos | Confirmado (01/11 e 04/11/2026) |
| `GET/POST CE/Pessoa` | Pessoa (CPF/CNPJ) | Confirmado (01/11 e 04/11/2026) |
| `GET CE/Ncm` | NCM cadastrado | Confirmado (21/11/2026) |
| `GET CE/Marca` | Marcas | Confirmado (01/11/2026) |
| `GET CE/Tributacao` | Tributações (ICMS) da divisão | Confirmado pelo uso |
| `GET CE/Divisao`, `GET CE/Segmento` | Divisões e segmentos | Confirmado (30/11/2026) |
| `GET SM/produtos/produtos-empresa`, `.../embalagens-venda-produtos` | Produto ativo por empresa e segmento | Confirmado (30/11/2026) |

`CE` = `https://{host_consinco}:8343/CadastrosEstruturaisAPI/api/v1`; `SM` = `https://{host_consinco}:8343/SMProdutosAPI/api/v4`.

A especificação também traz `PATCH CE/Produto`, `PATCH/DELETE CE/Produto/produto-codigo`, `PATCH CE/Produto/familia-produto`,
`PATCH CE/Familia/embalagem`, `PUT SM/produtos/produto/{seqProduto}`, `PUT/DELETE SM/produtos/codigo-acesso` e as rotas
`SM/familia/*` (PUT/POST/DELETE de família, fornecedor, divisão e embalagem). **Só na documentação**: nenhuma foi testada.

## Família

### GET /Familia

`GET CE/Familia?IdFamilia=112&Expand=familiaEmbalagem,familiaDivisao,familiaFornecedor,familiaCategoria,listaVenda`

- Resposta: `{"hasNext": false, "items": [{...}]}`, mesmo com `IdFamilia` (sempre lista).
- Filtros na especificação: `IdFamilia`, `DtaHorAlteracao`, `IdFamiliaImportacaoErp`, `Filter`, `Expand`, `Fields`,
  `Order`, `Page`, `PageSize`. Nenhum tem descrição.
- **Confirmado:** `IdFamilia` (também em minúsculas, `idFamilia`); `Expand` com qualquer combinação de
  `familiaEmbalagem`, `familiaDivisao`, `familiaFornecedor`, `familiaCategoria`, `listaVenda`.
- **Sem `Expand`, as listas vêm vazias (`[]`), não ausentes.** Uma família sem lista de venda e uma família lida sem
  `Expand=listaVenda` parecem iguais. Confirmado em 17/11/2026 com a `listaVenda`.
- **Confirmado pelo uso:** `Expand=familiaEmbalagem,familiaFornecedor,familiaDivisao` também funciona na lista paginada
  (sem `IdFamilia`).
- **Não testado:** `IdFamiliaImportacaoErp`, `Filter`, `Fields`, `Order`. Se usar `IdFamiliaImportacaoErp`, confira o
  campo na resposta: se o filtro for ignorado, vêm outras famílias.
- **Não há filtro por nome testado.** Para achar família pelo nome, leia todas as páginas (`Page`/`PageSize=500`) e
  filtre do seu lado. Candidatos a testar: `Filter=nomeFamilia eq 'ARROZ'`, `Filter=contains(nomeFamilia,'ARROZ')`,
  `NomeFamilia=ARROZ`, `Fields=idFamilia,nomeFamilia`.

Campos úteis da família (trecho real, família 112):

```json
{"idFamilia": 112, "idMarca": 1, "nomeFamilia": "TESTE C5FACIL SEQUENCIA", "pesavel": "N",
 "pmtDecimal": "N", "pmtMultiplicacao": "N", "aliquotaIpi": 0.0, "codNbmsh": null, "codCest": null,
 "situacaoNfPis": null, "situacaoNfCofins": null, "situacaoNfPisSai": null, "situacaoNfCofinsSai": null,
 "atualizNcmIpi": "N", "codNatRec": null, "seqNatRec": null, "indVasilhame": "N", "checaPeso": "S",
 "idFamiliaImportacaoErp": null, "marca": null, "ncm": null,
 "familiaEmbalagem": [], "familiaDivisao": [], "familiaFornecedor": [], "familiaCategoria": [], "listaVenda": []}
```

- NCM é `codNbmsh` (só dígitos); CEST é `codCest` (número: zeros da frente somem); CSTs de PIS/COFINS são
  `situacaoNfPis`/`situacaoNfCofins` (entrada) e `situacaoNfPisSai`/`situacaoNfCofinsSai` (saída).
- `marca`, `ncm` e os objetos dentro de `familiaDivisao` (`divisao`, `comprador`, `tributacao`...) vêm `null`: o
  `Expand` não traz os nomes. Leia `Marca` e `Tributacao` à parte.
- `familiaDivisao[]`: `idDivisao`, `padraoEmbCompra` (embalagem de compra, ex.: `30.0`), `idComprador`,
  `idTributacao`, `finalidadeFamilia`, `formaAbastecimento`, `codOrigemTrib` (origem da mercadoria, texto `"0"`).
- `familiaFornecedor[]`: `idFornecedor`, `principal` (`S`/`N`), `embalagemCompra`. Traz o id, não o CNPJ.
- `familiaCategoria[]`: **uma linha por nível do caminho** na árvore (ex.: 945, 950, 1303, 1336, 1358), inclusive
  linhas com `status: "I"`. Não é só a categoria folha.
- `idMarca` pode vir `null` em família cadastrada pela tela (família 46, 23/10/2026).

### POST /Familia (CadastrosEstruturais)

**Confirmado (20/11/2026):**

```json
POST CE/Familia
{"nomeFamilia": "TESTE C5FACIL SEQUENCIA", "pesavel": "N", "pmtDecimal": "N", "pmtMultiplicacao": "N",
 "aliquotaIpi": 0, "checaPeso": "S", "idMarca": 1, "indVasilhame": "N", "atualizNcmIpi": "N"}
→ 201 {"idFamilia": 112, ..., "familiaEmbalagem": [], "familiaDivisao": [], "familiaFornecedor": [], ...}
```

- **`idFamilia` é opcional na prática**, embora a especificação o marque como obrigatório. Sem ele, o Consinco tira o
  número da sequência do banco (a mesma da tela), com saltos. Buracos na numeração são normais e **não** são números
  livres: um número acima do valor atual da sequência será sorteado um dia e o cadastro que o sortear falha.
- `atualizNcmIpi` e `indVasilhame` gravam no POST. É o **único** jeito, pela API, de criar família com
  `atualizNcmIpi = N` (o PATCH recusa; veja abaixo).
- A família nasce sem embalagem, divisão, fornecedor, categoria e lista de venda. Cada uma tem o seu POST.
- `nomeFamilia` até 35 caracteres. Também aceita `codNbmsh`, `codCest`, `situacaoNf*`, `codNatRec`, `seqNatRec`,
  `idFamiliaImportacaoERP` (só na documentação o último; o uso para reencontrar a família não foi testado).
- Na 26.07, `checaPeso` deixou de ser obrigatório na especificação.

### PATCH /Familia

`PATCH CE/Familia?idFamilia=283` com corpo JSON Patch (lista de operações):

```json
[{"op": "replace", "path": "/codNatRec", "value": 918}, {"op": "replace", "path": "/seqNatRec", "value": 530}]
→ 200
```

- **Confirmado (02/12/2026):** funciona com `codNatRec` e `seqNatRec`.
- **Confirmado (17/11/2026 a 09/12/2026): `atualizNcmIpi` é sempre recusado.** Na 26.01.37, 400 genérico ("Erro ao
  atualizar a família. Verifique os logs."), com qualquer `op`, em famílias da tela e da API. Na 26.07.020, 400 claro:
  `"O(s) campo(s) (/atualizNcmIpi) não pode(m) ser atualizado(s)."`. A especificação 26.01 marcava o campo como
  `readOnly`; a 26.07 tirou o `readOnly` de todos os campos do `AtualizarFamiliaResDto`, mas o servidor continua
  recusando. **Documentação e servidor divergem: vale o servidor.**
- O `POST /api/v4/produtos/produto` do SMProdutos grava a família com `atualizNcmIpi = S` e não tem o campo. Família
  criada assim só muda para `N` pela tela (ou por um agendamento da TributacaoAPI, veja
  [precos-tributacao.md](precos-tributacao.md); aceito, mas não aplicado até 18/12/2026).
- **Confirmado (17/11/2026):** `path: "/listaVenda/0/status"` dá o mesmo 400. Status de lista de venda não muda pela API.
- **Não testado:** `indVasilhame` e outros campos pelo PATCH.

### Divisão da família

```json
POST CE/Familia/divisao
{"idFamilia": 112, "idDivisao": 1, "padraoEmbCompra": 1, "idComprador": 1, "idTributacao": 999,
 "finalidadeFamilia": "R", "formaAbastecimento": "L", "codOrigemTrib": "0",
 "fatorAtendimento": 1, "margemLucroDivisao": 0}
→ 201 {"idFamilia": 112, "idDivisao": 1, "padraoEmbCompra": 1.0, "codOrigemTrib": "0", ...}
```

- **Confirmado (20/11/2026).** A origem da mercadoria (`codOrigemTrib`, Tabela A do CST) vai direto no POST.
- A especificação exige todos os campos do exemplo, menos `codOrigemTrib`.

```json
PATCH CE/Familia/divisao?idFamilia=61&idDivisao=1
[{"op": "replace", "path": "/codOrigemTrib", "value": "0"}]
→ 200 {"idFamilia": 61, "idDivisao": 1, "padraoEmbCompra": 30.0, "codOrigemTrib": "0", "usuarioAlteracao": "USUARIO", ...}
```

- **Confirmado (01/11/2026).** É o caminho para a origem quando a família foi criada pelo SMProdutos, cujo POST não
  tem o campo. Os parâmetros vão na query (`idFamilia`, `idDivisao`).

### Embalagem e fornecedor da família

```json
POST CE/Familia/embalagem
{"idFamilia": 112, "qtdPorEmbalagem": 1, "embalagem": "UN", "qtdUnidEmbalagem": 1, "status": "A",
 "pesoBruto": 0, "pesoLiquido": 0, "altura": 0, "largura": 0, "profundidade": 0}
→ 201
POST CE/Familia/vinculo-fornecedor
{"idFamilia": 112, "idFornecedor": 1, "principal": "S"}
→ 201
```

- **Confirmado (20/11/2026).** Pesos e medidas são obrigatórios na especificação; `0` é aceito. O vínculo pede o `idFornecedor` do Consinco, não o CNPJ (o SMProdutos é o contrário: pede o CNPJ).
- A embalagem é identificada pela quantidade (`qtdPorEmbalagem`), não pela sigla: as rotas de alteração usam
  `qtdEmbalagem` como chave (`PATCH CE/Familia/embalagem?idFamilia=N&qtdEmbalagem=Q`, só na documentação).

### Lista de venda

```json
POST CE/Familia/lista-venda
{"idFamilia": 81, "idLista": 1, "status": "A"}
→ 201 {"idFamilia": 81, "idLista": 1, "status": "A", "usuarioAlteracao": "USUARIO"}
```

- **Confirmado (17/11/2026).** `status` segue o "Mix" da tela: marcado = `A`, desmarcado = `I`.
- Só aparece no GET com `Expand=listaVenda`.
- **2º POST da mesma lista é recusado:** 400 `"Existe família com lista venda relacionada."`. Não duplica, mas também
  não troca o status.
- **Não há rota para trocar o status:** `PATCH CE/Familia/lista-venda` dá 405 (a rota não existe) e o PATCH da
  família com `/listaVenda/0/status` dá 400. Só pela tela.
- Nesta instalação toda família usa só a lista 1 (escolha local). A família criada pelo SMProdutos nasce sem lista.

### Categoria

- `GET CE/Categoria?IdCategoria=945`: `idCategoria`, `nroDivisao`, `tipo` (`M` mercadológica, `C`...),
  `nivelHierarquia`, `descricao`, `aceitaFamilia` (`S` só nos níveis que aceitam família), `idCategoriaPai`, `status`,
  `caminhoCompleto`. **Confirmado.**
- `GET CE/Categoria/arvore-familia?IdFamilia=46&NroDivisao=1&Tipo=M`: a árvore até a família, aninhada em
  `categoriasFilho`. **Os três filtros são obrigatórios**: só com `IdFamilia`, 400 `"O(s) filtro(s) IdFamilia,
  NroDivisao e Tipo é(são) obrigatório(s) para realizar a consulta."`. **Confirmado (23/11/2026).**
- O vínculo da família aparece no nó que aceita família, mas com o `idCategoria` do nível de cima (família 46: nó
  1358, vínculo com 1336; família 81: nó 661, vínculo com 644). Comportamento observado, sem explicação.
- **Confirmado (23/11/2026):** família criada sem categoria (pelo SMProdutos sem `idCategoria`, ou pelo
  CadastrosEstruturais sem `POST Familia/categoria`) fica **sem categoria nenhuma**, e não em "A CLASSIFICAR":
  `arvore-familia` e `Familia/familia-categoria` voltam vazios. O Consinco aceita família sem categoria.
- `POST CE/Familia/categoria` (`idFamilia`, `idCategoria`, `nroDivisao`, `status`): **Não testado.**

## Produto

### POST /api/v4/produtos/produto (SMProdutos)

Cria o produto e, com `dadosFamilia`, a família junto, numa transação. **Confirmado (01/11/2026, família 61, produto 11).**

```json
POST SM/produtos/produto
{"dadosFamilia": {
   "familia": "PRESTIGIO MORANGO/CHOCOLATE 33G", "idMarca": 1, "pesavel": "N", "permiteDecimal": "N",
   "permiteMultiplicacao": "N", "IndicadorVasilhame": "N", "codigoNBMSH": "18063110", "cestCodigo": "1700200",
   "cstPISEntrada": "50", "cstPISSaida": "01", "cstCOFINSEntrada": "50", "cstCOFINSSaida": "01",
   "embalagem": [{"QtdEmbalagem": 1, "SiglaEmbalagem": "UN", "Status": "A", "QtdUnitEmbalagem": 1},
                 {"QtdEmbalagem": 30, "SiglaEmbalagem": "CX", "Status": "A", "QtdUnitEmbalagem": 30}],
   "fornecedores": [{"cnpj": "00000000000000", "fornecedorPrincipal": "S"}],
   "divisoes": [{"numeroDivisao": 1, "embalagemCompraPadrao": 30, "idComprador": 1, "numeroTributacao": 999,
                 "finalidadeFamilia": "R", "formaAbastecimento": "L"}]},
 "descricaoCompleta": "PRESTIGIO MORANGO/CHOCOLATE 33G", "descricaoReduzida": "PRESTIGIO MORANGO/CH",
 "codigos": [{"TipoCodigo": "E", "CodigoAcesso": "7891000364918", "QtdEmbalagem": 1, "IndUtilVenda": "S"},
             {"TipoCodigo": "I", "CodigoAcesso": "7681", "QtdEmbalagem": 1, "IndUtilVenda": "N"}]}
→ 201 {"seqProduto": 11, "seqFamilia": 61, "complemento": null, "descricaoCompleta": "...",
       "indProcessoFabricacao": "S", "descricaoGenerica": "PRESTIGIO MORANGO/CHOCOLATE 33G", ...}
```

- **Família existente:** troque `dadosFamilia` por `"seqFamilia": N`. Confirmado pelo uso (produtos em família existente
  gravados desde 26/11/2026) e pelo teste de 10/12/2026 com `seqFamilia` 112 e 41 (recusados só pelo EAN repetido).
- **Tudo ou nada.** Uma recusa desfaz tudo ("Transação desfeita"): nem família nem produto ficam. Ex.: sem `idMarca`,
  400 `"Erro ao adicionar a familia. Transação desfeita. - [Exceção de Negócio] Marca informada não existe!."`.
  `idMarca` é obrigatório na prática (a especificação não marca).
- O fornecedor vai pelo **CNPJ de 14 dígitos** e precisa já existir como fornecedor no Consinco.
- **Campos com maiúscula inicial** em `codigos[]`, `embalagem[]` e `IndicadorVasilhame`; o resto em camelCase. Copie os
  nomes da especificação letra por letra.
- **Sem `IndicadorVasilhame`, a família nasce com `indVasilhame = I`.** Com `"N"`, fica `N`. Confirmado (12/11/2026).
- **A família nasce com `atualizNcmIpi = S`**: o POST não tem o campo e o PATCH recusa (veja acima).
- **Não tem** origem da mercadoria (`codOrigemTrib`), natureza da receita (`codNatRec`/`seqNatRec`), lista de venda nem
  segmento. Origem: `PATCH Familia/divisao` logo depois. Natureza: `PATCH Familia`. Lista: `POST Familia/lista-venda`.
- CSTs de PIS/COFINS no `dadosFamilia` gravam nos `situacaoNf*` da família. Confirmado (20/11/2026).
- Sem `idCategoria` na divisão, aceito (201). A família fica sem categoria.
- **Descrição completa:** o Consinco monta com nome da família + complemento e **ignora** a `descricaoCompleta` do POST
  (observado; não conferido se junta com espaço). A **descrição genérica** é preenchida sozinha com a completa.
- `complemento`: o SMProdutos devolve `complemento` na resposta. Nesta instalação o limite usado é 15 caracteres,
  em maiúsculas; a especificação do CadastrosEstruturais diz até 50. A origem do 15 não está documentada.
- `descricaoReduzida`: até 24 caracteres (especificação do CadastrosEstruturais).
- **Não testado:** se o Consinco recusa dois produtos na mesma família com o mesmo complemento (ou os dois sem).
- Código repetido: veja "Códigos do produto".

### POST /Produto (CadastrosEstruturais, uma rota por parte)

```json
POST CE/Produto
{"idFamilia": 112, "descricaoCompleta": "TESTE C5FACIL SEQUENCIA", "descricaoReduzida": "TESTE C5FACIL SEQ",
 "processoFabricacao": "S"}
→ 201 {"idProduto": 17, "idFamilia": 112, "descricaoGenerica": null, "processoFabricacao": "S",
       "idProdutoImportacaoERP": null, ...}
```

- **Confirmado (20/11/2026).** Sem `idProduto`, o Consinco tira da sequência (produto 17 depois do 16).
- **`processoFabricacao` é obrigatório na prática**, embora a especificação diga opcional. Sem ele, 400:
  `"O campo ProcessoFabricacao é obrigatório."` e a lista de valores: `S` nenhum processo de produção, `B` base para
  decomposição, `F` final composto, `V` composição variável, `I` insumo, `C` composto para separação, `M` movimento
  automático.
- Obrigatórios: `idFamilia`, `descricaoCompleta` (até 50, exigida mesmo sendo montada pelo Consinco),
  `descricaoReduzida` (até 24).
- **Sem `descricaoGenerica`, fica vazia** (diferente do SMProdutos). Mande igual à completa (até 120).
- `idProdutoImportacaoERP` (e `idFamiliaImportacaoERP` na família) guardam o id do sistema de origem; servem para
  reencontrar o registro se a resposta do POST se perder. **Não testado** (nem a gravação, nem o filtro
  `IdProdutoImportacaoErp` do GET). O nome muda de caixa: `idProdutoImportacaoERP` no POST, `IdProdutoImportacaoErp` no
  filtro e `idFamiliaImportacaoErp` no GET da família. Compare sem diferenciar maiúsculas.

Cadastro completo pelo CadastrosEstruturais, na ordem da tela (cada passo é um POST; **não é transação**):

1. `POST Familia` (sem `idFamilia`; `atualizNcmIpi`, `indVasilhame`, CSTs e natureza vão aqui)
2. `POST Familia/embalagem` (uma por embalagem)
3. `POST Familia/divisao` (com `codOrigemTrib`)
4. `POST Familia/categoria` (opcional; não testado)
5. `POST Familia/vinculo-fornecedor` (`idFornecedor`, `principal: "S"`)
6. `POST Familia/lista-venda`
7. `POST Produto` (sem `idProduto`)
8. `POST Produto/produto-codigo` (um por código; o `I` primeiro, para o produto ser achado se algo parar no meio)

Como não é transação, uma falha no meio deixa família ou produto pela metade. Consulte antes de cada passo (GET da
família com `Expand`, `produto-codigo`) e retome de onde parou. No teste de 20/11/2026 o produto foi criado antes da
embalagem e foi aceito; a ordem acima é a da tela. **Não testado:** se o produto feito só pelo CadastrosEstruturais fica
igual ao do SMProdutos (produto por empresa, situação de compra e venda, segmento).

## Códigos do produto

### Tipos e campos

| `TipoCodigo` | Uso | `IndUtilVenda` usual |
|---|---|---|
| `E` | EAN / código de barras (também aceita código curto numérico) | `S` (vende no PDV) |
| `B` | Código interno | `S` quando o produto não tem EAN |
| `I` | Código de transição: id do produto no sistema de origem | `N` |
| `F` | Código do produto no fornecedor (com `cgcFornecedor`) | `N` |

- O PDV só vende produto com pelo menos um código com `IndUtilVenda = S`.
- `B` com `S` foi aceito (12/11/2026, produto 14). **Não testado:** se o PDV acha o produto pelo `B`.
- **Não testado:** `E` com código curto que não é EAN (o Consinco confere o dígito? com quantos zeros?).

### GET /Produto/produto-codigo

`GET CE/Produto/produto-codigo?CodigoAcesso=7896090703630&TipoCodigo=E`

```json
{"hasNext": false, "items": [{"cgcFornecedor": "0", "tipoCodigo": "E", "idFamilia": 112, "qtdPorEmbalagem": 1.0,
  "idProduto": 17, "indUtilVenda": "S", "codigoAcesso": "7896090703630", "indPrefEdi": null,
  "indEanTribNfe": null, "indUtilWms": "S", "usuarioAlteracao": "USUARIO"}]}
```

- **Confirmado:** `CodigoAcesso` + `TipoCodigo` (10/12/2026), `SeqFamilia` (01/11/2026), `SeqFamilia` +
  `TipoCodigo=F` (14/12/2026). Na especificação também: `CgcFornecedor`, `SeqProduto`, `QtdEmbalagem`,
  `IndUtilVenda`, `Page`, `PageSize`.
- Nos testes, `CodigoAcesso` devolveu só o código exato. Confira `codigoAcesso` e `tipoCodigo` na resposta mesmo assim:
  não se sabe se o filtro é "igual" ou "contém".
- É a consulta para achar o produto pelo código de transição (`TipoCodigo=I`) antes de qualquer escrita.
- Sem filtro nenhum, com `Page`/`PageSize`, devolve todos os códigos. **Confirmado pelo uso.**
- `cgcFornecedor` vem `"0"` nos códigos que não são `F`. No `F`, vem a raiz do CNPJ **como número, sem o zero da
  frente** (enviado `"0XXXXXXX"`, volta `"XXXXXXX"`). Compare como número.
- `qtdPorEmbalagem` é número com decimal (`30.0`). Produto cadastrado pela tela pode ter todos os códigos na
  embalagem de compra (família 46: `E` e `I` com `30.0`).

### POST /Produto/produto-codigo

```json
POST CE/Produto/produto-codigo
{"idProduto": 17, "idFamilia": 112, "codigoAcesso": "900000017", "tipoCodigo": "I", "qtdPorEmbalagem": 1,
 "indUtilVenda": "N"}
→ 201 {"cgcFornecedor": "0", "tipoCodigo": "I", "idProduto": 17, "codigoAcesso": "900000017", ...}
```

- **Confirmado (20/11/2026).** Um código por chamada. Obrigatórios: `idProduto`, `tipoCodigo`, `codigoAcesso` (até 60).
- Código `F`: mande `"cgcFornecedor"` com **os 8 primeiros dígitos do CNPJ** (a raiz, com o zero da frente). Com os 14
  dígitos, 400 (no máximo 8 caracteres). Com 8, 201, e a tela do Consinco associa o fornecedor. **Confirmado
  (01/12/2026).** A raiz vale para todas as filiais do mesmo CNPJ.
- O `F` foi aceito com fornecedor que não estava ligado à família, mas a tela do Consinco mostra "fornecedor não
  encontrado" quando a raiz não é de um fornecedor da família ou a embalagem não é da família (caso real observado em
  14/12/2026). Ponha o `F` na embalagem de compra (`padraoEmbCompra` da divisão) e com fornecedor da família.

### Código F pelo SMProdutos: não use

- No `codigos[]` do `POST SM/produtos/produto` e no `POST SM/produtos/codigo-acesso`, o código F vai com
  `CNPJFornecedor` de 14 dígitos e volta 201, **mas a raiz fica gravada com o zero da frente** (ex.: `"0XXXXXXX"`), e a
  tela avisa que o CNPJ raiz não foi encontrado no cadastro de fornecedores. Com 12 dígitos, o POST do produto dá 500.
  **Confirmado (01/12/2026).** A tela grava a raiz sem o zero. Mande o F pelo `POST CE/Produto/produto-codigo` depois
  de criar o produto.

### Código repetido

**Confirmado (10/12/2026, 26.07.020):** EAN que já é de outro produto, no `POST SM/produtos/produto`:

```json
→ 400 {"CodigoErro": "400", "Mensagens": [
   "[Exceção de Negócio] Erro ao adicionar novo produto. Transação desfeita. - [Repository Exception] Erro ao adicionar novo código. ...",
   ...,
   "ORA-00001: unique constraint (CONSINCO.MAP_PRODCODIGOPK) violated"], "statusCode": 400}
```

- O POST inteiro é desfeito: o produto não é criado. O Consinco não deixa dois produtos com o mesmo código.
- A mensagem não diz qual código é. Procure cada código do corpo no `GET produto-codigo` (código exato, por tipo).
- Antes de criar, procure cada EAN no `produto-codigo` com `TipoCodigo=E`: um produto cadastrado à mão na tela sem o
  `I` não é achado pela busca do `I`, mas o EAN dele bloqueia o novo.
- **Não testado:** a mesma recusa no `POST CE/Produto/produto-codigo` (espera-se igual, pela chave da tabela).

## Fornecedor e pessoa

### GET

- `GET CE/Fornecedor?CpfCnpjFornecedor=00000000000000` e `GET CE/Pessoa?CPFCNPJ=00000000000000` devolvem só aquele
  documento. **Confirmado (04/11/2026).** Confira o documento na resposta mesmo assim.
- O Consinco guarda o documento **sem os dois dígitos verificadores** (`numeroCPFCNPJ`, texto) e os dígitos à parte
  (`digitoCPFCNPJ`, número: `83`, ou `5` para `05`). Para montar: `numeroCPFCNPJ + str(digito).zfill(2)`.
- O fornecedor traz o documento só em `pessoa.numeroCPFCNPJ` + `pessoa.digitoCPFCNPJ`; a pessoa traz também
  `cpfcnpj` completo.

### POST /Fornecedor

```json
POST CE/Fornecedor
{"tipo": "D", "microEmpresa": "N", "condicaoFrete": "C", "status": "A",
 "pessoa": {"nomeRazaoSocial": "EMPRESA EXEMPLO LTDA", "fantasia": "EXEMPLO", "tipoPessoa": "J", "status": "A",
            "nomeCidade": "CIDADE", "ufCidade": "CE", "paisCidade": "BRASIL", "nomeBairro": "BAIRRO",
            "tipoLogradouro": "R", "nomeLogradouro": "116, KM 23", "numeroLogradouro": "S/N", "cep": "00000000",
            "numeroCPFCNPJ": "000000000000", "digitoCPFCNPJ": 0, "inscricaoEstadualRG": "000000000",
            "contribuinteICMS": "S"}}
→ 201 {"idFornecedor": 1302, "pessoa": {"idPessoa": 1302, "descricaoLogradouro": "R 116, KM 23", ...},
       "fornecedorDivisao": []}
```

**Confirmado (01/11/2026):**

- **Cria a pessoa e o fornecedor juntos.** Sem `pessoa`, não cria.
- **Recusa se já existe pessoa com o mesmo CPF/CNPJ** (400 `"Pessoa com CPF/CNPJ ... já existe."`). Não há rota para
  transformar uma pessoa existente em fornecedor: só pela tela, ou excluindo a pessoa (decisão de uma pessoa, nunca da
  automação).
- **`idFornecedor` e `idPessoa` enviados são ignorados**; o Consinco usa o próximo livre.
- **O logradouro precisa existir** no cadastro da tela (cidade › bairro › logradouro). Senão, 400 `"Logradouro
  informado não está cadastrado na base de dados. Verifique."`. Mande o tipo e o nome separados (`tipoLogradouro: "R"`,
  `nomeLogradouro: "116, KM 23"`); a resposta junta em `descricaoLogradouro`.
- O Consinco grava textos em maiúsculas (`"s/n"` vira `"S/N"`). Fornecedor: `idFornecedor`, `fornecedor`, `pessoa{}`.

## NCM, marca, tributação, divisão e segmento

### NCM

```json
GET CE/Ncm?CodNcm=16023200
→ {"hasNext": false, "items": [{"codNcm": "16023200", "descricao": "PREPARACOES ALIMENTICIAS ...",
    "status": "A", "dtaInicioVigencia": "1990-01-01T00:00:00", "dtaFimVigencia": "2050-12-31T00:00:00", ...}]}
GET CE/Ncm?CodNcm=16023230 → {"hasNext": false, "items": []}
```

- **Confirmado (21/11/2026).** `codNcm` só com dígitos; o filtro é exato (não traz parecidos). Confira `status` e a
  vigência.
- **O Consinco aceita família com NCM que não existe no cadastro dele**, sem erro (21/11/2026), mas isso atrapalha
  outras funções da tela. Valide o NCM pelo GET antes de criar a família.

### Marca

- `GET CE/Marca` → `items[]` com `idMarca`, `nomeMarca`, `status`, `tipoMarca`. Filtros `IdMarca`, `NomeMarca` (só na
  documentação). **Confirmado (01/11/2026).** Na instalação testada, a marca 1 é "SEM MARCA".
- A marca é da família (`idMarca`) e é obrigatória no POST do SMProdutos.

### Tributação

- `GET CE/Tributacao` → `idTributacao`, `descricao`, `status`, ... A lista paginada é **confirmada pelo uso**; o nome
  em `descricao` está na especificação e não tem teste guardado. A tributação (ICMS) é da **divisão** da família (`familiaDivisao[].idTributacao`), não da família.
- O código `999` ("A DEFINIR") é uma tributação desta instalação, aceita pelo POST (01/11/2026). Escolha local.

### Divisão e segmento

- `GET CE/Divisao` → `idDivisao`, `nomeDivisao`, `tipoDivisao`. `GET CE/Segmento` → `nroSegmento`, `descricao`,
  `status`, `nroDivisao`. **Confirmado (30/11/2026).**
- **Nenhuma rota de gravação de família ou produto tem segmento** (só o POST de preço tem `nroSegmento`). O Consinco
  escolhe sozinho em que segmentos o produto novo nasce ativo, e **a API não ativa produto em segmento**.
- Observado: até 26/11/2026 (a divisão tinha só o segmento 1) o produto de família nova nascia ativo; depois que a
  divisão ganhou o segmento 2, o produto de família nova passou a nascer **sem nenhum segmento ativo**. Produto em
  família existente continuou nascendo ativo. Sem segmento, o preço é recusado (400 "Produto escolhido não tem vínculo
  com a empresa/segmento escolhida ou está inativa para venda"). Ativação só pela tela (cadastro da família, aba
  empresa/segmento).
- Rotas novas a acompanhar, vistas no TDN (página 1157535752) em 23/12/2026:
  `CE/Produto/produto-empresa/{seqProduto}/{nroEmpresa}` e `CE/Produto/produto-empresa/status`. Não estão na
  especificação 26.07.020, e a `status` não existe na instância dessa versão; método, corpo e efeito no segmento são
  desconhecidos. **Não testado.**
- Para conferir: `GET SM/produtos/embalagens-venda-produtos?modelo.idProduto=N&modelo.segmento=S` (lista vazia = inativo
  no segmento; traz `PrecoVendaNormal`) e `GET SM/produtos/produtos-empresa?modelo.idProduto=N` (`StatusCompra`,
  `StatusVenda`, `CodigoAcessoPrincipal`). Ativar pela tela **não** muda o `DataUltimaAtualizacao` do produto.
  As rotas do SMProdutos devolvem lista pura (sem `hasNext`/`items`) e campos em PascalCase.

## Leitura em massa

Para montar uma cópia do catálogo, leia página por página (`Page=1..n`, `PageSize=500`) até vir página vazia,
`hasNext: false` ou nenhum item novo. **Confirmado pelo uso** (sincronização em produção desde 30/11/2026); o tamanho
máximo de página não foi testado. Detalhes de paginação em [geral.md](geral.md).

| Dado | Rota | Chave de um item |
|---|---|---|
| Famílias | `GET CE/Familia?Expand=familiaEmbalagem,familiaFornecedor,familiaDivisao` | `idFamilia` |
| Produtos | `GET CE/Produto` | `idProduto` |
| Códigos | `GET CE/Produto/produto-codigo` (sem filtro) | `idProduto` + `codigoAcesso` + `tipoCodigo` + `qtdPorEmbalagem` + `cgcFornecedor` |
| Fornecedores | `GET CE/Fornecedor` | `idFornecedor` |
| Marcas | `GET CE/Marca` | `idMarca` |
| Tributações | `GET CE/Tributacao` | `idTributacao` |

- Junte os nomes do seu lado: marca pelo `idMarca` da família, tributação pelo `idTributacao` da divisão, fornecedor
  pelo `idFornecedor` do `familiaFornecedor`.
- Família sem produto existe e aparece só na leitura de famílias.
- A chave do código precisa de todos os campos: o mesmo `codigoAcesso` pode existir em tipos diferentes e, no `F`, em
  fornecedores diferentes.

## Armadilhas

1. **POST de família pelo SMProdutos grava `atualizNcmIpi = S` e o PATCH não muda.** Se precisar de `N`, crie a família
   pelo `POST CE/Familia` ou corrija na tela. A especificação 26.07 sugere que o PATCH aceita; o servidor recusa.
2. **Sem `IndicadorVasilhame` (com "I" maiúsculo), a família nasce com `indVasilhame = I`.**
3. **O POST do SMProdutos é tudo ou nada; o caminho do CadastrosEstruturais não é.** Um código repetido desfaz o
   SMProdutos inteiro; no CadastrosEstruturais, a família pode ficar criada sem produto.
4. **Lista de venda: um POST só.** O 2º é recusado e o status não muda pela API. Confira com `Expand=listaVenda`
   antes; sem o `Expand`, a lista vem `[]` mesmo existindo.
5. **`Expand` ausente = listas vazias.** Nunca conclua "não tem divisão/fornecedor/lista" sem o `Expand` certo.
6. **Código F só pelo `CE/Produto/produto-codigo`, com 8 dígitos.** Pelo SMProdutos a raiz fica com o zero da frente e a
   tela não acha o fornecedor; com 14 dígitos no CadastrosEstruturais, 400.
7. **A raiz do CNPJ volta sem o zero da frente.** Compare `cgcFornecedor` como número.
8. **Descrição completa enviada é ignorada:** vira nome da família + complemento. Para mudar a descrição de vários
   produtos, mude o nome da família (que é compartilhado).
9. **`descricaoGenerica` fica vazia no `POST CE/Produto` se não for enviada.** O SMProdutos preenche sozinho.
10. **`processoFabricacao` é obrigatório no `POST CE/Produto`**, ao contrário da especificação. Use `S`.
11. **`idFamilia`/`idProduto` são opcionais nos POSTs**, ao contrário da especificação. Não escolha números: a
    sequência do banco pode sortear o mesmo número depois. Buracos na numeração não são números livres.
12. **Fornecedor: id enviado é ignorado, pessoa existente bloqueia e o logradouro precisa existir.**
13. **Família sem categoria fica sem nenhuma**, não em "A CLASSIFICAR". `arvore-familia` exige `IdFamilia`,
    `NroDivisao` e `Tipo` juntos.
14. **NCM inexistente é aceito sem erro.** Valide com `GET CE/Ncm` antes.
15. **A API não ativa produto em segmento.** Produto de família nova pode nascer inativo em todos os segmentos e o
    preço é recusado até alguém ativar pela tela.
16. **Busca de família por nome não tem filtro testado:** leia todas as páginas e filtre localmente.
17. **Nomes de campo mudam entre as APIs:** `seqProduto`/`seqFamilia` (SMProdutos) = `idProduto`/`idFamilia`
    (CadastrosEstruturais); `codigoNBMSH` = `codNbmsh`; `cstPISSaida` = `situacaoNfPisSai`; `permiteDecimal` =
    `pmtDecimal`; `IndicadorVasilhame` = `indVasilhame`; `idProdutoImportacaoERP` (POST) = `IdProdutoImportacaoErp`
    (filtro).
18. **Antes de qualquer escrita de produto, procure pelo código `I` e pelos EANs.** Repetir um POST depois de timeout
    ou 5xx sem consultar pode criar produto em dobro (o SMProdutos não tem chave de idempotência).
