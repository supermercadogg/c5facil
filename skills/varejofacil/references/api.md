# API do Varejo Fácil (VF)

API REST do ERP Varejo Fácil (Casa Magalhães), usada aqui só para **ler** cadastro de produtos, códigos de barras,
fornecedores, notas de entrada, impostos federais e preços. Base: `https://{host_vf}/api`. A especificação
(Swagger 2.0, "Última Atualização - 26/05/2026", 334 caminhos) fica em `https://{host_vf}/doc/swagger2/swagger.yaml`, a
documentação navegável em `https://{host_vf}/api/v1/docs` e a legenda do FIQL e do `sort` em `/api/v1/docs/legenda`.

Graus de certeza usados neste arquivo:

- **Confirmado** (com a data): visto numa resposta real, no Postman ou no uso da integração.
- **Só na documentação**: está no Swagger, mas nunca foi chamado.
- **Não testado**: suposição ou tratamento defensivo, sem prova.

## Rotas

Todas são `GET`, relativas a `https://{host_vf}/api`.

| Rota | Para quê | Certeza |
|---|---|---|
| `POST /auth` | Login com usuário e senha (devolve o token) | Só na documentação (o conector implementa; a instalação usa chave de API) |
| `/v1/produto/produtos/{id}` | Produto pelo id (aceita o id com zeros na frente) | Confirmado (03/11/2026; zeros em 24/11/2026) |
| `/v1/produto/produtos?q=...` | Busca de produtos com FIQL | Confirmado (03/11/2026) |
| `/v1/produto/produtos/consulta/{id}` | Produto "por Id ou EAN" (traz `familiaId`, `tributacaoId`) | Confirmado pelo id (03/11/2026); pelo EAN, só na documentação |
| `/v1/produto/produtos/{id}/codigos-auxiliares` | Códigos de barras e códigos literais do produto | Confirmado (03/11/2026) |
| `/v1/produto/codigos-auxiliares?q=id==...` | De qual produto é um código (busca global) | Confirmado (23/11/2026) |
| `/v1/produto/produtos/{id}/fornecedores` | Fornecedores do produto, com a referência (código no fornecedor) | Confirmado (03/11/2026) |
| `/v1/pessoa/fornecedores/{id}` | Cadastro do fornecedor (CNPJ, IE, endereço) | Confirmado (04/11/2026) |
| `/v1/compra/notas-fiscais?q=itens.produtoId=={id};tipoDeOperacao==ENTRADA` | Notas de entrada que têm o produto | Confirmado (30/11/2026) |
| `/v1/fiscal/impostos-federais/{id}` | PIS/COFINS: CSTs e alíquotas por tabela e regime | Confirmado (20/11/2026) |
| `/v1/fiscal/natureza-impostos-federais` | Lista de naturezas da receita (EFD-Contribuições) | Confirmado (02/12/2026) |
| `/v1/produto/precos?q=produtoId==X;lojaId==Y` | Preço de venda do produto numa loja | Confirmado (04/11/2026) |
| `/v1/produto/familias/{id}` | Família do VF (agrupamento de produtos parecidos) | Confirmado (03/11/2026) |
| `/v1/produto/secoes/{s}/grupos/{g}/subgrupos` | Árvore mercadológica (seção › grupo › subgrupo) | Confirmado (03/11/2026) |
| `/v1/produto/produtos/{id}/precos`, `/{id}/custos` | Preços e custos do produto | Só na documentação |
| `GET /auth/refresh`, `GET /auth/logout` | Renovar e inativar o token do login | Só na documentação |

O Swagger também tem `POST`, `PUT` e `DELETE` em quase todos os recursos, `POST /v1/batch` (alteração em lote) e
`POST /v1/compra/notas-fiscais/importa` (importa XML de nota). Nenhum foi usado: nesta instalação o VF é fonte somente
leitura, e o conector barra qualquer método que não seja `GET`, exceto o `POST /auth`. É escolha desta instalação, não
limitação da API.

## Autenticação

Há dois jeitos; os dois funcionam no conector.

**Chave de API (em uso nesta instalação, Confirmado):** header `x-api-key: {chave}` em toda requisição. A chave é
mandada como está, sem login; a API não tem rota de renovação para ela. O Swagger **não documenta** esse header (não há
`securityDefinitions`), mas é o que a integração usa desde novembro de 2026.

**Login (Só na documentação):**

```http
POST https://{host_vf}/api/auth
Content-Type: application/json

{"username": "...", "password": "..."}
```

- O Swagger não descreve a resposta. O conector aceita o token em `accessToken`, `access_token` ou `token`, e manda
  depois `Authorization: {token}` **sem** o prefixo `Bearer` (Não testado contra o VF real).
- `GET /auth/refresh` recebe o `refreshToken` no header `Authorization`; `GET /auth/logout` recebe o `accessToken`.
- Tempo de validade: não documentado. Tratamento recomendado: no 401, fazer o login de novo e repetir a leitura uma
  vez (é o que o conector faz).

Erro de autenticação: 401 "Não autorizado" (pelo Swagger; não há resposta guardada).

## Linguagem de consulta (FIQL), paginação e ordenação

Rotas de lista aceitam `q` (filtro FIQL), `sort`, `start` e `count`. **Não existe `Expand`** nem seleção de campos:
o recurso vem inteiro, e os relacionados vêm só como ids (ex.: `itensImpostosFederais: [{"id": "03"}]`).

### Filtro `q`

| Forma | Exemplo | Resultado |
|---|---|---|
| Igualdade `==` | `q=id==07891000364918` | Confirmado (23/11/2026) |
| E lógico `;` | `q=produtoId==7681;lojaId==1` | Confirmado (04/11/2026) |
| Curinga `*` dentro do `==` | `q=descricao==*PRESTIGIO*` (22 produtos) | Confirmado (03/11/2026) |
| Campo de lista aninhada | `q=itens.produtoId==298520;tipoDeOperacao==ENTRADA` | Confirmado (30/11/2026) |
| Enum | `q=tipo==LITERAL` | Confirmado (23/11/2026) |
| `=like=` | `q=descricao=like=*PRESTIGIO*` | **200 com lista vazia**, sem erro (03/11/2026) |
| Um `=` só | `q=id=7681` | 400 `{"message": "operador de comparação esperado", "traceId": "..."}` (23/11/2026) |
| OU `,`, `!=`, `=gt=`, aspas | | Não testado |

Valores com caracteres fora de `[0-9A-Za-z.-]` (espaço, `/`, acento) não foram testados sem aspas; o conector nem
manda (devolve "não achado"). Diferença de maiúsculas no curinga: não testado.

### Paginação

```json
{"start": 0, "count": 1, "total": 1, "items": [ ... ]}
```

- `start` (posição do primeiro, base 0) e `count` (quantos). Na resposta, `count` é **quantos vieram**, e `total` é
  o total do filtro. Confirmado.
- `count=500` devolveu 474 itens numa página só (naturezas, 02/12/2026). Valor máximo aceito: não testado.
  Sem `count`: o padrão não foi medido.
- Para ler tudo: some `len(items)` ao `start` e pare quando `items` vier vazio ou `start >= total`.
- Sub-recursos do produto (`/codigos-auxiliares`, `/fornecedores`) também vêm nesse envelope paginado.

### Ordenação `sort`

Documentado em todas as listas, com a sintaxe na página da legenda (não guardada). **Não testado.** Por isso, para
achar a nota mais recente, leia todas as notas do produto e ordene no cliente (um produto chegou a 159 notas).
Tentativa sugerida e pendente: `sort=-dataOperacao`.

### Formato

O Swagger declara `application/json` e `application/xml`; use `Accept: application/json` (é o padrão observado).
Datas e horas em UTC com deslocamento (`"2022-10-20T18:29:32.257+00:00"`): a meia-noite no Brasil (UTC−3) aparece
como `T03:00:00.000+00:00`. Números decimais vêm com casas fixas (`30.000`, `2.59`).

## Produto

`GET /v1/produto/produtos/7681` (Confirmado, 03/11/2026; resposta cortada):

```json
{
  "id": 7681, "secaoId": 19, "grupoId": 1, "subgrupoId": 1,
  "ncmId": "18063110", "cest": 1700200,
  "descricao": "PRESTIGIO MORANGO/CHOCOLATE 33G", "descricaoReduzida": "PRESTIGIO MORANGO/CH",
  "tabelaA": "NACIONAL", "enviaBalanca": false, "foraDeLinha": "N",
  "unidadeDeCompra": "CX", "unidadeDeVenda": "UN",
  "itensEmbalagem": 30.000, "itensEmbalagemVenda": 1.00,
  "dataInclusao": "2022-10-20T18:29:32.257+00:00", "dataAlteracao": "2026-06-02T13:53:38.482+00:00",
  "generoId": 18, "situacaoFiscalId": 9, "situacaoFiscalSaidaId": 133,
  "regimesDoProduto": [{"lojaId": 1, "regimeEstadualId": 3}],
  "itensImpostosFederais": [{"id": "03"}, {"id": "16"}],
  "altura": "", "largura": "", "comprimento": "", "textoDaReceita": " ",
  "bloqueadoCompra": false
}
```

| Campo | Significado | Observação |
|---|---|---|
| `id` | Id do produto (inteiro) | A rota aceita `00000000029554` e devolve `"id": 29554` (Confirmado, 24/11/2026) |
| `descricao` / `descricaoReduzida` | Descrição completa e a reduzida | A reduzida veio com até 20 caracteres nos exemplos; o Swagger não diz o limite |
| `ncmId` | NCM, **texto** de 8 dígitos | `nomeclaturaMercosulId` repete o NCM; `nomeclaturaMercosulExcecaoId` é a exceção ("00") |
| `cest` | CEST, **inteiro** | Perde o zero da frente: CEST `0301300` vem `301300` (produto 28043) |
| `unidadeDeVenda` / `unidadeDeCompra` | Siglas (UN, KG, CX, FD) | |
| `itensEmbalagem` | Quantas unidades de venda há na unidade de compra | 30 = caixa com 30 |
| `enviaBalanca` | Vai para a balança | Pesável também se `unidadeDeVenda` = KG |
| `foraDeLinha` | `"N"` / `"S"` (texto, não booleano) | |
| `tabelaA` | Origem da mercadoria, como enum (`NACIONAL`, `IMPORTACAO_DIRETA`, ...) | Não é o dígito 0–8 do CST; converta se precisar |
| `naturezaDeImpostoFederalId` | **Código** da natureza da receita (ex.: 918), não um id | 0 = não tem. Ausente em algumas respostas (veja Armadilhas) |
| `itensImpostosFederais[].id` | Ids (texto, com zero: `"03"`) dos impostos federais | Leia cada um em `/v1/fiscal/impostos-federais/{id}` |
| `secaoId`, `grupoId`, `subgrupoId` | Árvore mercadológica | `subgrupoId` pode faltar (produto 122) |
| `familiaId` | Família do VF (somente leitura) | Veio no `/consulta/{id}`; não veio no `/produtos/7681` |
| `regimesDoProduto` | Regime estadual (ICMS) por loja | |

O produto **não traz** fornecedor nem marca, embora o Swagger liste `fornecedorId` (Confirmado, 03/11/2026). O VF não
tem cadastro de marca usado pela loja: a marca, quando existe, está só no texto da descrição.

`GET /v1/produto/produtos/consulta/{id}` devolve o mesmo recurso com mais campos (`familiaId`, `tributacaoId: "F00"`,
`pesoBruto`, `custoMedio`, `codigosBeneficioFiscal`...). Confirmado só com o id 298520.

## Códigos auxiliares (códigos de barras)

Do produto: `GET /v1/produto/produtos/7681/codigos-auxiliares`. Busca global: `GET /v1/produto/codigos-auxiliares?q=id==07891000364918`
(Confirmado, 23/11/2026):

```json
{"start": 0, "count": 1, "total": 1,
 "items": [{"id": "07891000364918", "tipo": "EAN", "fator": 1.000, "eanTributado": true, "produtoId": 7681}]}
```

- `id` é o próprio código (texto). `tipo`: `EAN` ou `LITERAL` (os dois únicos do enum).
- `fator`: quantas unidades o código representa. 1 = unidade; maior que 1 = código de caixa/fardo.
- `eanTributado`: se é o EAN tributável (vai no `cEANTrib`). Os LITERAL vêm com `false`.
- **Códigos numéricos vêm com zeros à esquerda até 14 dígitos**: EAN-13 `7891000364918` vem `07891000364918`;
  LITERAL `43569` vem `00000000043569` (Confirmado, 23/11/2026; 36 LITERAL na base). A busca com `==` é exata: procure
  o código como digitado **e** completado com zeros até 14 (`codigo.zfill(14)`), e junte os resultados. EAN-8 e
  UPC-12 provavelmente seguem a mesma regra (não testado).
- Para gravar em outro sistema, o EAN-13 é o de 14 sem o primeiro zero. Um LITERAL tem zeros que não são parte do
  código; o que o PDV espera não foi testado.
- O id do produto **não** é código auxiliar: produto sem código de barras tem a lista vazia.

## Fornecedores do produto e cadastro do fornecedor

`GET /v1/produto/produtos/7681/fornecedores` (Confirmado, 03/11/2026):

```json
{"start": 0, "count": 1, "total": 1,
 "items": [{"id": 71363, "fornecedorId": 246, "produtoId": 7681, "referencia": "12520233",
            "unidade": "CX", "quantidade": 30.000, "nivel": "PRINCIPAL"}]}
```

- `nivel`: `PRINCIPAL` ou `SECUNDARIO`. Não há garantia de ordem: ordene o principal primeiro no cliente.
- `referencia` é o **código do produto no fornecedor**, o mesmo que vem no `cProd` do XML da NF-e dele. Em 55 itens
  (30/11/2026): 36 iguais, 14 iguais só sem os zeros da frente, 5 diferentes.
- `unidade` e `quantidade` dizem a embalagem daquela referência. O mesmo fornecedor pode aparecer mais de uma vez,
  com referências de embalagens diferentes; escolha a de `quantidade` igual ao `itensEmbalagem` do produto (tratado
  pelo conector; não há resposta guardada com esse caso).
- Em 25 produtos (30/11/2026), 21 tinham um fornecedor, 3 tinham dois e 1 tinha cinco.

`GET /v1/pessoa/fornecedores/246` (Confirmado, 04/11/2026; cortado, documentos zerados):

```json
{
  "id": 246, "pessoaId": 2473, "tipoDePessoa": "JURIDICA", "tipoDeFornecedor": "DISTRIBUIDORA",
  "numeroDoDocumento": "00000000000000", "numeroDeIdentificacao": "000000000",
  "tipoContribuinte": "CONTRIBUINTE", "produtorRural": false,
  "nome": "RAZAO SOCIAL DO FORNECEDOR", "fantasia": "NOME FANTASIA",
  "endereco": {"codigoIbge": 2301000, "municipio": "AQUIRAZ", "cep": "61700000", "uf": "CE",
               "logradouro": "ROD BR 116 KM 23", "numero": "S/N", "bairro": "CAMARA",
               "tipoDeEndereco": "PRINCIPAL", "codigoDoPais": 1058},
  "criadoEm": "2021-05-18T17:04:19.660+00:00"
}
```

- `numeroDoDocumento` = CNPJ ou CPF, só dígitos. `numeroDeIdentificacao` = **inscrição estadual** (o nome engana).
- `tipoDePessoa`: `JURIDICA` ou `FISICA`.
- O logradouro vem num campo só ("ROD BR 116 KM 23"), sem o tipo separado; `numero` pode ser texto ("S/N").
- O id do fornecedor (`246`) é diferente do id da pessoa (`pessoaId`).

## Notas fiscais de entrada

`GET /v1/compra/notas-fiscais?q=itens.produtoId=={id};tipoDeOperacao==ENTRADA&start=0&count=500` (Confirmado,
30/11/2026). Devolve as notas que têm o produto, **cada uma com todos os itens**, não só o do produto. Não há resposta
real guardada; o formato abaixo é o que a integração lê (documentos e chave zerados):

```json
{
  "id": 123, "chaveDaNfe": "00000000000000000000000000000000000000000000",
  "numeroNota": "1234561", "serie": "7",
  "dataEmissao": "2026-11-11", "dataOperacao": "2026-11-12T03:00:00.000+00:00",
  "situacao": "EFETIVADA", "tipoDeOperacao": "ENTRADA", "tipoDeDocumentoFiscal": "NFE",
  "fornecedorId": 10, "descricaoDaPessoa": "RAZAO SOCIAL", "documentoDaPessoa": "00000000000000",
  "itens": [
    {"produtoId": 401401, "sequencial": 3, "produtoDescricao": "DEL VAL FRU CAJ 450M",
     "quantidade": 12.0, "unidadeDeMedida": "UN", "quantidadeDeItensNaUnidade": 1.0}
  ]
}
```

| Campo | Significado | Certeza |
|---|---|---|
| `chaveDaNfe` | Chave de 44 dígitos; vazia em nota não eletrônica | Confirmado (30/11/2026). Extraia só os dígitos e exija 44 |
| `itens[].sequencial` | Número do item na nota = `det/@nItem` do XML | Confirmado (30/11/2026: 61 itens, nenhum apontou outro item) |
| `dataOperacao` | Data da entrada; `null` em nota pendente de entrega | Confirmado no uso |
| `situacao` | `EFETIVADA`, `PENDENTE_ENTREGA`, `CANCELADA`, ... (20 valores no Swagger) | Só `EFETIVADA` confirmado |
| `fornecedorId` | Id do fornecedor (o mesmo de `/fornecedores`) | Confirmado |
| `descricaoDaPessoa`, `documentoDaPessoa`, `itens[].produtoDescricao` | Nome e CNPJ do emitente; descrição do item | Vêm na resposta real, mas **não estão no Swagger** |

- O VF **não** guarda o EAN do item da nota nem entrega o XML: para `cEAN`, `cProd`, `xProd` da nota, é preciso o XML
  (veja `nfe-xml.md`).
- Existe `tipoDeOperacao` `SAIDA` também; filtre sempre `ENTRADA` para compras.

## Impostos federais (PIS e COFINS)

O produto só traz os ids (`itensImpostosFederais`). `GET /v1/fiscal/impostos-federais/16` (Confirmado, 20/11/2026):

```json
{
  "id": "16", "descricao": "PIS NORMAL", "tipoImposto": "PIS", "retencao": 0.0000, "observacao": "0",
  "impostoFederalGeral": {"id": 12, "cstEntrada": "50", "cstSaida": "01",
                          "aliquotaEntrada": 1.6500, "aliquotaSaida": 1.6500},
  "impostoFederalAtacado": {"id": 12}, "impostoFederalVarejo": {"id": 12}, "impostoFederalSimples": {"id": 12}
}
```

- `tipoImposto`: `PIS`, `COFINS`, `IRPJ`, `CSLL`, `OUTROS`. Um produto tem normalmente um PIS e um COFINS.
- Quatro **tabelas**: `impostoFederalGeral`, `...Atacado`, `...Varejo`, `...Simples`. Nesta base só a Geral vem
  preenchida; as outras trazem só o `id`.
- Três **regimes** dentro de cada tabela (pelo Swagger): normal (`cstEntrada`, `cstSaida`), presumido
  (`cstEntradaPresumido`, `cstSaidaPresumido`) e simples (`cstEntradaSimples`, `cstSaidaSimples`), com as alíquotas
  correspondentes. Só o normal foi visto preenchido.
- CSTs vêm como texto de 2 dígitos ("01", "50"). O `id` de dentro da tabela (12) **não** é o id do imposto ("16").
- O id do imposto é texto com zero ("03"); a rota aceita assim.

### Natureza da receita

`GET /v1/fiscal/natureza-impostos-federais?count=500` (Confirmado, 02/12/2026; 474 itens):

```json
{"id": 7010, "codigo": 918, "naturezaCST": 6, "codigoDaFortes": 1793,
 "descricao": "Receita decorrente da venda de bebidas frias, ..."}
```

- `naturezaDeImpostoFederalId` do produto é o **`codigo`** (918), não o `id` (7010). Não existe id 918.
- O `codigo` se repete entre CSTs (415 e 4 aparecem com `naturezaCST` 2 e 4): o par código + CST de saída do PIS ou
  COFINS é que identifica a natureza.
- `naturezaCST` e `codigo` são inteiros: o VF tem `4` onde a tabela da EFD tem `"004"`. Compare como número.
- No CST 4, o VF junta numa lista só códigos que a EFD separa em duas tabelas (4.3.10 e 4.3.11).

## Preço de venda

`GET /v1/produto/precos?q=produtoId==7681;lojaId==1` (Confirmado, 04/11/2026; cortado):

```json
{"start": 0, "count": 1, "total": 1,
 "items": [{"id": 75504, "lojaId": 1, "produtoId": 7681,
            "precoVenda1": 2.59, "precoOferta1": 0.00, "margemPreco1": 0.00,
            "dataUltimoReajustePreco1": "2023-04-10T12:27:34.284+00:00",
            "precoVenda2": 0.00, "quantidadeMinimaPreco2": 0.000,
            "precoVenda3": 0.00, "quantidadeMinimaPreco3": 0.000,
            "custoProduto": 1.58, "precoMedioDeReposicao": 1.43, "origem": "REAJUSTE_INDIVIDUAL"}]}
```

- Uma linha por produto e loja. O preço é por **loja** (`lojaId`); esta instalação lê a loja 1 (parâmetro).
- `precoVenda1` é o preço normal. `precoOferta1` é a oferta (0.00 = sem oferta). `precoVenda2`/`3` com
  `quantidadeMinimaPreco2`/`3` são preços por quantidade (atacarejo); 0.00 = não usa.
- Produto sem linha de preço na loja: lista vazia (tratado como "sem preço"; não há resposta guardada).
- `q=lojaId==1` sozinho lista os preços de todos os produtos da loja, paginado (não usado na prática).

## Família, seção, grupo e subgrupo

- `GET /v1/produto/familias/78` → `{"id": 78, "descricao": "SAZON LEV 37,5G", "utilizaPrecoPorQuantidade": false,
  "produtosIds": [298520, 298537]}` (Confirmado, 03/11/2026). Família no VF é opcional e só agrupa produtos
  parecidos (sabores, tamanhos); não corresponde à família de outros ERPs, que costuma carregar NCM e tributação.
- `GET /v1/produto/secoes/19/grupos/1/subgrupos` (Confirmado, 03/11/2026):
  `[{"id": 1, "subgrupoId": 10091, "descricao": "CHOCOLATE", "secaoId": 19, "grupoId": 1}, {"id": 2, "subgrupoId": 10418, ...}]`.
  O `subgrupoId` do produto 7681 é `1`, ou seja, aponta para o **`id`** do subgrupo dentro do grupo (1 = CHOCOLATE),
  e não para o campo `subgrupoId` (10091) do subgrupo. Visto num exemplo só.

## Erros e limites

| Situação | Resposta | Certeza |
|---|---|---|
| Filtro mal formado | 400 `{"message": "...", "traceId": "..."}` | Confirmado (23/11/2026) |
| Operador desconhecido (`=like=`) | 200 com lista vazia | Confirmado (03/11/2026) |
| Recurso que não existe | 404 | Só na documentação (o conector trata como "não achado") |
| Chave ou token inválido | 401 | Só na documentação |
| Excesso de requisições | 429 (o conector espera o `Retry-After` e repete) | Não observado; o Swagger não fala de limite |

O conector limita a 4 consultas simultâneas ao VF e repete só leituras (queda de rede, 5xx, 429).

## Armadilhas

1. **Id com zeros na frente.** O relatório do VF mostra o id do produto com 14 dígitos (`00000000029554`), e a rota
   `/produtos/{id}` aceita assim, mas devolve `"id": 29554`. Use sempre o `id` da resposta como chave; um id gravado com
   zeros em outro sistema não casa com o que a API devolve depois (aconteceu em 24/11/2026).
2. **Códigos auxiliares com até 14 dígitos.** EAN-13 e LITERAL vêm completados com zeros à esquerda. A busca
   `q=id==` é exata: procure com e sem os zeros. Para comparar com outros sistemas ou com o XML, compare sem os zeros
   da frente.
3. **Código de mais de um produto.** A busca global pode devolver mais de um `produtoId` (ou um para a forma digitada
   e outro para a forma com zeros). Não escolha um sozinho. Não foi visto na prática, mas a API não impede.
4. **`=like=` não dá erro.** Devolve lista vazia; parece "não achado". Use `==*texto*`.
5. **`==` é obrigatório.** `q=id=7681` dá 400.
6. **Nomes enganosos.** `naturezaDeImpostoFederalId` é o código da natureza, não um id. `numeroDeIdentificacao` é a
   inscrição estadual. `ncmId` é o próprio NCM. `referencia` (no fornecedor do produto) é o código do produto no
   fornecedor. `itensEmbalagem` é a quantidade da embalagem de compra.
7. **Tipos inconsistentes.** `ncmId` é texto, `cest` é inteiro (perde o zero da frente: compare sem zeros ou
   complete até 7 dígitos), id do imposto federal é texto com zero ("03"), `naturezaCST` é inteiro (6, não "06"),
   `foraDeLinha` é "N"/"S" e não booleano.
8. **Campos que somem.** Campo sem valor às vezes nem vem: `naturezaDeImpostoFederalId` não veio no produto 7681
   (03/11/2026) e veio `0` ou `918` em outros; `subgrupoId` não veio no produto 122; `familiaId` só veio na rota
   `/consulta/{id}`. Trate ausência e `0` como "não tem". Texto "vazio" pode vir como `""` ou `" "`
   (`textoDaReceita`), e com espaços no fim (`"validade": "6  "`): sempre `strip()`.
9. **Swagger incompleto e generoso.** O Swagger lista `fornecedorId` no produto (não vem), não lista
   `descricaoDaPessoa`/`documentoDaPessoa` na nota (vêm), não documenta o header `x-api-key` (funciona) nem o formato
   da resposta do `/auth`.
10. **Família do VF não é família fiscal.** Não use a família do VF como família de outro ERP: ela é opcional e só
    junta produtos parecidos.
11. **`tabelaA` é enum de texto.** `NACIONAL` etc., não o dígito da origem do CST.
12. **Ordenação.** `sort` não foi testado; leia todas as páginas e ordene no cliente. A nota mais recente vem de
    `dataOperacao` (entrada) ou `dataEmissao`; notas pendentes de entrega têm `dataOperacao` nula.
13. **A nota traz todos os itens.** O filtro `itens.produtoId==` escolhe a nota, não o item: procure o item do
    produto dentro de `itens`.
14. **Datas em UTC.** `2026-11-12T03:00:00.000+00:00` é meia-noite de 12/11 no horário de Brasília; cortar em 10
    caracteres funciona para essas, mas converta o fuso antes se a hora importar.
15. **Escrita.** A API tem rotas de escrita para quase tudo. Se o VF é só fonte, barre no cliente HTTP tudo que não
    for `GET` (exceto o login), em vez de confiar em disciplina.
