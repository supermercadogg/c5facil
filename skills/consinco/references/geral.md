# Consinco (TOTVS): regras gerais das APIs

O que vale para todas as APIs REST do Consinco: login, hosts, leitura paginada, erros, limites e segurança das
escritas. Família/produto/códigos, preço/tributação e o Varejo Fácil estão em outros arquivos desta pasta. Testes numa
instalação em nuvem (TOTVS Cloud): Consinco 26.01.37 até 09/12/2026, 26.07.020 desde então.

Certeza: **Confirmado** = visto em resposta real (Postman ou auditoria de uso), com data quando se sabe; **Só na
documentação** = está na especificação, ninguém testou; **Não testado** = suposição do cliente.

## 1. Hosts e APIs

Todas as APIs ficam no mesmo host e na porta 8343, cada uma num caminho próprio. O login fica na raiz.

| API | Raiz | Versão das rotas | Para que serve |
|---|---|---|---|
| Authentication | `https://{host_consinco}:8343` | `/api/v1/auth/...` | Login (token Bearer), refresh, permissões. |
| CadastrosEstruturaisAPI | `https://{host_consinco}:8343/CadastrosEstruturaisAPI` | `/api/v1/...` | Cadastro "peça por peça": Familia (e embalagem, divisão, fornecedor, categoria, lista de venda), Produto, produto-codigo, Fornecedor, Pessoa, Marca, Ncm, Tributacao, Categoria, Segmento, Divisao. Leitura paginada, POST por parte, PATCH (JSON Patch). |
| SMProdutosAPI | `https://{host_consinco}:8343/SMProdutosAPI` | `/api/v4/...` | Produto completo num POST só (família nova ou existente + códigos), leitura de preços praticados, produto por empresa/segmento. |
| PrecificacaoAPI | `https://{host_consinco}:8343/PrecificacaoAPI` | `/api/v1/Preco/...` | Inclusão de preço base (`inclusao-preco-simples`, `inclusao-preco-completa`). Só POST. |
| TributacaoAPI | `https://{host_consinco}:8343/TributacaoAPI` | `/api/v1/...` | Tributação, regimes e agendamento de alterações fiscais da família. |

- **Confirmado**: o mesmo token do login vale nas quatro APIs (Postman, 01/11 a 15/12/2026).
- A especificação do CadastrosEstruturais declara a raiz como `.../CadastrosEstruturaisApi` (com "Api"). O que foi usado e
  funciona é `CadastrosEstruturaisAPI`. Se o caminho diferencia maiúsculas: **Não testado**.
- Especificações: CadastrosEstruturais, Precificação e Tributação em OpenAPI 3; SMProdutos e Authentication em
  Swagger 2.0. Isso explica as diferenças de formato abaixo.

## 2. Autenticação

### Login

`POST https://{host_consinco}:8343/api/v1/auth/login`

```json
{"company": "1", "username": "USUARIO", "password": "..."}
```

- `company` é o número da empresa, **como texto**. É o único campo obrigatório na especificação.
- Resposta 200 (**Confirmado**, 29/10/2026; cortada):

```json
{
  "access_token": "...", "token_type": "bearer", "expires_in": 14399, "refresh_token": "...",
  "username": "USUARIO", "id": "51", "company": "1", "permissionRole": "Administrator",
  ".issued": "Thu, 29 Oct 2026 05:51:05 GMT", ".expires": "Thu, 29 Oct 2026 09:51:05 GMT"
}
```

- **Documentação × realidade**: a especificação descreve os campos como `<accessToken>k__BackingField`,
  `<expiresIn>k__BackingField` etc. (nome interno de propriedade .NET vazado no Swagger). A resposta real usa
  `access_token`, `expires_in`, `username`. Um cliente robusto aceita os dois (tira `<`, `>` e `k__BackingField` e
  compara sem caixa).
- `expires_in` ≈ 14400 s (**4 horas**, **Confirmado**). `.issued`/`.expires` vêm em GMT, formato RFC 1123.
- `username` é o código do usuário no Consinco. É ele que aparece em `usuarioInclusao`/`usuarioAlteracao` dos registros
  gravados com esse token (**Confirmado**): toda escrita fica no nome de quem fez o login. Use para auditoria.
- Usuário ou senha errados: a especificação documenta 400. O código de status real não foi registrado; trate 400, 401
  e 403 como "credencial recusada" (**Não testado**).

### Uso do token

Header em todas as chamadas, em todas as APIs:

```
Authorization: Bearer {access_token}
```

- O Swagger do SMProdutos não declara segurança, mas o token sempre foi mandado (sem ele: **Não testado**).

### Sessão expirada

- O token vale pelo `expires_in`. O cliente guarda a hora de expiração e considera vencido um pouco antes (1 minuto de
  folga) para não mandar escrita com token que vence no meio do caminho.
- Token vencido ou inválido: o cliente supõe **401** (**Não testado** com token vencido de verdade; 401 está documentado
  em todas as rotas do SMProdutos). Reação: pedir novo login. Numa escrita que voltou 401, nada foi gravado.
- `POST /api/v1/auth/refresh-token` (`{"refresh_token", "grant_type"}`) existe na especificação. **Não testado**: o
  cliente desta instalação faz novo login em vez de renovar.
- **Só na documentação**: `GET /api/v1/auth/permissions/{applicationCode}` (`canList`, `canInsert`, `canUpdate`,
  `canDelete` do usuário), `POST /api/v1/auth/corp/login`, `GET /api/v1/health`.

## 3. Leitura: formato das respostas

### CadastrosEstruturais e TributacaoAPI (camelCase, envelope paginado)

```json
{"hasNext": false, "items": [ { "idMarca": 1, "nomeMarca": "SEM MARCA", "status": "A", "_expandables": [] } ]}
```

- Toda lista vem em `{hasNext, items}`, **inclusive a consulta de um registro só**. Não há rota `GET /Familia/{id}`:
  usa-se o filtro `?IdFamilia=N`, e o registro é `items[0]` (**Confirmado**).
- Nada achado = **200 com `items: []`** (**Confirmado**: `GET /Ncm?CodNcm=16023230`, 21/11/2026; agendamentos da
  TributacaoAPI, 15/12/2026). Não é 404.

### SMProdutosAPI (PascalCase, lista pura)

```json
[{"NumeroEmpresa": 1, "IdProduto": 11, "IdFamilia": 61, "Embalagem": 1.0, "PrecoVenda": 0.0,
  "DataUltimaAtualizacao": "2026-11-01T10:19:08"}]
```

- Lista JSON pura, sem `hasNext` (**Confirmado**, `precos-produtos`, `produtos-empresa`, 03 e 30/11/2026).
- Filtros com prefixo `modelo.`: `?modelo.idProduto=11&modelo.nroEmpresa=1&modelo.numeroSegmento=1`.
- Nada achado = **200 com `[]`** (**Confirmado**, `produtos-empresa` do produto 113, 26/11/2026). A especificação
  documenta 404 em quase todas as rotas; não foi visto.

### PrecificacaoAPI

Recebe e devolve **lista** (um item por linha enviada): `[{"seqLogPreco": 1, "expandables": []}]` (**Confirmado**,
03/11/2026). Note `expandables` sem o sublinhado.

### Dica para cliente genérico

Extraia os itens aceitando lista pura, `items`, `Items` ou `data`. Compare nomes de campo sem diferença de maiúscula:
o mesmo campo muda de caixa entre rotas (POST `idFamiliaImportacaoERP`, GET `idFamiliaImportacaoErp`; SMProdutos
`IdProduto`, CadastrosEstruturais `idProduto`; no POST do SMProdutos os códigos vão como `TipoCodigo`, `CodigoAcesso`).

O mesmo id muda de nome entre APIs: `idProduto`/`idFamilia` (CadastrosEstruturais) = `seqProduto`/`seqFamilia`
(SMProdutos, Precificação, Tributação) = `IdProduto`/`IdFamilia` (respostas do SMProdutos).

## 4. Leitura: paginação, filtros, Expand

### Paginação

| API | Página | Tamanho | Fim |
|---|---|---|---|
| CadastrosEstruturais, Tributação | `Page` (1 = primeira) | `PageSize` | `hasNext: false` |
| SMProdutos | `modelo._pageNo` | `modelo._pageSize` | página vazia (não há `hasNext`) |

- Sem `Page`/`PageSize`, vem só a primeira página: `GET /Familia` sem parâmetros voltou `hasNext: true` (**Confirmado**).
  Quem quer "tudo" precisa paginar.
- `PageSize=500` funciona nas listas do CadastrosEstruturais (Familia, Produto, produto-codigo, Fornecedor, Marca,
  Tributacao) e `PageSize=100` trouxe as 14 tabelas de PIS/COFINS numa página. **Confirmado pelo uso**: a cópia do
  catálogo é lida assim desde 30/11/2026, sem teste isolado no Postman.
- **Não testado**: tamanho máximo da página; se a primeira página do SMProdutos é 1 ou 0; tamanho padrão.

- **A ordem não é garantida entre as páginas.** Em 22 e 23/12/2026, a leitura de cerca de mil famílias (`GET /Familia`
  com `Expand`, `PageSize=500`) deixou de fora duas que existem (o produto delas veio, e a tela do Consinco as mostra), e
  a lista não veio em ordem de id. **Confirmado pelo uso**; que o motivo é a troca de ordem, com um item repetido no
  lugar do que faltou, é a explicação provável, não conferida no Postman.

**Como ler tudo** (algoritmo usado, seguro contra API que ignora o número da página e contra item que troca de página):

```
pagina = 1; vistos = {}; total = 0
repita:
    r = GET url?{filtros}&Page={pagina}&PageSize=500          # SMProdutos: modelo._pageNo / modelo._pageSize
    lote = r.items (ou a lista pura)
    pare se: lote vazio, ou com os mesmos itens da página anterior
    junte o lote em vistos (pela chave); total += tamanho do lote, contando os repetidos
    pare se: r.hasNext == false
    pare com erro se passar de um limite de páginas (ex.: 2000)
    pagina += 1
se vistos tem menos itens que total: faltou item. Repita tudo com outro PageSize (ex.: 437, 389, 331), juntando em
    vistos, até completar
```

A chave de cada item: o id (`idFamilia`, `idProduto`...). Em `produto-codigo` não há id único: use a combinação
`idProduto + codigoAcesso + tipoCodigo + qtdPorEmbalagem + cgcFornecedor`. Faça as páginas em sequência, não em
paralelo (limite de requisições, seção 6).

### Filtros

- O nome do filtro não diferencia maiúsculas: `?IdFamilia=46` e `?idFamilia=234` funcionaram (**Confirmado**, 09 e
  15/12/2026).
- Filtros exatos confirmados: `Ncm?CodNcm=` (não traz NCMs parecidos), `Fornecedor?CpfCnpjFornecedor=`,
  `Pessoa?CPFCNPJ=`, `Produto/produto-codigo?CodigoAcesso=&TipoCodigo=`, `produto-codigo?SeqFamilia=`.
- Alguns GETs exigem combinações: `Categoria/arvore-familia` sem `NroDivisao` e `Tipo` dá 400 "O(s) filtro(s) IdFamilia,
  NroDivisao e Tipo é(são) obrigatório(s) para realizar a consulta." (**Confirmado**).
- Filtro de lista: a especificação descreve `IdFamilia` e `IdProduto` como "lista de identificadores". Formato da lista
  (vírgula?) **Não testado**.
- `IdFamiliaImportacaoErp` e `IdProdutoImportacaoErp`: **Não testados** isoladamente.
- **Mesmo com filtro exato, confira o campo na resposta.** Se o servidor ignorar um filtro desconhecido ou mal escrito,
  devolve a primeira página de tudo, e o primeiro item não é o que você pediu. **Não testado** se ele ignora ou recusa;
  na dúvida, filtre de novo do lado do cliente.

### Parâmetros genéricos do CadastrosEstruturais

Quase todo GET tem `Filter`, `Expand`, `Fields`, `Order`, `Page`, `PageSize` (**Só na documentação**, sem descrição).

| Parâmetro | Situação |
|---|---|
| `Expand` | **Confirmado**. Lista separada por vírgula: `?IdFamilia=46&Expand=familiaDivisao,familiaEmbalagem,familiaFornecedor,familiaCategoria`. Funciona também na lista paginada (uso desde 30/11/2026). |
| `Filter` | **Não testado**. No `GET /Pessoa`, a especificação diz "Id, Razao Social, Fantasia ou CPF/CNPJ". Sintaxe desconhecida (OData? texto livre?). |
| `Fields` | **Não testado** (deixaria a leitura mais leve). |
| `Order` | **Não testado**. Não conte com ordem: ordene do lado do cliente. |
| `Status` | **Só na documentação**: A (ativo), I (inativo), T (todos). |

**Expand e listas vazias:** as listas filhas (`familiaDivisao`, `listaVenda`...) **vêm `[]` quando não foram pedidas no
`Expand`**, igual a "não tem nenhuma". Ex.: `listaVenda` só vem preenchida com `Expand=listaVenda` (**Confirmado**,
17/11/2026). Nunca conclua "não existe" a partir de uma lista filha sem tê-la expandido.

## 5. Erros

### Formatos

**CadastrosEstruturais, Precificação, Tributação** (modelo `ErrorResponse`, **Confirmado**):

```json
{
  "code": "Zvpebfbsg.NfcArgPber.Zip.GasPbagebyyre+Reebe.2",
  "message": "Erro ao salvar '/api/v1/Produto'",
  "detailedMessage": "AspNetCoreOnPostError",
  "helpUrl": "",
  "details": [
    {"guid": "669fb912-...", "code": "400", "message": "O campo ProcessoFabricacao é obrigatório.",
     "detailedMessage": "O campo ProcessoFabricacao é obrigatório."}
  ]
}
```

- A causa está em `details[].message`; pode haver vários. `message` de cima é genérica ("Erro ao salvar/atualizar/
  buscar '{rota}'") e `detailedMessage` de cima é só o tipo (`AspNetCoreOnPostError`, `...OnPatchError`,
  `...OnGetAllError`).
- `code` é o nome da classe de erro do framework em ROT13 (`.0` GET, `.2` POST, `.5` PATCH): ignore. Guarde o `guid`
  de cada detalhe: é o que a TOTVS pede num chamado.

**SMProdutosAPI** (**Confirmado**, 01/11 e 10/12/2026):

```json
{"CodigoErro": "400", "statusCode": 400, "Mensagens": [
  "[Business Exception] Erro ao adicionar a familia. Transação desfeita. - [Exceção de Negócio] Marca informada não existe!.",
  "[Exceção de Negócio] Marca informada não existe!"]}
```

- `Mensagens` vai da mais geral à mais interna; a causa real costuma estar na última. Etiquetas como
  `[Business Exception]`, `[Exceção de Negócio]`, `[Repository Exception]` podem ser tiradas para mostrar ao usuário.
- **Erro do Oracle vaza na mensagem**: `ORA-00001: unique constraint (CONSINCO.MAP_PRODCODIGOPK) violated` = código de
  acesso (EAN, interno...) que já é de outro produto (**Confirmado**, 10/12/2026). Procure `ORA-\d+` na última mensagem
  para classificar a recusa.

Um parser genérico: se houver `details`, junte os `message` deles; senão use `message`/`Message` (e `detailedMessage`
se não começar com `AspNetCore`); some `Mensagens[]`; sem JSON, use o texto (até ~500 caracteres).

### Códigos de status na prática

| Status | Quando aparece | O que significa / o que fazer |
|---|---|---|
| 200 | GET, PATCH | OK. |
| 201 | POST | Criado. O corpo traz o id gerado (`seqProduto`/`seqFamilia`, `idFamilia`, `idProduto`, `seqLogPreco`...). |
| 204 | Alguns PUT/DELETE (documentação) | Sem corpo. Trate como "nada a ler". |
| 400 | Validação ou regra de negócio | **Nada foi gravado** naquela chamada (**Confirmado** em todos os casos vistos). Leia `details`/`Mensagens`, corrija e reenvie. Ex.: campo obrigatório, marca inexistente, logradouro não cadastrado, lista de venda já ligada ("Existe família com lista venda relacionada."), campo não atualizável no PATCH, produto sem vínculo com empresa/segmento no preço. |
| 400 genérico | "Erro ao atualizar a família. Verifique os logs." (26.01) | O servidor não diz a causa. Na 26.07 o mesmo caso passou a dizer "O(s) campo(s) (/atualizNcmIpi) não pode(m) ser atualizado(s)." A mensagem muda entre versões: não dependa do texto exato. |
| 401 | Token vencido/inválido | Novo login. Na escrita, nada foi gravado. |
| 403 | — | Não visto. Provável falta de permissão do usuário na rotina (**Não testado**). Não repita. |
| 404 | Documentado no SMProdutos | Não visto em consulta sem resultado (vem 200 vazio). Um 404 pode ser **URL errada**: não trate como "não existe" sem conferir a rota. |
| 405 | Método que a rota não tem | **Confirmado** (17/11/2026): `PATCH /Familia/lista-venda` não existe. Não há como alterar por ali. |
| 429 | Limite de requisições | Veja a seção 6. Na escrita, nada foi processado. |
| 500 | Erro interno, **às vezes validação mal tratada** | Ex.: POST do SMProdutos com CNPJ de 12 dígitos deu 500 (**Confirmado**, 01/12/2026). Na leitura, repita. Na escrita, o resultado é **incerto**: consulte antes de repetir. |

### Recusas que desfazem tudo

- O `POST /SMProdutosAPI/api/v4/produtos/produto` é **tudo ou nada**: sem marca voltou 400 "Transação desfeita"
  (01/11/2026); com EAN repetido, 400 com ORA-00001 e "Transação desfeita" (10/12/2026). Nem família nem produto ficam
  gravados (**Confirmado**).
- O CadastrosEstruturais grava **uma parte por POST** (família, embalagem, divisão, produto, cada código...). Cada POST
  é atômico, mas uma sequência deles pode parar no meio: o que já deu 201 fica gravado. Guarde o passo em que parou.
- `POST /Fornecedor` cria pessoa + fornecedor juntos e recusa (400) se a pessoa (mesmo CPF/CNPJ) já existe.

## 6. Limites de requisição

| Fonte | Limite |
|---|---|
| Documentação da TOTVS (https://tdn.totvs.com/pages/releaseview.action?pageId=638227184) | Por usuário e por rota: 2000 leituras e 500 escritas por minuto. **Só na documentação.** |
| Observado em 18/12/2026, `POST /PrecificacaoAPI/api/v1/Preco/inclusao-preco-simples` | **429 a partir da 101ª gravação no mesmo minuto, nas três tentativas.** Mensagem: "Você atingiu o limite de requisições" (o cliente de teste reproduz o corpo como `{"message": "Você atingiu o limite de requisições, tente novamente mais tarde."}`). |

- **Na prática, conte com 100 escritas por minuto por usuário e rota**, não 500. Nas outras rotas de escrita, o limite
  real **não foi testado**; esta instalação aplica o mesmo número a todas.
- Escrita recusada com 429 **não foi processada**: nada gravado (**Confirmado** em 18/12/2026). Mesmo assim, o reenvio
  passa pela consulta de conferência (seção 7).
- **Não testado/observado**: 429 em leitura; `Retry-After` no 429; se a cota é por caminho sem a query string (o
  seguro é supor que sim).

**Como o cliente desta instalação trata** (escolha desta instalação, que funcionou):

- Escritas: no máximo **90 por minuto por (usuário, caminho da rota)**, numa janela deslizante de 60 s. Ex.: 500
  preços levam uns 6 minutos.
- Escrita com 429: a rota fica parada **um minuto** para aquele usuário; o item é tentado de novo, **passando de novo
  pela consulta ao Consinco**, até um número fixo de vezes; depois o lote para e o resto fica para depois.
- Leituras: repetem no 429 (espera o `Retry-After` ou 2, 4, 8... até 60 s; até 6 vezes) e em queda de rede e 5xx (até 3).
- A cota é do usuário do Consinco: dois processos com o mesmo login dividem a mesma cota.

## 7. Segurança das escritas

Nenhuma rota documenta chave de idempotência: repetir um POST cria outro registro (novo número da sequência) ou é
recusado como duplicado. Por isso:

1. **Uma tentativa só por escrita.** O cliente nunca repete POST/PATCH sozinho. Só leituras são repetidas.
2. **Antes de escrever, consulte.** Confira no Consinco se o que vai gravar já existe (ex.: o produto pelo código de
   transição: `GET /CadastrosEstruturaisAPI/api/v1/Produto/produto-codigo?CodigoAcesso={id}&TipoCodigo=I`).
3. **Depois de qualquer falha ou resultado incerto, consulte de novo antes de tentar outra vez.**
4. **Audite toda escrita**: registre antes de enviar (usuário, método, rota, payload) e depois da resposta (status,
   corpo ou erro). O `guid` dos erros vai junto.

### O que é "resultado incerto"

| Situação | Gravou? | Ação |
|---|---|---|
| Falha ao **conectar** (DNS, conexão recusada) | Não: o pedido não saiu. | Pode tentar de novo. |
| **Timeout** de leitura, conexão caiu depois do envio, resposta cortada | **Não se sabe.** | Consultar antes de repetir. |
| **5xx** | **Não se sabe** (o 500 pode até ser validação). | Consultar antes de repetir. |
| 400, 401, 405, 429 | Não. | Corrigir / novo login / esperar. Ainda assim consulte antes do reenvio se passou tempo. |
| 2xx | Sim. | Guarde o id da resposta. |

Como achar de novo o que pode ter sido gravado: o produto, pelo código de acesso tipo `I` (código da origem) que foi
no próprio POST; família e produto do CadastrosEstruturais, por `idFamiliaImportacaoERP`/`idProdutoImportacaoERP`
(filtro do GET **Não testado**; confira o campo na resposta); partes da família, pelo GET com o `Expand` daquela parte
(ex.: `Expand=listaVenda`). Preço é caso à parte: o GET mostra o praticado, não o base (veja o arquivo de preços).

### Outros comportamentos das escritas

- **Id enviado é ignorado** no POST de Fornecedor/Pessoa: mandou 1301, criou 1302 (**Confirmado**). Família e produto
  pelo CadastrosEstruturais vão **sem** id: o servidor tira da sequência do Oracle, mesmo a especificação marcando
  `idFamilia` como obrigatório (**Confirmado**, 20/11/2026). Buracos na numeração são normais e não são números livres.
- **PATCH é JSON Patch** (RFC 6902), com o id na query: `PATCH /CadastrosEstruturaisAPI/api/v1/Familia?idFamilia=283`
  com `[{"op": "replace", "path": "/codNatRec", "value": 918}]`. Nem todo campo aceita PATCH, mesmo sem `readOnly` na
  especificação (seção 5).
- **Rotas DELETE existem** (`DELETE /Produto/produto-codigo`; no SMProdutos, códigos de acesso, embalagens, divisões e
  fornecedores da família, marcas). **Não testadas**. Escolha desta instalação: nunca usar; exclusão só pela tela.
- **Obrigatoriedade diverge da especificação** nos dois sentidos: `processoFabricacao` do `POST /Produto` é "opcional"
  na especificação e exigido pelo servidor; `idFamilia` do `POST /Familia` é "obrigatório" e dispensável.

## 8. Convenções de dados

- **Datas sem fuso nos GETs**: `"dtaHorAlteracao": "2026-12-07T17:19:46"` é hora local do servidor (Brasília, −03:00).
  Prova (**Confirmado**, 15/12/2026): o POST da TributacaoAPI devolveu `"dtaInclusao": "2026-12-15T15:58:52.2852945-03:00"`
  e o GET do mesmo registro, `"2026-12-15T15:58:52"`. Algumas respostas de POST trazem o deslocamento e frações; GETs
  não. O login usa GMT (RFC 1123). Converta tudo para um fuso só. Para enviar, ISO sem fuso foi aceito
  (`"dtaIniVigencia": "2026-12-15T00:00:00"`).
- **Números**: JSON com ponto decimal (`"preco": 5.49`, `"qtdPorEmbalagem": 1.0`). Quantidades e preços voltam como
  float (`1.0`). Alguns códigos são número num lugar e texto noutro (`codCest` número no GET da família, `cestCodigo`
  texto no POST do SMProdutos; `codNatRec` número na família, `codigo: "918"` texto na tabela). Compare como número.
- **Indicadores**: `"S"`/`"N"` (sim/não). Alguns têm terceiro valor (`indVasilhame` = `I`) e podem vir `null` em
  registros antigos. Situação: `"A"` ativo, `"I"` inativo (`T` = todos, como filtro).
- **Valor padrão do servidor pode não ser o óbvio**: campo omitido no POST pode ganhar um valor não neutro (ex.: sem
  `IndicadorVasilhame`, a família ficou `I`; sem `atualizNcmIpi`, ficou `S`). Mande explicitamente o que importa.
- **Texto**: o servidor pode converter para maiúsculas ("s/n" voltou "S/N", "Galpao9 Anexo 2" voltou "GALPAO9 ANEXO 2",
  **Confirmado**). Limites de tamanho por campo (ex.: nome da família 35, descrição completa 50 no CadastrosEstruturais).
- **CPF/CNPJ**: guardado como número sem os dois dígitos verificadores (`numeroCPFCNPJ`, zeros da frente somem) +
  `digitoCPFCNPJ` (número). Algumas respostas trazem também `cpfcnpj` completo. Para comparar documentos, junte e
  compare como inteiro. A raiz de 8 dígitos (`cgcFornecedor`) é texto e vale `"0"` quando não há fornecedor.
- **Expansíveis**: CadastrosEstruturais devolve `_expandables: []`; Precificação, `expandables: []`. Ignore.

## 9. Armadilhas

1. **Repetir um POST depois de timeout ou 500.** Cria produto/família em dobro ou dá recusa de duplicado. Consulte
   primeiro (seção 7).
2. **Confiar no limite documentado de 500 escritas/min.** A PrecificacaoAPI recusou a partir da 101ª. Ritme em ~90/min
   por usuário e rota; paralelizar não ajuda, a cota é do usuário.
3. **Ler `items[0]` sem conferir o filtro.** Filtro ignorado ou mal escrito pode devolver a primeira página de tudo.
4. **Achar que lista filha vazia = não existe.** Sem `Expand`, `listaVenda`, `familiaDivisao` etc. vêm `[]`.
5. **Ler só a primeira página.** Sem `Page`/`PageSize` o GET devolve uma página com `hasNext: true`. E, ao ler todas,
   **ignorar os repetidos**: cada item repetido pode ter ocupado o lugar de outro que não veio (seção 4).
6. **Tratar 404 como "não existe".** Consulta sem resultado vem 200 vazio; 404 pode ser URL errada.
7. **Mostrar a `message` de cima do erro.** É genérica; a causa está em `details[].message` ou na última de
   `Mensagens[]` (às vezes um `ORA-`).
8. **Comparar nomes de campo com caixa exata.** `idFamiliaImportacaoERP` × `...Erp`, `IdProduto` × `idProduto`,
   `access_token` × `<accessToken>k__BackingField`.
9. **Comparar datas de GET como UTC.** Elas são hora de Brasília sem fuso.
10. **Confiar na especificação para obrigatoriedade, `readOnly` e valor padrão.** Já divergiram do servidor; teste e
    mande explícito o que importa.
11. **Esquecer que o token vence em ~4 h.** Lotes longos precisam conferir a validade antes de cada escrita, não só no
    início.
12. **Depender do texto exato do erro.** A 26.07 mudou mensagens da 26.01. Procure trechos estáveis (ex.:
    `MAP_PRODCODIGOPK`, "vínculo com a empresa/segmento") e tenha um caminho genérico.
