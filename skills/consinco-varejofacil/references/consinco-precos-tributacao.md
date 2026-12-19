# Consinco: preços e tributação

Preço de venda (PrecificacaoAPI e leitura pelo SMProdutosAPI), dados fiscais da família no CadastrosEstruturaisAPI
(CST de PIS/COFINS, natureza da receita, IPI conforme NCM) e a TributacaoAPI. Versões testadas: 26.01.37 (até
09/12/2026) e 26.07.020 (desde 09/12/2026).

Autenticação, paginação, formato de erro e escrita segura estão em [consinco-geral.md](consinco-geral.md). Família,
produto, divisão, NCM e códigos (fora da parte fiscal) estão em [consinco-cadastros.md](consinco-cadastros.md).

Todos os caminhos começam em `https://{host_consinco}:8343`. Nos exemplos, nomes de usuário viraram `USUARIO`.

## Rotas

| Método e caminho | Para que serve | Certeza |
|---|---|---|
| `POST /PrecificacaoAPI/api/v1/Preco/inclusao-preco-simples` | Grava o **preço base** de um produto numa empresa/segmento/embalagem | Confirmado (03/11 e 23/11/2026; uso diário desde 24/11) |
| `POST /PrecificacaoAPI/api/v1/Preco/inclusao-preco-completa` | Mesmo corpo do simples; diferença não documentada | Só na documentação |
| `GET /SMProdutosAPI/api/v4/produtos/precos-produtos` | Preço de venda (praticado) por produto e embalagem | Confirmado (03/11/2026) |
| `GET /SMProdutosAPI/api/v4/produtos/precos-embalagens` | Preço de venda por código de acesso | Confirmado (03/11/2026) |
| `GET /SMProdutosAPI/api/v4/produtos/embalagens-venda-produtos` | Embalagens ativas para venda num segmento (serve para saber se o produto está no segmento) | Confirmado (30/11/2026) |
| `GET /SMProdutosAPI/api/v4/produtos/produtos-empresa` | Produto por empresa: divisão, embalagens, status de compra e venda | Confirmado (30/11/2026) |
| `GET /SMProdutosAPI/api/v4/produtos/indice-sugestao-preco-venda` | Rota nova da 26.07 | Só na documentação |
| `GET /CadastrosEstruturaisAPI/api/v1/Segmento` | Segmentos e a divisão de cada um | Confirmado (30/11/2026) |
| `GET /CadastrosEstruturaisAPI/api/v1/Tributacao` | Tributações (ICMS) usadas na divisão da família | Confirmado pelo uso (nome em `descricao`) |
| `GET /CadastrosEstruturaisAPI/api/v1/Tributacao/tabela-pis-cofins` | Tabelas auxiliares do SPED (4.3.5 a 4.3.18), com os itens de natureza da receita | Confirmado (02/12/2026) |
| `GET /CadastrosEstruturaisAPI/api/v1/Tributacao/tabela-pis-cofins-itens-ncm` | Itens de natureza ligados a um NCM | Não testado |
| `PATCH /CadastrosEstruturaisAPI/api/v1/Familia` | Muda dados da família; funciona com `codNatRec`/`seqNatRec`, **recusa** `atualizNcmIpi` | Confirmado (02/12 e 09/12/2026) |
| `POST /TributacaoAPI/api/v1/Agendamento/atualiza/dados-fiscais-familia` | Agenda mudança fiscal da família com data de vigência | Confirmado que aceita (15/12/2026); não aplicado até 18/12 |
| `GET /TributacaoAPI/api/v1/Agendamento/atualiza/dados-fiscais-familia` | Lista os agendamentos | Confirmado (15/12/2026) |
| Demais rotas da TributacaoAPI | Agendamentos por divisão e por UF, CFOP, IBPT | Só na documentação |

## Preços

### Preço base x preço praticado

**Confirmado (24/11/2026).** O Consinco tem dois preços:

- **Preço base**: o que o `POST inclusao-preco-simples` grava. Não vale na hora.
- **Preço praticado** (o de venda): o que o PDV usa e o que o `GET precos-produtos` mostra.

O preço base vira praticado de dois jeitos:

1. pela **rotina diária** do servidor (o preço base passa a valer no dia seguinte);
2. na hora, pela **tela** do Consinco: **Preço › Atacado/Varejo › Geração de Preço** e depois **Preço › Atacado/Varejo
   › Validação de Preço**.

Não há rota de API para gerar ou validar preço, nem para ler o preço base ou o registro gravado (a PrecificacaoAPI só
tem os dois POSTs).

**Não resolvido:** o registro 1 (produto 11, 03/11/2026) nunca foi aplicado pela rotina diária: em 19/11, 16 dias
depois, o preço de venda continuava 0,00. O produto foi criado pelo Postman antes de a família ter lista de venda;
talvez por isso não entre na geração. Com os produtos criados depois (com lista de venda), o preço apareceu depois da
geração e validação (produto 14, 23/11/2026).

### POST inclusao-preco-simples

`POST /PrecificacaoAPI/api/v1/Preco/inclusao-preco-simples`. O corpo é uma **lista**, mesmo para um preço só.

| Campo | Tipo | Uso real |
|---|---|---|
| `nroLinha` | int | Obrigatório na especificação. Número da linha na lista (1, 2, …) |
| `nroEmpresa` | int | Empresa do preço |
| `nroSegmento` | int | Segmento do preço (ex.: 1 = SUPERMERCADO) |
| `seqProduto` | int | Número do produto no Consinco |
| `qtdEmbalagem` | number | Quantidade da embalagem (1 = unidade) |
| `preco` | number | Preço em R$ (mande com 2 casas) |
| `motivoAltManual` | string | Texto livre de motivo. Tamanho máximo não documentado |
| `dtaProgAlteracao` | date-time | Data programada. **Não testado** |
| `cnpj`, `codAcesso`, `codInterno` | string | Alternativas a empresa e produto (CNPJ da empresa, EAN, código interno). **Só na documentação** |

Requisição e resposta reais (**Confirmado**, 03/11/2026):

```json
[{"nroLinha": 1, "nroEmpresa": 1, "nroSegmento": 1, "seqProduto": 11, "qtdEmbalagem": 1,
  "preco": 5.49, "motivoAltManual": "SINCRONIZACAO C5FACIL"}]
```

```json
201 Created
[{"seqLogPreco": 1, "expandables": []}]
```

- `seqLogPreco` é sequencial (o primeiro envio da instalação foi o 1). Guarde-o: é a única pista do envio. **Não
  confirmado** que a tela de Geração de Preço mostre esse número.
- O 201 quer dizer só que o preço base foi registrado. Não quer dizer que o produto vende por esse preço.
- **Não testado:** lista com várias linhas na mesma chamada (a especificação devolve uma lista de `seqLogPreco`; não
  se sabe se é uma por linha nem o que acontece se uma linha falhar). O uso real manda uma linha por chamada.
- Sem `dtaProgAlteracao`, o envio não foi recusado. Se ela antecipa ou programa a geração, não se sabe.

### Recusa por produto fora do segmento

**Confirmado (26/11/2026).** Se o produto não está ativo para venda na empresa/segmento do preço, o POST dá **400**
com esta mensagem nos `details`:

```
Produto escolhido não tem vínculo com a empresa/segmento escolhida ou está inativa para venda
```

Nada é gravado. **Nenhuma rota de gravação** (SMProdutos, CadastrosEstruturais, PrecificacaoAPI) ativa um produto num
segmento: o único campo de segmento nas escritas é o `nroSegmento` do próprio preço. A ativação é pela tela do
Consinco (cadastro da família, aba Empresa/Segmento). Depois de ativar, o mesmo POST passa (segundos ou dias depois).

Como aconteceu nesta instalação: até 26/11/2026 13:16, o produto criado pelo `POST SMProdutosAPI/api/v4/produtos/produto`
com família nova nascia ativo no segmento 1 e o preço entrava logo depois. Na tarde de 26/11/2026 foi criado o
segmento 2 (ECOMMERCE) na mesma divisão 1; desde então, o produto de família nova nasce **sem nenhum segmento ativo**
(produto 113: `produtos-empresa` e `embalagens-venda-produtos` voltam 200 com lista vazia nos segmentos 1 e 2) e o preço
é recusado. Os produtos novos em famílias criadas pela API depois disso também nascem sem segmento; em famílias antigas,
entram com o segmento. O corpo do POST do produto era o mesmo antes e depois. **Não se sabe** a regra com que o
Consinco escolhe os segmentos de um produto novo quando a divisão tem mais de um.

Para conferir se o produto está num segmento (**Confirmado**, 30/11/2026; lista vazia = não está ativo):

```
GET /SMProdutosAPI/api/v4/produtos/embalagens-venda-produtos?modelo.idProduto=16&modelo.segmento=1
```

```json
[{"NumeroEmpresa": 1,
  "Embalagens": [{"NumeroSegmento": 1, "Embalagem": "UN", "QtdEmbalagem": 1.0, "Status": "A",
                  "CodigoAcesso": "122", "PrecoVendaNormal": 0.0, "PrecoVendaPromocao": 0.0}],
  "IdProduto": 16, "IdFamilia": 102, "DataUltimaAtualizacao": "2026-11-26T07:01:44"}]
```

Ativar o segmento pela tela **não muda** o `DataUltimaAtualizacao` do produto (produto 248, 01/12/2026). Não use essa
data para saber se algo mudou.

### Limite de gravações por minuto

**Confirmado (18/12/2026), três vezes:** a PrecificacaoAPI respondeu **429** a partir da **101ª** gravação dentro de
um minuto, com a mensagem "Você atingiu o limite de requisições". A [documentação
da TOTVS](https://tdn.totvs.com/pages/releaseview.action?pageId=638227184) fala em 500 escritas por minuto por usuário e rota (e 2000 leituras): na prática o limite desta rota é 100.

- Mande no máximo ~90 por minuto por usuário, numa janela deslizante (500 preços levam uns 6 minutos).
- Depois de um 429, pare a rota por um minuto. **Não testado** se a resposta traz `Retry-After`.
- Trate o 429 como "não processado", mas confira o preço pelo GET antes de reenviar, como em qualquer falha.
- **Não testado** se o limite é por rota ou por API inteira, e se vale igual para as outras APIs de escrita.

### GET precos-produtos (preço de venda)

`GET /SMProdutosAPI/api/v4/produtos/precos-produtos`. Parâmetros com prefixo `modelo.`: `idProduto`, `nroEmpresa`,
`numeroSegmento`, `idFamilia`, `codigoAcesso`, `statusVenda`, `dataAtualizacao`, `_pageNo`, `_pageSize`, entre outros.

**Confirmado (03/11/2026):** devolve uma **lista pura** (sem `items`/`hasNext`), uma linha por embalagem, com nomes em
PascalCase (o CadastrosEstruturais usa camelCase).

```
GET /SMProdutosAPI/api/v4/produtos/precos-produtos?modelo.idProduto=11&modelo.nroEmpresa=1&modelo.numeroSegmento=1
```

```json
[{"NumeroEmpresa": 1, "NumeroSegmento": 1, "IdProduto": 11, "IdFamilia": 61,
  "DescCompleta": "PRESTIGIO MORANGO CHOCOLATE 33G", "Embalagem": 1.0, "PrecoVenda": 0.0,
  "PrecoVendaCaixa": 0.0, "QuantidadeCaixa": 30.0, "PrecoPromocao": 0.0, "StatusVenda": "A",
  "CodigoAcessoPrincipal": "7891000364918", "DataUltimaAtualizacao": "2026-11-01T10:19:08"}]
```

- Produto sem preço vem com `PrecoVenda: 0.0` (não `null`, não some da lista).
- Escolha a linha pela `Embalagem` (1.0 = unidade).
- `DataUltimaAtualizacao` muda quando a rotina diária passa por todos os produtos, mesmo sem mudar o preço (produtos 1
  e 11 com o mesmo `2026-11-12T16:36:48`).
- `DescCompleta` pode vir com espaço no fim (família + complemento vazio): compare sem os espaços.
- **Não testado:** o que vem para um produto que não está ativo no segmento pedido.

`precos-embalagens` (mesmos filtros) traz o preço por `CodigoAcesso`, com `DescricaoProduto` e `PrecoVenda`
(**Confirmado**, 03/11/2026).

**Ler todos os preços:** sem `modelo.idProduto`, com `modelo.nroEmpresa`, `modelo.numeroSegmento`,
`modelo._pageNo=N` e `modelo._pageSize=500`. Funciona na prática (usado na sincronização de catálogo, lendo até vir
uma página vazia ou sem item novo). **Não confirmado:** se a primeira página é 0 ou 1 e qual o tamanho máximo de
página. Use uma chave (produto + embalagem + empresa + segmento) para não contar repetidos.

### Como saber se o envio "pegou"

1. **Antes de gravar:** leia `precos-produtos`. Se o preço de venda já é o desejado, não grave.
2. **POST** → 201 com `seqLogPreco` = preço base registrado.
3. **Logo depois:** o `GET precos-produtos` mostra o preço antigo (ou 0,00 em produto novo). Isso é normal: o preço
   base ainda não foi gerado e validado. **Não reenvie**; cada POST cria outro registro.
4. **No dia seguinte** (ou depois da Geração e Validação na tela): o GET deve mostrar o novo preço.
5. Sem resposta (timeout) ou 5xx: não dá para saber pela API se o registro foi criado. Confira pelo GET (e, se
   preciso, na tela de Geração de Preço) antes de tentar de novo.

Escolha desta instalação: o mesmo preço não é reenviado durante 48 horas depois de um envio aceito.

## Tributação no CadastrosEstruturais

No Consinco, os dados fiscais (NCM, CEST, CST de PIS/COFINS/IPI, natureza da receita, IPI conforme NCM) são da
**família**. A tributação de ICMS (`idTributacao`) e a origem da mercadoria (`codOrigemTrib`) são da **divisão** da
família (`familiaDivisao[]`, veja [consinco-cadastros.md](consinco-cadastros.md)).

### GET /api/v1/Tributacao

Lista as tributações (ICMS). Campos: `idTributacao`, `idTributacaoExterno`, `descricao` (até 60), `descAplicacao`,
`status` (A/I), `aceitaPauta`, `tributacaoUf[]` (com `Expand`).

- **Confirmado pelo uso:** lido página por página (`Page`, `PageSize=500`) para mostrar o nome (`descricao`) da tributação da
  divisão. Sem teste registrado no Postman; o `Expand=tributacaoUf` não foi testado.
- Nesta instalação, a tributação 999 = "A DEFINIR" é a usada em cadastro novo (escolha desta instalação).

### CST de PIS e COFINS na família

Os mesmos quatro campos têm **nomes diferentes** conforme a API:

| Significado | SMProdutos (`dadosFamilia` do POST do produto) | CadastrosEstruturais (GET, POST e PATCH da família) |
|---|---|---|
| CST PIS entrada | `cstPISEntrada` | `situacaoNfPis` |
| CST PIS saída | `cstPISSaida` | `situacaoNfPisSai` |
| CST COFINS entrada | `cstCOFINSEntrada` | `situacaoNfCofins` |
| CST COFINS saída | `cstCOFINSSaida` | `situacaoNfCofinsSai` |

- **Confirmado (20/11/2026):** POST do produto pelo SMProdutos com `"cstPISEntrada": "50"`, `"cstPISSaida": "01"`
  (e COFINS iguais) no `dadosFamilia` gravou na família 102 `situacaoNfPis`/`situacaoNfCofins` = "50" e
  `situacaoNfPisSai`/`situacaoNfCofinsSai` = "01".
- São **strings de 2 dígitos, com o zero** ("01", "06").
- O GET também traz `situacaoNfIpi`/`situacaoNfIpiSai` (CST de IPI) e `sitPisCofinsSimples` (vem "N").
- **Só na documentação:** os CSTs no `POST /api/v1/Familia` do CadastrosEstruturais e no PUT da família do
  SMProdutos (`FamiliaPutDTO`, mesmos nomes do POST); a mudança de CST pelo `PATCH /api/v1/Familia`;
  `GET SMProdutosAPI/api/v4/produtos/class-fiscal-prod` (traz `CstPISEntrada`, `CstPISSaida`, … em PascalCase).

### Natureza da receita

Exigida no SPED (EFD-Contribuições) para CST de saída de PIS/COFINS de 02 a 09. No Consinco, cada natureza é um
**item** de uma tabela auxiliar.

**Ler as tabelas** (**Confirmado**, 02/12/2026; as 14 tabelas vêm numa página, `hasNext` = false):

```
GET /CadastrosEstruturaisAPI/api/v1/Tributacao/tabela-pis-cofins?Expand=tabelaAuxiliarPCItens&PageSize=100
```

```json
{"hasNext": false,
 "items": [{"idTabelaAuxiliar": 9, "codigo": "4.3.13",
            "descricao": "Produtos Sujeitos à Alíquota Zero da Contribuição Social (CST 06)",
            "tabelaAuxiliarPCItens": [
              {"idItem": 530, "idTabelaAuxiliar": 9, "codigo": "918",
               "descricao": "Receita decorrente da venda de bebidas frias, ...", "parametro": null,
               "indUtilizaNCM": "S"}]}]}
```

- Filtros: `IdTabelaAuxiliar`, `Codigo` (ex.: "4.3.13"). Sem o `Expand`, não testado (provavelmente sem os itens).
- `idItem` é **único**. O `codigo` do item (3 dígitos, string com zeros: "004") **se repete entre tabelas** ("101"
  está em 8 tabelas). Só o par **CST de saída + código** identifica a natureza.
- A resposta é grande e quase nunca muda: guarde uma cópia por alguns minutos.

**Qual tabela usar, pelo CST de saída** (layout do SPED; a descrição de cada tabela no Consinco diz o mesmo):

| Tabela (`codigo`) | `idTabelaAuxiliar` aqui | CST de saída |
|---|---|---|
| 4.3.10 Monofásica, alíquotas diferenciadas | 6 | 02, 04 |
| 4.3.11 Monofásica, alíquotas por unidade de medida | 7 | 03, 04 |
| 4.3.12 Substituição tributária | 8 | 05 |
| 4.3.13 Alíquota zero | 9 | 06 |
| 4.3.14 Isenção | 10 | 07 |
| 4.3.15 Sem incidência | 11 | 08 |
| 4.3.16 Suspensão | 12 | 09 |
| 4.3.17 Outros produtos com alíquotas diferenciadas | 13 | 02 |

As outras (4.3.5 a 4.3.9 e 4.3.18) não são de natureza da receita. O CST 04 tem duas tabelas, e os códigos 101 a 113
estão nas duas: aí uma pessoa precisa escolher. Os `idTabelaAuxiliar` são desta instalação: procure pelo `codigo`.

**Na família, dois campos** (**Confirmado**, família 281 gravada pela tela, 02/12/2026):

- `codNatRec` = o `codigo` do item **como número** (918; "004" vira 4);
- `seqNatRec` = o `idItem` (530).

A especificação descreve o `seqNatRec` como "Natureza da Receita Saída": na verdade é o `idItem`. Compare códigos
como número (4 = "004").

**Gravar:**

- **Confirmado (02/12/2026):** `PATCH /CadastrosEstruturaisAPI/api/v1/Familia?idFamilia=283` →
  **200**, com a família inteira na resposta (formato um pouco diferente do GET; veja consinco-cadastros.md):

  ```json
  [{"op": "replace", "path": "/codNatRec", "value": 918},
   {"op": "replace", "path": "/seqNatRec", "value": 530}]
  ```

  Mande a natureza num PATCH **só dela**, sem o `atualizNcmIpi`, que é sempre recusado (abaixo). **Não testado** se
  um PATCH com os dois aplica a natureza e recusa só o IPI, ou recusa tudo.
- O SMProdutos **não tem** os campos (nem no POST do produto, nem no PUT da família).
- **Só na documentação:** `codNatRec` e `seqNatRec` no `POST /api/v1/Familia` do CadastrosEstruturais.

**Não testado:** `GET .../Tributacao/tabela-pis-cofins-itens-ncm?CodigoNCM=22030000` (campos `idItem`,
`codigoNCM`, `codigoNCMNumerico`): pode dizer quais naturezas valem para um NCM (os itens têm `indUtilizaNCM`).

### IPI conforme NCM (`atualizNcmIpi`)

Campo da família, `S` ou `N` (famílias antigas, feitas pela tela, podem vir `null`, como a 46).

| Como | Resultado |
|---|---|
| `POST SMProdutosAPI/api/v4/produtos/produto` com família nova | O `dadosFamilia` não tem o campo: a família nasce com **`S`** (famílias 61 e 102). **Confirmado** |
| `POST CadastrosEstruturaisAPI/api/v1/Familia` com `"atualizNcmIpi": "N"` | Grava `N` (família 112, 20/11/2026). **Confirmado** |
| `PATCH CadastrosEstruturaisAPI/api/v1/Familia` com `/atualizNcmIpi` | **Sempre 400.** **Confirmado** nas duas versões |
| Tela do Consinco | Funciona |
| Agendamento da TributacaoAPI | Aceito, ainda não aplicado (abaixo) |

O 400 do PATCH, com qualquer `op`:

- **26.01.37** (17 e 20/11/2026, famílias 16, 17, 61 e 81, e 163 PATCHs em uso até 02/12): mensagem genérica "Erro ao
  atualizar a família. Verifique os logs.".
- **26.07.020** (09/12/2026, família 112):

  ```json
  {"message": "Erro ao atualizar '/api/v1/Familia'", "detailedMessage": "AspNetCoreOnPatchError",
   "details": [{"code": "400",
                "message": "O(s) campo(s) (/atualizNcmIpi) não pode(m) ser atualizado(s)."}]}
  ```

Documentação x realidade: a especificação 26.01 marcava `atualizNcmIpi` (e outros 23 campos do
`AtualizarFamiliaResDto`) como `readOnly`; a 26.07 tirou o `readOnly` de todos, mas o servidor continua recusando. Não
é bug a esperar: pela API, o campo só vai no POST da família do CadastrosEstruturais.

## TributacaoAPI

Especificação "Tributação - API 26.07.020", caminho `/TributacaoAPI`, mesmo token das outras APIs.

| Rota | O que faz (pela especificação) | Certeza |
|---|---|---|
| `POST`/`GET /api/v1/Agendamento/atualiza/dados-fiscais-familia` | Agenda/lista mudança de NCM, CEST, alíquota e CST de IPI, CSTs de PIS/COFINS, `codNatRec`, `atualizNcmIpi` e `codTipi` da família, a partir de uma data | Testado (15/12/2026) |
| `POST`/`GET /api/v1/Agendamento/atualiza/dados-fiscais-familia-divisao` | Agenda/lista mudança da tributação (`nroTributacao`) e das pautas da divisão da família | Só na documentação |
| `POST`/`GET /api/v1/Agendamento/atualiza/dados-tributacao-uf` | Agenda/lista mudança de alíquotas de ICMS/ST/FCP e CSTs por tributação, regime, tipo e UF | Só na documentação |
| `POST /api/v1/CargaTributaria/importacao-ibpt` | Importa a tabela IBPT (carga tributária aproximada). A especificação não descreve o corpo | Só na documentação |
| `POST`/`PATCH`/`GET /api/v1/CFOP/cgo` | CFOP por CGO (código geral de operação), tributação e contribuinte de ICMS | Só na documentação |
| `POST`/`PATCH`/`GET /api/v1/CFOP/cgo/uf` | O mesmo, por UF da empresa e do cliente/fornecedor | Só na documentação |

Os agendamentos só têm **GET e POST**: não há rota para alterar nem cancelar um agendamento.

### Agendamento de dados fiscais da família

Corpo (`descricao` até 35 caracteres, `dtaIniVigencia` e `familias` obrigatórios). Cada família leva `seqFamilia` e
só os campos a mudar: `codNbmsh`, `aliquotaIpi`, `codCest`, `codNatRec`, `atualizNcmIpi`, `situacaoNfPis`,
`situacaoNfCofins`, `situacaoNfPisSai`, `situacaoNfCofinsSai`, `situacaoNfIpi`, `situacaoNfIpiSai`, `codTipi`. O corpo
**não tem `seqNatRec`** (a resposta do GET tem).

Teste real (**Confirmado**, 15/12/2026, família 234):

```
POST /TributacaoAPI/api/v1/Agendamento/atualiza/dados-fiscais-familia
```

```json
{"descricao": "TESTE C5FACIL IPI NCM", "dtaIniVigencia": "2026-12-15T00:00:00",
 "familias": [{"seqFamilia": 234, "atualizNcmIpi": "N"}]}
```

```json
201 Created
{"seqAlteracaoTrib": 1, "descricao": "TESTE C5FACIL IPI NCM", "dtaIniVigencia": "2026-12-15T00:00:00",
 "status": "4", "usuInclusao": "USUARIO", "dtaInclusao": "2026-12-15T15:58:52.2852945-03:00"}
```

`GET .../dados-fiscais-familia?SeqFamilia=234` (filtros: `SeqFamilia`, `DtaIniVigencia`, `CodNbmsh`, `CodCest`,
`Status`, `Page`, `PageSize`) devolveu o agendamento com os campos não enviados em `null`:

```json
{"seqAlteracaoTrib": 1, "status": "4", "familias": [{"seqFamilia": 234, "atualizNcmIpi": "N",
  "codNbmsh": null, "codCest": null, "codNatRec": null, "seqNatRec": null, "situacaoNfPis": null,
  "situacaoNfPisSai": null, "codTipi": null, "usuarioAlteracao": "USUARIO"}]}
```

O que se sabe:

- A especificação diz que o POST responde 200; respondeu **201**.
- Data de vigência no próprio dia (00:00) foi aceita.
- Logo depois, a família continuava igual em tudo (`atualizNcmIpi` = `S`, mesma `dtaHorAlteracao`). Não vale na hora.
- Em 18/12/2026, três dias depois do início da vigência, continuava `S`. O agendamento não foi aplicado.
- O `seqAlteracaoTrib` foi 1: ninguém tinha usado agendamentos nesta instalação antes.

O que **não** se sabe:

- O que significa o `status` "4" (a especificação não diz; nada encontrado na internet).
- Qual rotina aplica os agendamentos, e se ela existe ou está ativa nesta instalação.
- Se, ao aplicar, os campos `null` **mantêm** ou **apagam** os valores da família (NCM, CEST, CSTs, natureza).
- Se dá para cancelar pela tela.

Até haver resposta: não agende em família real, um agendamento por vez, e anote os dados fiscais da família antes,
para corrigir se algo for apagado.

## Armadilhas

1. **201 no preço não é preço de venda.** O POST grava o preço base; o GET continua mostrando o antigo (ou 0,00) até
   a geração e validação. Reenviar só cria outro registro.
2. **Produto novo pode nascer fora do segmento**, e aí o preço dá 400 "não tem vínculo com a empresa/segmento". A API
   não ativa: só a tela. Confira com `embalagens-venda-produtos` (lista vazia = inativo).
3. **Limite real de 100 gravações por minuto** na PrecificacaoAPI, não 500 como diz a documentação.
4. **Nomes de parâmetro mudam entre rotas do SMProdutos:** `modelo.numeroSegmento` (precos-produtos,
   precos-embalagens) x `modelo.segmento` (embalagens-venda-produtos, produtos-empresa); `modelo.nroEmpresa` x
   `modelo.numeroEmpresa` (indice-sugestao-preco-venda).
5. **SMProdutos responde lista pura em PascalCase**; CadastrosEstruturais responde `{hasNext, items}` em camelCase.
6. **`DataUltimaAtualizacao` não indica mudança de preço** nem de segmento.
7. **CST com nome diferente** no SMProdutos (`cstPISSaida`) e no CadastrosEstruturais (`situacaoNfPisSai`); sempre
   string com zero ("01").
8. **Natureza da receita: o código se repete entre tabelas.** Use o CST de saída para achar a tabela, grave
   `codNatRec` = código como número e `seqNatRec` = `idItem`. O CST 04 tem duas tabelas.
9. **`atualizNcmIpi` não muda depois que a família existe** (PATCH 400 em todas as versões testadas). Quem cria
   família pelo SMProdutos fica com `S`. Para nascer com `N`, crie a família pelo `POST /api/v1/Familia` do
   CadastrosEstruturais.
10. **Não misture o `atualizNcmIpi` com outros campos no PATCH:** não se testou se o resto seria aplicado. Mande a
    natureza, por exemplo, num PATCH só dela (esse dá 200).
11. **A especificação mente em detalhes:** `readOnly` removido na 26.07 sem efeito; `seqNatRec` descrito como
    "Natureza da Receita Saída"; 200 documentado e 201 devolvido no agendamento.
12. **Agendamento da TributacaoAPI não se desfaz pela API** e ainda não foi visto sendo aplicado. Não use em
    produção sem descobrir a rotina e o efeito dos campos `null`.
