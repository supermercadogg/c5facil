# Pendências

O que o código supõe e ainda precisa ser confirmado no Postman (instância de produção do Consinco, ainda sem uso),
e decisões que dependem da equipe. Os resultados dos testes já feitos estão em [testes-postman/](testes-postman/).

## Confirmado no Postman (01/11/2026)

- **Login**: `POST {raiz}/api/v1/auth/login` com `company: "1"`. A resposta traz `access_token`, `expires_in`
  (≈ 4 horas) e `username` (o C5Facil usa esse `username` na auditoria).
- **Busca de códigos**: `produto-codigo` devolve `{hasNext, items:[{idProduto, idFamilia, codigoAcesso, tipoCodigo, …}]}`
  e aceita `SeqFamilia`.
- **Criar produto com família nova** (`POST /SMProdutosAPI/api/v4/produtos/produto`): 201, com `seqProduto` e `seqFamilia`.
  O corpo que funcionou está no teste `test_payload_igual_ao_post_que_funcionou_no_postman`.
  - Divisão 1 (VAREJO), comprador 1, forma de abastecimento `L` e tributação 999 (A DEFINIR) valem.
  - O fornecedor precisa já existir no Consinco (vínculo pelo CNPJ).
  - **É tudo ou nada**: sem marca, voltou 400 "Transação desfeita". Recusa 4xx = nada gravado, como o código já trata.
  - Sem `IndicadorVasilhame`, a família foi criada com `indVasilhame = I` (família 61), e com `atualizNcmIpi = S`.
    Com `"IndicadorVasilhame": "N"` no `dadosFamilia` (parâmetro `familia_vasilhame`), a família 81, criada pelo
    C5Facil em 12/11/2026, ficou com `indVasilhame = N`. Confirmado.
  - `idMarca` é obrigatório. A marca 1 é SEM MARCA e é o padrão (`marca_padrao`).
- **Fornecedor**: `POST /CadastrosEstruturaisAPI/api/v1/Fornecedor` cria a pessoa e o fornecedor juntos.
  - Recusa se já existir pessoa com o mesmo CNPJ.
  - O logradouro precisa existir no cadastro do Consinco (cidade › bairro › logradouro), com tipo e nome separados
    (`tipoLogradouro: "R"`, `nomeLogradouro: "116, KM 23"`).
  - O id enviado é ignorado; o Consinco usa o próximo livre.
- **Varejo Fácil**:
  - O produto **não** traz `fornecedorId` nem `marcaId`. O fornecedor vem de `/v1/produto/produtos/{id}/fornecedores`
    (`nivel: PRINCIPAL`).
  - O EAN vem com zero à esquerda (`07891000364918`); o C5Facil grava os 13 dígitos e, na sincronização de preços,
    procura das duas formas.
  - `numeroDoDocumento` é o CNPJ e `numeroDeIdentificacao` é a inscrição estadual.
  - Os filtros FIQL usam `==` com `*` (`descricao==*PRESTIGIO*`); `=like=` não funciona.

- **Origem da mercadoria** (Tabela A do CST, `codOrigemTrib` da divisão da família): o POST de produto não aceita;
  o `PATCH /api/v1/Familia/divisao?idFamilia=N&idDivisao=1` com `[{"op":"replace","path":"/codOrigemTrib","value":"0"}]`
  funciona. A origem é sempre `0` (parâmetro `origem_padrao`):
  a loja não trabalha com importados, então o `tabelaA` do VF não é usado; exceção se ajusta à mão na tela do Consinco.
  Ela é gravada logo depois do produto, só em família nova. Se falhar, o item fica gravado com aviso e botão
  "Completar o cadastro", que consulta a família antes de reenviar.

- **Família no VF** (03/11/2026): `GET /v1/produto/familias/{id}` traz `descricao` e `produtosIds`. A família não é
  obrigatória no VF e só agrupa produtos parecidos (ex.: família 78 SAZON LEV 37,5G, com os produtos 298520 e 298537).
  Desde 24/11/2026 o C5Facil nem lê a família do VF (veja Decisões da equipe).
- **Leitura de preço** (03/11/2026): `GET /SMProdutosAPI/api/v4/produtos/precos-produtos?modelo.idProduto=N&modelo.nroEmpresa=1&modelo.numeroSegmento=1`
  devolve uma lista pura, uma linha por embalagem (`Embalagem`, `PrecoVenda`, `DescCompleta`), como o C5Facil lê.
  Produto sem preço vem com `PrecoVenda: 0.0`. Também existe `precos-embalagens`, com o preço por código de acesso.

- **Filtros de fornecedor e pessoa** (04/11/2026): `GET /CadastrosEstruturaisAPI/api/v1/Fornecedor?CpfCnpjFornecedor=…`
  e `GET /CadastrosEstruturaisAPI/api/v1/Pessoa?CPFCNPJ=…` devolvem só aquele CNPJ. O fornecedor traz o documento em
  `pessoa.numeroCPFCNPJ` + `digitoCPFCNPJ`; a pessoa traz também `cpfcnpj` completo. O C5Facil confere o documento de
  cada item mesmo assim.

- **Preço no VF** (04/11/2026): `GET /v1/produto/precos?q=produtoId==7681;lojaId==1` devolve só aquele produto e loja.
  O C5Facil compara com `precoVenda1` (preço normal); `precoOferta1` (oferta) não entra na comparação.
- **Lista de venda da família** (17/11/2026, [testes-postman/consinco_CadastrosEstruturaisAPI_familia_lista-venda.txt](testes-postman/consinco_CadastrosEstruturaisAPI_familia_lista-venda.txt)):
  - `listaVenda` só vem preenchida no `GET /api/v1/Familia?IdFamilia=N&Expand=listaVenda`; sem o `Expand` vem `[]`.
  - O `status` segue o "Mix" da tela: Mix marcado = `A` (ativa), Mix desmarcado = `I` (inativa). As legendas do
    arquivo do Postman estão trocadas (correção do usuário em 17/11/2026).
  - `POST /api/v1/Familia/lista-venda` com `{"idFamilia": 81, "idLista": 1, "status": "A"}` devolveu
    `{"idFamilia", "idLista", "status", "usuarioAlteracao"}`.
  - O C5Facil vincula a lista 1 com status `A` (parâmetros `familia_lista_venda` e `familia_lista_venda_status`) logo
    depois do produto, como mais um passo de "Completar o cadastro". Antes de reenviar, ele confere com o `Expand`.
  - Repetir o POST com a lista já ligada devolve 400 "Existe família com lista venda relacionada." (não duplica).
    Não há rota para trocar o status: se a família já tiver a lista 1 com outro status, o C5Facil não reenvia e
    avisa para trocar o Mix na tela de família do Consinco.
  - Toda família usa só a lista 1 (confirmado pelo usuário em 17/11/2026).
  - Não dá para trocar o status pela API (17/11/2026,
    [testes-postman/consinco_patch_CadastrosEstruturaisAPI_familia_erro.txt](testes-postman/consinco_patch_CadastrosEstruturaisAPI_familia_erro.txt)):
    `PATCH /api/v1/Familia/lista-venda` dá 405 (a rota não existe) e `PATCH /api/v1/Familia` com
    `/listaVenda/0/status` dá 400. Troca de status só pela tela.

- **CST de PIS e COFINS no Varejo Fácil** (20/11/2026,
  [testes-postman/varejofacil_get_impostos-federais_id03_id16.txt](testes-postman/varejofacil_get_impostos-federais_id03_id16.txt)):
  `GET /v1/fiscal/impostos-federais/03` é COFINS NORMAL e `/16` é PIS NORMAL. Só a tabela `impostoFederalGeral` vem
  preenchida (entrada 50, saída 01; alíquotas 7,6 e 1,65, regime não cumulativo); Atacado, Varejo e Simples vêm só com
  `id`. Confirma `pis_cofins_tabela_vf = Geral` e `pis_cofins_regime_vf` vazio.

- **CST de PIS e COFINS no POST do produto** (20/11/2026,
  [testes-postman/consinco_post_SMProdutosAPI_produto_cst_pis_cofins.txt](testes-postman/consinco_post_SMProdutosAPI_produto_cst_pis_cofins.txt)):
  o produto 122 do VF foi gravado com `cstPISEntrada`/`cstCOFINSEntrada` = 50 e `cstPISSaida`/`cstCOFINSSaida` = 01 no
  `dadosFamilia`. A família 102 ficou com `situacaoNfPis`/`situacaoNfCofins` = 50 e `situacaoNfPisSai`/
  `situacaoNfCofinsSai` = 01. Também confirmou `indVasilhame` = N e a lista 1 com status A.

- **POST de produto sem categoria e com código interno** (C5Facil, 03/11 e 12/11/2026, tabela `auditoria`): sem
  `idCategoria`, o Consinco aceitou (201, famílias 63 e 81). Em 12/11, o produto 22433 do VF (sem código de barras)
  foi com `{"TipoCodigo": "B", "CodigoAcesso": "22433", "IndUtilVenda": "S"}` e também foi aceito (produto 14).

- **`PATCH /api/v1/Familia` não muda o IPI conforme NCM** (Consinco 26.01.37, 17 e 20/11/2026,
  [testes-postman/consinco_patch_CadastrosEstruturaisAPI_familia_erro.txt](testes-postman/consinco_patch_CadastrosEstruturaisAPI_familia_erro.txt)):
  com `atualizNcmIpi` (e com o caminho `/listaVenda/0/status`) dá sempre 400 "Erro ao atualizar a família. Verifique
  os logs.", com qualquer `op`, nas famílias 16, 17, 61 e 81 e nos 163 PATCHs do C5Facil até 02/12/2026. A rota em si
  funciona: em 02/12/2026, o PATCH só com `codNatRec` e `seqNatRec` deu 200 na família 283
  ([teste](testes-postman/consinco_patch_CadastrosEstruturaisAPI_familia283_natureza_receita.txt)). Os PATCHs de
  `/Familia/divisao` também funcionam. Consequências:
  - O IPI conforme NCM (`atualizNcmIpi`) de família criada pelo SMProdutos (fica `S`) só muda pela tela. Pelo
    CadastrosEstruturais ele vai certo no próprio POST da família.
  - O status da lista de venda também só muda pela tela.
  - Vale abrir um chamado na TOTVS sobre o `atualizNcmIpi`, com os `guid` das respostas.
  - **Na 26.07.020 (09/12/2026), continua recusado, agora com uma mensagem clara**: 400 "O(s) campo(s)
    (/atualizNcmIpi) não pode(m) ser atualizado(s)." ([teste](testes-postman/consinco_patch_CadastrosEstruturaisAPI_familia112_atualizNcmIpi_v2607.txt)).
    A especificação 26.07 deixou de marcar o campo como somente leitura, mas o servidor recusa do mesmo jeito. Não é
    mais um bug a esperar correção: pela API, o IPI conforme NCM só vai no POST da família do CadastrosEstruturais.

- **Família sem categoria** (23/11/2026,
  [testes-postman/consinco_get_CadastrosEstruturaisAPI_familia_sem_categoria.txt](testes-postman/consinco_get_CadastrosEstruturaisAPI_familia_sem_categoria.txt)):
  sem `idCategoria`, a família fica sem categoria nenhuma, e não em A CLASSIFICAR. Foi assim pelo SMProdutos (família
  63) e pelo CadastrosEstruturais (família 112): `Familia/familia-categoria` e `Categoria/arvore-familia` voltam vazios.
  A família 81 foi classificada depois pela tela e aparece na árvore em PERECIVEIS › FLV › LEGUMES › TOMATE › TOMATE
  GRANEL. Mas o vínculo veio com `idCategoria` = 644 (TOMATE) dentro do nível 661 (TOMATE GRANEL, o único que aceita
  família). A consulta: `GET Categoria/arvore-familia` exige `IdFamilia`, `NroDivisao` e `Tipo` juntos.

- **Busca no VF pelo código auxiliar** (23/11/2026,
  [testes-postman/varejofacil_get_codigos-auxiliares_filtro_id.txt](testes-postman/varejofacil_get_codigos-auxiliares_filtro_id.txt)):
  `GET /v1/produto/codigos-auxiliares?q=id==07891000364918` devolve só esse código, com `produtoId` = 7681. O teste foi
  com o EAN como o VF guarda (com o zero na frente); o C5Facil procura com e sem o zero. A importação usa a
  consulta quando o código digitado não é o id de um produto, e a comparação de preços também.
  O LITERAL também é achado
  ([testes-postman/varejofacil_get_codigos-auxiliares_literal.txt](testes-postman/varejofacil_get_codigos-auxiliares_literal.txt)),
  e o VF guarda ele com zeros à esquerda até 14 dígitos (`00000000043569`). Por isso o C5Facil procura o código
  digitado também completado com zeros até 14 dígitos. O filtro precisa de `==`: com `id=7681` o VF responde 400
  "operador de comparação esperado".

- **Consulta de NCM** (21/11/2026,
  [testes-postman/consinco_get_CadastrosEstruturaisAPI_ncm.txt](testes-postman/consinco_get_CadastrosEstruturaisAPI_ncm.txt)):
  `GET CadastrosEstruturaisAPI/api/v1/Ncm?CodNcm=16023200` devolve o NCM com `codNcm` só com dígitos ("16023200"),
  `status` = A e a vigência. Com um NCM que não existe (16023230), devolve `items` vazio. O filtro funciona e não traz
  NCMs parecidos. O C5Facil faz uma consulta só, com os dígitos.
  Família com NCM que não existe no cadastro (21/11/2026): o Consinco grava assim mesmo, sem erro, mas isso atrapalha
  outras funções da tela do Consinco. Por isso, com o parâmetro `ncm_inexistente` = impedir (padrão), o C5Facil não
  aprova família nova com NCM que não existe ou está inativo.
- **EAN que já é de outro produto, no POST do SMProdutos** (10/12/2026, Consinco 26.07.020,
  [testes-postman/consinco_post_SMProdutosAPI_produto_ean_repetido.txt](testes-postman/consinco_post_SMProdutosAPI_produto_ean_repetido.txt)):
  o Consinco **recusa** com 400 e `ORA-00001: unique constraint (CONSINCO.MAP_PRODCODIGOPK) violated`, e desfaz o POST
  inteiro ("Transação desfeita"): o produto não é criado. Testado com dois EANs que já existiam (7896090703630, do
  produto 17, e 7898110850409, do produto 614). Não ficam dois produtos com o mesmo código de barras no PDV.
  O C5Facil já não manda esse POST (o item fica Inconsistente). Se a recusa vier assim mesmo (o código apareceu entre a
  conferência e o POST, ou é outro código, como o interno `B`), o C5Facil procura qual é o código repetido: EAN vira
  Inconsistente; outro código fica Recusado, com o código e o produto dono dele.
  O produto 17 (família 112), criado como teste em 20/11/2026, foi reaproveitado pela tela para o ALCOOL COPERALCOOL
  BACFREE EUCALIPTO 500ML (VF 161879): não é mais produto de teste.

## Ainda para testar no Postman

1. **Criar produto em família existente**: o mesmo POST com `"seqFamilia": N` no lugar de `dadosFamilia`.
2. **Produto sem código de barras no PDV**: o Consinco aceitou o código interno `B` com `IndUtilVenda = S` (veja
   Confirmado). Falta conferir se o PDV acha o produto 14 (TOMATINHO RAMA TREBESCHI KG) pelo código 22433. Se não achar,
   mude `codigo_interno_tipo` para `E`.
3. **Busca de família pelo nome** (implementada em 23/11/2026): hoje o C5Facil lê todas as famílias pelo
   `GET /api/v1/Familia?Page=N&PageSize=500` e filtra do lado de cá. Com poucas famílias é rápido; com milhares fica
   lento. Teste se o Consinco filtra pelo nome (o parâmetro `Filter` existe, mas sem descrição na especificação):
   - `GET .../CadastrosEstruturaisAPI/api/v1/Familia?Filter=nomeFamilia eq 'ARROZ'`
   - `GET .../CadastrosEstruturaisAPI/api/v1/Familia?Filter=contains(nomeFamilia,'ARROZ')`
   - `GET .../CadastrosEstruturaisAPI/api/v1/Familia?NomeFamilia=ARROZ`
   - `GET .../SMProdutosAPI/api/v4/produtos/dados-cadastrais?modelo.familia=ARROZ` (devolve produtos, com a família)
   - `GET .../CadastrosEstruturaisAPI/api/v1/Familia?Fields=idFamilia,nomeFamilia&PageSize=500` (se o `Fields`
     funcionar, a leitura de todas as famílias fica bem mais leve)
4. **Código auxiliar LITERAL do VF** (código curto, que não é EAN) gravado como `E`: o Consinco aceita, ou confere o
   dígito do EAN? E com que zeros: o VF guarda `00000000043569`, e hoje o C5Facil tira só o primeiro zero (regra do
   EAN-13) e mandaria `0000000043569`. O PDV acha o produto pelo `43569`?
5. **Listagem de produtos e famílias** (implementada em 28/11/2026): a sincronização lê tudo, página por página
   (`PageSize=500`), por consultas que ainda não foram testadas sem filtro. Confira no Postman:
   - `GET .../CadastrosEstruturaisAPI/api/v1/Familia?Expand=familiaEmbalagem,familiaFornecedor,familiaDivisao&Page=1&PageSize=500`:
     o `Expand` funciona na lista, e não só com `IdFamilia`? (A tributação vem de `familiaDivisao[].idTributacao`.)
   - `GET .../CadastrosEstruturaisAPI/api/v1/Marca?Page=1&PageSize=500`: lê todas as marcas, com `hasNext`? (A marca
     da família vem do `idMarca`, que veio `null` na família 46 em 23/10/2026.)
   - `GET .../CadastrosEstruturaisAPI/api/v1/Tributacao?Page=1&PageSize=500`: o nome da tributação vem em `descricao`?
   - `GET .../CadastrosEstruturaisAPI/api/v1/Produto?Page=1&PageSize=500`: devolve todos os produtos, com `hasNext`?
   - `GET .../CadastrosEstruturaisAPI/api/v1/Produto/produto-codigo?Page=1&PageSize=500`: aceita sem nenhum filtro?
   - `GET .../CadastrosEstruturaisAPI/api/v1/Fornecedor?Page=1&PageSize=500`.
   - `GET .../SMProdutosAPI/api/v4/produtos/precos-produtos?modelo.nroEmpresa=1&modelo.numeroSegmento=1&modelo._pageNo=1&modelo._pageSize=500`:
     a primeira página é a 1 (e não a 0)? Qual o tamanho máximo da página? (O C5Facil lê até vir uma página vazia
     ou sem nada novo, então um limite menor que 500 não perde itens.)
   - Natureza da receita (resolvido em 02/12/2026): o `codNatRec` que a listagem mostra é o código da tela (918 na
     família 281); o `seqNatRec` é o `idItem` da tabela auxiliar (530). Veja o item 7.
6. **Código no fornecedor** (`TipoCodigo F`; formato resolvido em 01/12/2026): vai só com família nova, do CNPJ do
   fornecedor principal, na embalagem de compra, com `IndUtilVenda = N`, sempre pelo
   `POST .../CadastrosEstruturaisAPI/api/v1/Produto/produto-codigo` com `cgcFornecedor` = 8 primeiros dígitos. No
   método `smprodutos`, vai logo depois do produto. O que os testes mostraram:
   - Pelo SMProdutos (`codigos[]` do `POST .../api/v4/produtos/produto` e `POST .../api/v4/produtos/codigo-acesso`),
     com o CNPJ de 14 dígitos, volta 201, mas a raiz fica gravada com o zero da frente (produto 222:
     `"cgcFornecedor": "02884314"`), e a tela avisa que o CNPJ raiz não foi encontrado no cadastro de fornecedores. Com
     12 dígitos (sem os verificadores), o POST do produto dá 500.
   - A tela grava a raiz sem o zero da frente (produto 221, corrigido pela tela: `"9876543"`; produto 6: `"12345678"`).
   - Pelo `produto-codigo`, `"cgcFornecedor": "09876543"` deu 201 e a tela associou o fornecedor; com os 14 dígitos dá
     400 (no máximo 8 caracteres). O fornecedor não precisou estar na família.
   - Falta corrigir: 26 produtos foram gravados com o `F` pelo SMProdutos entre 30/11 e 01/12/2026 (do 214 ao 251).
     Os de CNPJ começando em 0 (217, 218, 226, 229, 237, 238 e do 242 ao 250) precisam ser corrigidos na tela (o 221 e
     o 222 já foram). Confira na tela se os outros (214, 216, 223, 233, 234, 236, 240, 241 e 251) estão certos.
7. **Natureza da Receita na importação** (implementado em 02/12/2026, `app/importacao/natureza.py`): vale para CST de
   saída de PIS/COFINS de 02 a 09 (nas propostas com PIS lido, 110 produtos com CST 04 e 106 com CST 06, de 560). A
   proposta de família nova tem uma lista com os itens das tabelas do CST de saída e vem com o item de mesmo código do
   VF; com mais de um (CST 04, códigos 101 a 113) ou nenhum, o operador escolhe. CST que usa natureza não é aprovado
   sem ela. No `smprodutos` vai num PATCH da família logo depois do produto; no `estruturais`, no POST da família.
   O que os testes mostraram:
   - No Consinco, as naturezas são os itens das tabelas auxiliares 4.3.10 a 4.3.17 do
     `GET .../CadastrosEstruturaisAPI/api/v1/Tributacao/tabela-pis-cofins?Expand=tabelaAuxiliarPCItens`
     ([resumo](testes-postman/consinco_get_CadastrosEstruturaisAPI_tributacao_tabela-pis-cofins.txt)). O CST de
     saída diz a tabela (o 04 tem duas: 4.3.10 e 4.3.11); o código de 3 dígitos se repete entre as tabelas.
   - Na família, a tela grava `codNatRec` = código e `seqNatRec` = `idItem`
     ([família 281](testes-postman/consinco_get_CadastrosEstruturaisAPI_familia281_natureza_receita.txt): 918 e 530,
     bebidas frias no varejo, CST 06).
   - O SMProdutos não tem os dois campos (nem no POST do produto, nem no PUT da família). O CadastrosEstruturais tem
     no `POST /api/v1/Familia` e no `PATCH /api/v1/Familia`, que funcionou com eles (200 na família 283, em
     02/12/2026, [teste](testes-postman/consinco_patch_CadastrosEstruturaisAPI_familia283_natureza_receita.txt)).
     No método `smprodutos`, a natureza pode ir num PATCH logo depois do produto, como a origem.
   - No VF, o produto tem `naturezaDeImpostoFederalId` (obrigatório; 0 nos produtos de CST 01 que temos). Os produtos
     178389 (a cerveja da família 281) e 28043 (energético), os dois com PIS de saída 06, vieram com 918, o mesmo
     código que a tela gravou na família 281
     ([teste](testes-postman/varejofacil_get_produto_natureza_receita.txt)). Apesar do nome, o campo é o `codigo` da
     natureza, não o `id`: na lista do VF (`GET /v1/fiscal/natureza-impostos-federais?count=500`, 474 itens,
     [resumo](testes-postman/varejofacil_get_natureza-impostos-federais.txt)) o código 918 é o id 7010, e não há id
     918. O código se repete entre CSTs (415 está no CST 2 e no 4), então o par código + CST de saída é que identifica
     a natureza, como no Consinco. O VF tem o código 4 e o Consinco tem "004": a comparação tem que ser numérica.
   - Caminho, conferido com a família 281: código do VF (918) + CST de saída do PIS no VF (06) → tabela do CST no
     Consinco (4.3.13) → item de mesmo código → `codNatRec` = 918 e `seqNatRec` = `idItem` (530).

   Falta:
   - Conferir na tela do Consinco a primeira família gravada com a natureza pelo C5Facil (o PATCH da família 283 foi
     feito no Postman).
   - Famílias criadas antes, sem a natureza: na última sincronização da listagem, das 52 famílias novas de CST 04 ou 06
     gravadas pelo C5Facil, só a 253 (CST 06) e a 254 (CST 04) estavam sem; as outras foram corrigidas pela tela. As
     famílias 288 a 299 foram criadas depois da sincronização: sincronize a listagem e confira a coluna de natureza.
   - `GET .../CadastrosEstruturaisAPI/api/v1/Tributacao/tabela-pis-cofins-itens-ncm?CodigoNCM=22030000`: o Consinco
     liga naturezas ao NCM? Se ligar, a proposta pode avisar quando a natureza do VF não é uma das do NCM.
8. Resolvido em 10/12/2026: EAN que já é de outro produto, no POST do SMProdutos (veja "Confirmado no Postman").
9. **IPI conforme NCM na versão 26.07** (o Consinco passou da 26.01.037 para a 26.07.020 em 09/12/2026). Testado em
   09/12/2026: **continua recusado**
   ([teste](testes-postman/consinco_patch_CadastrosEstruturaisAPI_familia112_atualizNcmIpi_v2607.txt)).
   - **O que mudou na especificação:** no `AtualizarFamiliaResDto`, o modelo do `PATCH /api/v1/Familia`, a 26.01
     marcava 24 campos como somente leitura (`readOnly`), entre eles `atualizNcmIpi` e `indVasilhame`. Na 26.07,
     nenhum campo é somente leitura.
   - **O que o servidor fez:** o PATCH na família 112 deu 400 "O(s) campo(s) (/atualizNcmIpi) não pode(m) ser
     atualizado(s).". Na 26.01, o erro era genérico.
   - **Consequência:** no método `smprodutos`, o passo do IPI (`AJUSTES_FAMILIA`) nunca vai funcionar. A família fica com
     `S` até alguém mudar na tela.
     - Em 09/12/2026, eram 229 produtos gravados com esse passo pendente.
     - O botão "Completar o cadastro" só serve para confirmar, depois de alguém corrigir na tela: ele lê a família e
       marca o passo como feito se já estiver `N`.
     - Decisão da equipe: corrigir pela tela (veja "Decisões da equipe").
   - **A família 112** foi criada com `atualizNcmIpi` = N pelo CadastrosEstruturais (20/11/2026). No GET de 09/12 estava
     `S`, alterada às 10:46 por USUARIO1. Se foi pela tela para o teste, volte para `N`.
   - **Outro caminho, testado em 15/12/2026 (agendamento aceito, mas não aplicado até 18/12):** a
     TributacaoAPI agenda mudanças fiscais da família e aceita o `atualizNcmIpi`. O passo a passo e o resultado estão em
     [IPI conforme NCM pelo agendamento](#ipi-conforme-ncm-pelo-agendamento-da-tributacaoapi-aceito-não-aplicado).
   - **O resto da comparação entre a 26.01 e a 26.07:**
     - Fora o modelo do PATCH acima, nada mudou nas rotas que o C5Facil usa.
     - No `POST /api/v1/Familia`, o `checaPeso` deixou de ser obrigatório. O C5Facil continua mandando o valor do
       parâmetro `familia_checa_peso`.
     - O SMProdutos ganhou uma rota de leitura, `GET /api/v4/produtos/indice-sugestao-preco-venda`.
     - A PrecificacaoAPI não mudou.
     - As especificações em [apis/](apis/) já são as da 26.07.
10. Dispensado em 15/12/2026: o filtro `DescricaoCompleta` do `GET Produto` era para o grupo de família da
    [Lista de importação](lista-importacao.md), que foi desativado. Segue valendo a dúvida: o Consinco recusa um produto
    novo numa família que já tem outro com o mesmo complemento (ou os dois sem complemento)? O C5Facil não confere isso.

## IPI conforme NCM pelo agendamento da TributacaoAPI (aceito, não aplicado)

**Resultado (15/12/2026, conferido de novo em 18/12/2026,
[teste](testes-postman/consinco_post_TributacaoAPI_agendamento_dados-fiscais-familia234.txt)): aceito, não
aplicado.** O teste foi na família 234 (BARRA CHOCO WHEYFER +MU 25G), que é de verdade e tem os produtos 234 e 235.

- O POST deu 201: agendamento 1 (`seqAlteracaoTrib`), vigência 15/12, `status` = "4". A especificação não explica o "4",
  e uma busca na internet não achou documentação.
- Logo depois, a família continuava igual em todos os campos, com `atualizNcmIpi` = `S`. Não vale na hora.
- Os campos fora do corpo ficaram `null` no agendamento. Falta saber se, ao aplicar, o `null` mantém ou apaga o valor.
- Em 18/12/2026, três dias depois do início da vigência, a família 234 continuava com `atualizNcmIpi` = `S`. O
  agendamento não é aplicado sozinho, ou a rotina que aplica não está ativa (ele é o número 1, então ninguém tinha usado
  isso antes).
- **Falta:** descobrir com a TOTVS (ou na tela do Consinco) qual rotina aplica as alterações tributárias agendadas e o
  que é o `status` "4". Até lá, a correção do IPI continua pela tela.
- **O agendamento 1 continua pendente.** Se alguém ativar ou rodar essa rotina, ele pode ser aplicado na família 234, e
  ainda não se sabe se os campos `null` apagam os dados dela. Confira a família logo depois.
- Se a família 234 for corrigida à mão para `N`, o teste perde a prova: avise antes.
- **Valores da família 234 antes de aplicar**, para corrigir na tela se algum for apagado: NCM 18069000, CEST 1700400,
  PIS e COFINS de entrada 50 e de saída 01, alíquota de IPI 0, sem natureza da receita, sem CST de IPI e sem `codTipi`.
- Não agende outra família enquanto não houver resposta.

Roteiro de 15/12/2026. O `PATCH /api/v1/Familia` recusa o `atualizNcmIpi` (item 9, acima). O
`POST TributacaoAPI/api/v1/Agendamento/atualiza/dados-fiscais-familia` aceita o campo, numa alteração agendada com data
de início. O teste responde a quatro perguntas:

1. O agendamento muda o `atualizNcmIpi` para `N`?
2. Os campos que não vão no corpo ficam como estão, ou são apagados (NCM, CEST, CST, natureza da receita)?
3. Ele vale na hora, ou espera uma rotina do Consinco?
4. O que aparece em `status` antes e depois de aplicado?

**Cuidados**

- Use uma família nova, só de teste e sem produto. A 112 não serve mais: virou a família do álcool COPERALCOOL.
- Não agende nada numa família de verdade antes da resposta à pergunta 2.
- A API só tem GET e POST: um agendamento errado não se altera nem se cancela por ela, só pela tela, se a tela permitir.
- Envie o POST do passo 4 uma vez só. Se der erro ou a resposta não chegar, faça o GET do passo 3 antes de repetir.

Todas as chamadas usam `https://SUA-INSTANCIA.consinco.cloudtotvs.com.br:8343` e o `Bearer` do login de sempre.
Troque `9999` pelo número da família criada no passo 1.

**Passo 1. Criar a família de teste**, com `S` e com os dados fiscais da família 281 (cerveja), que usa todos os campos:
`POST /CadastrosEstruturaisAPI/api/v1/Familia`

```json
{
  "nomeFamilia": "TESTE C5FACIL AGENDAMENTO",
  "pesavel": "N",
  "pmtDecimal": "N",
  "pmtMultiplicacao": "N",
  "aliquotaIpi": 0,
  "checaPeso": "S",
  "idMarca": 1,
  "indVasilhame": "N",
  "atualizNcmIpi": "S",
  "codNbmsh": "22030000",
  "codCest": 302101,
  "situacaoNfPis": "70",
  "situacaoNfCofins": "70",
  "situacaoNfPisSai": "06",
  "situacaoNfCofinsSai": "06",
  "codNatRec": 918,
  "seqNatRec": 530
}
```

**Passo 2. Guardar o "antes":** `GET /CadastrosEstruturaisAPI/api/v1/Familia?IdFamilia=9999`. Confira o `S` e os dados
fiscais do passo 1.

**Passo 3. Ver os agendamentos da família:**
`GET /TributacaoAPI/api/v1/Agendamento/atualiza/dados-fiscais-familia?SeqFamilia=9999`. Deve vir vazio. Se der 401 ou
403, o usuário não tem acesso à TributacaoAPI: pare aqui.

**Passo 4. Agendar só o IPI**, com a data do dia do teste:
`POST /TributacaoAPI/api/v1/Agendamento/atualiza/dados-fiscais-familia`

```json
{
  "descricao": "TESTE C5FACIL IPI NCM",
  "dtaIniVigencia": "2026-12-15T00:00:00",
  "familias": [
    {
      "seqFamilia": 9999,
      "atualizNcmIpi": "N"
    }
  ]
}
```

Se for recusado por causa da data, repita com a do dia seguinte. Guarde o `seqAlteracaoTrib` e o `status` da resposta.

**Passo 5. Conferir na hora:** repita o GET do passo 3 (o agendamento e o `status`) e o do passo 2 (a família).

**Passo 6. Se a família continuar com `S`:** repita os dois GETs no dia seguinte ao início da vigência. Se ainda
continuar, procure na tela do Consinco a rotina que aplica as alterações tributárias agendadas.

**Como ler o resultado** (só depois de o agendamento ser aplicado)

| `atualizNcmIpi` | Outros dados fiscais | Conclusão |
|---|---|---|
| `N` | Iguais aos do passo 2 | Funciona. O C5Facil pode trocar o PATCH por este POST, no mesmo passo depois da aprovação. |
| `N` | Algum foi apagado | Só serviria mandando todos os dados atuais da família. O corpo não tem `seqNatRec`: repita o teste com todos os campos e veja se a natureza da receita se mantém. |
| `S` | Qualquer um | Não serve. Continua a correção pela tela. |

Guarde as respostas em [testes-postman/](testes-postman/). A família de teste fica no Consinco e aparece na Listagem
depois da próxima sincronização; a equipe decide se a exclui pela tela.

## Dados do fornecedor pelo XML da NF-e (implementado em 30/11/2026)

Conferir com notas de verdade na pasta `/srv/nfe-xml`:

1. Resolvido (30/11/2026, amostra de 12 notas da pasta e 61 itens, só leitura no VF): o `sequencial` do item na nota do
   VF é o `nItem` do XML. 25 itens bateram também pelo código de barras, 27 não têm EAN no XML e 9 têm um EAN que não
   está no VF (pão, salgados congelados, carne: produtos com código próprio); em nenhum o número apontou outro item.
2. `sort` em `GET /v1/compra/notas-fiscais`: se funcionar (ex.: `sort=-dataOperacao`), dá para ler só as notas mais
   recentes em vez de todas as notas do produto (um produto da amostra tem 159). Hoje o C5Facil lê todas e guarda as 10
   mais recentes de cada fornecedor; as mais antigas ainda são achadas nos XMLs pela referência e pelo código de barras.
3. De onde vêm os XMLs para a pasta (sistema fiscal, e-mail das notas, contador). A API do VF não entrega o XML.
4. Resolvido (30/11/2026, só leitura no VF): a referência do fornecedor no VF (`GET /v1/produto/produtos/{id}/
   fornecedores`) é o `cProd` do XML. Em 55 itens da pasta, 36 iguais, 14 iguais sem os zeros da frente e 5
   diferentes; todo emitente estava na lista de fornecedores do produto. A nota do VF traz o `fornecedorId`. Em 25
   produtos, 21 têm um fornecedor, 3 têm dois e 1 tem cinco; o cruzamento leva até 0,12 s por proposta.

## Numeração de família e produto (cadastro só pelo CadastrosEstruturais)

Hoje o produto nasce pelo SMProdutos, que escolhe sozinho os números da família e do produto, e é completado pelo
CadastrosEstruturais. Para cadastrar tudo pelo CadastrosEstruturais, falta saber quem escolhe esses números.

**Já sabemos (20/11/2026):**

- A especificação do CadastrosEstruturais não tem rota que devolva o próximo código livre.
  - Pela especificação, o `POST /api/v1/Familia` exige o `idFamilia`, mas o teste mostrou que não (abaixo).
  - O `POST /api/v1/Produto` não exige o `idProduto`.
- Na tela do Consinco, os cadastros de família, produto, pessoa e fornecedor têm o campo "Sequência" bloqueado.
- Ao clicar em "Incluir", a tela tira o número da sequência do Oracle (para a família, `S_SEQFAMILIA.NEXTVAL`).
  O usuário não escolhe o número.
- Se o usuário cancela e clica em "Incluir" de novo, a tela pega outro número. O primeiro não é reaproveitado,
  mesmo que nunca tenha sido gravado.
- Por isso os buracos na numeração (famílias 61, 63, 81, 102) são normais e não são números livres para usar.
  Um número abaixo do valor atual da sequência não volta a ser sorteado. Um número acima dele vai ser sorteado
  um dia, e o cadastro que o sortear vai falhar se o C5Facil já tiver gravado com esse número.

**Confirmado no Postman (20/11/2026,
[testes-postman/consinco_post_CadastrosEstruturaisAPI_familia_sem_id.txt](testes-postman/consinco_post_CadastrosEstruturaisAPI_familia_sem_id.txt)):**

- O `POST /api/v1/Familia` **sem `idFamilia`** foi aceito (201). A API escolheu sozinha a família 112, depois da
  102 criada pelo SMProdutos, com um salto como os da sequência. A especificação marca o campo como obrigatório,
  mas na prática ele é opcional e a API usa a sequência.
- No mesmo POST, `atualizNcmIpi` = N e `indVasilhame` = N ficaram gravados (conferido no GET da família 112).
  Pelo CadastrosEstruturais, o IPI conforme NCM vai no próprio POST, sem o PATCH que dá 400.
- A família nasce sem embalagem, divisão, fornecedor, categoria e lista de venda (todas as listas voltam vazias).
  Cada uma tem o seu POST em `/Familia/...`.
- O `POST /api/v1/Produto` **sem `idProduto`** foi aceito (201) e a API escolheu o produto 17, logo depois do 16
  ([testes-postman/consinco_post_CadastrosEstruturaisAPI_produto_sem_id.txt](testes-postman/consinco_post_CadastrosEstruturaisAPI_produto_sem_id.txt)).
  A API exige `processoFabricacao`, embora a especificação diga que é opcional: sem ele dá 400
  ([testes-postman/consinco_post_CadastrosEstruturaisAPI_produto_erro.txt](testes-postman/consinco_post_CadastrosEstruturaisAPI_produto_erro.txt)).
  Vai `S` (nenhum processo de produção).

- Os POSTs que completam a família e o produto foram aceitos (201) e conferidos no GET da família 112
  ([testes-postman/consinco_post_CadastrosEstruturaisAPI_familia-produto-completo.txt](testes-postman/consinco_post_CadastrosEstruturaisAPI_familia-produto-completo.txt)):
  - `POST /Familia/embalagem`: UN, quantidade 1, pesos e medidas 0, status A.
  - `POST /Familia/divisao`: divisão 1, comprador 1, tributação 999, finalidade R, abastecimento L,
    `fatorAtendimento` 1, `margemLucroDivisao` 0 e **`codOrigemTrib` = 0** já no POST (sem o PATCH da origem).
  - `POST /Familia/lista-venda`: lista 1 com status A.
  - `POST /Produto/produto-codigo`: um código por chamada (`I` com N e `B` com S, ambos 900000017).
  - `POST /Familia/vinculo-fornecedor`: fornecedor 1 com `principal` = S (pede o `idFornecedor`, não o CNPJ).

**Implementado (20/11/2026).** O parâmetro `cadastro_produto_api` alterna entre `smprodutos` (padrão) e `estruturais`.
O método usado fica na coluna `metodo_cadastro` da auditoria. A ordem e as regras estão em
`app/importacao/estruturais.py`. O que o C5Facil usa e ainda não foi testado no Postman:

- `idFamiliaImportacaoERP` e `idProdutoImportacaoERP` com o id do VF no POST da família e do produto. São esses campos
  que permitem achar de novo uma família ou um produto cuja resposta se perdeu.
- `GET /api/v1/Familia?IdFamiliaImportacaoErp=N` e `GET /api/v1/Produto?IdProdutoImportacaoErp=N`. O C5Facil confere
  o campo na resposta, então, se o filtro for ignorado, ele não confunde as famílias. Mesmo assim, o filtro precisa
  funcionar para a conferência valer.
- `POST /api/v1/Familia/categoria`, só com `categoria_padrao` preenchido.
- A ordem dos POSTs. No teste de 20/11, o produto foi criado antes da embalagem. O C5Facil segue a ordem da tela:
  família, embalagem, divisão, categoria, fornecedor, lista, produto e códigos.

**Ainda para testar:**

1. Na tela do Consinco, comparar o produto 17 (família 112, só CadastrosEstruturais) com o 16 (SMProdutos):
   o SMProdutos pode gravar mais coisas (produto por empresa, situação de compra e venda, segmento). Ver também se o
   PDV acha o produto 17 pelo código 900000017. Desde 10/12/2026 o produto 17 é o ALCOOL COPERALCOOL BACFREE
   EUCALIPTO 500ML (VF 161879), reaproveitado pela tela: a comparação precisa de outro produto feito só pelo
   CadastrosEstruturais (ex.: um novo, com o parâmetro `cadastro_produto_api` = estruturais).
   - Segmento (30/11/2026,
     [testes-postman/consinco_get_SMProdutosAPI_produto16_empresa_segmento.txt](testes-postman/consinco_get_SMProdutosAPI_produto16_empresa_segmento.txt)):
     nenhuma rota de gravação de família ou produto tem campo de segmento (só o POST de preço tem `nroSegmento`).
     O produto 16 aparece no segmento 1 (SUPERMERCADO), mas não vale como prova: o 16 e o 17 foram alterados
     depois pela tela do Consinco. A divisão 1 tem os segmentos 1 (SUPERMERCADO) e 2 (ECOMMERCE).
   - Produto 113 (feito todo pelo C5Facil em 26/11/2026, família nova 177): `produtos-empresa` e
     `embalagens-venda-produtos` com segmento 1 e 2 voltam 200 com lista vazia, e na tela os dois segmentos estão
     desativados. O preço dele deu 400 "Produto escolhido não tem vínculo com a empresa/segmento escolhida ou está
     inativa para venda" (auditoria 369).
   - Pela auditoria, até 26/11 13:16 o preço entrava logo depois do produto, mesmo em família nova (produtos 100 e
     106). Desde 26/11 17:32 (produto 108), o produto de família nova fica sem segmento e o preço só entra depois que
     alguém ativa o segmento na tela (a nova tentativa dá certo segundos ou dias depois). Produto em família
     existente continua entrando com o segmento. O POST do produto do 106 e o do 113 são iguais, fora descrição,
     códigos e embalagens; então algo mudou do lado do Consinco nessa tarde. O segmento 2 (ECOMMERCE) foi criado
     em 26/11/2026: desde então, o produto de família nova não fica ativo em nenhum dos dois segmentos. Perguntar à
     TOTVS ou ao consultor como o Consinco escolhe os segmentos em que o produto novo nasce ativo, agora que a divisão
     1 tem dois, e se dá para voltar a ativar sozinho (pelo menos no SUPERMERCADO). Para comparar os dois segmentos,
     ler `GET .../CadastrosEstruturaisAPI/api/v1/Empresa/empresa-segmento`.
2. `POST /Familia/categoria` (hoje a categoria fica fora da importação; só se a equipe quiser).
3. Opcional: o valor atual das sequências, com o DBA
   (`select sequence_name, last_number, cache_size from user_sequences where sequence_name like 'S_SEQ%'`).

## Ativar o produto na empresa/segmento pela API (rotas novas, a testar)

Em 23/12/2026 a equipe achou no TDN a rota `/api/v1/Produto/produto-empresa/{seqProduto}/{nroEmpresa}`
([página 1157535752](https://tdn.totvs.com/pages/viewpage.action?pageId=1157535752), atualizada no mesmo dia; o site
não abre para leitura automática). Ela não está em nenhuma especificação de `docs/apis` (CadastrosEstruturais
26.07.020). Suposição da equipe, não confirmada: vem na versão 27.01, em 2027.

A documentação nova traz também `/CadastrosEstruturaisAPI/api/v1/Produto/produto-empresa/status`, que não existe na
instância atual (informado pela equipe em 23/12/2026) nem na especificação 26.07.020. Pelo nome, é a candidata mais
direta para ativar a venda, mas o método, o corpo e o efeito no segmento também são desconhecidos.

**Por que interessa:** o produto de família nova nasce sem segmento ativo, e o preço é recusado até alguém ativar na
tela. Em 23/12/2026, a última tentativa de gravar o preço tinha sido recusada por isso em 167 produtos (alguns podem
ter sido ativados depois).

**Falta saber**, das duas rotas: o método e o corpo; se muda o status de venda ou só o de compra (o índice de APIs do
TDN cita "Alteração do Status de Compra do Produto por Empresa - PUT"); se alcança o segmento, já que o caminho da
primeira só tem produto e empresa; se os campos não enviados ficam como estão.

**Teste**, quando as rotas existirem na instância (começar pela `status`, se o corpo dela tiver segmento ou venda),
com um produto só, inativo nos segmentos (em 23/12/2026, o 254, família 252, tinha o preço recusado por isso; conferir
antes, pode ter sido ativado na tela):

1. Guardar o "antes", só com leituras:
   - `GET /CadastrosEstruturaisAPI/api/v1/Produto/produto-empresa/254/1` (se a rota aceitar GET);
   - `GET /SMProdutosAPI/api/v4/produtos/produtos-empresa?modelo.idProduto=254` (`StatusCompra`, `StatusVenda`);
   - `GET /SMProdutosAPI/api/v4/produtos/embalagens-venda-produtos?modelo.idProduto=254&modelo.segmento=1`, e com `2`
     (lista vazia = inativo no segmento).
2. Uma gravação só, com o corpo da especificação da versão nova. Se falhar ou não responder, repetir as leituras antes
   de tentar de novo.
3. Repetir as leituras. Só serve se o produto aparecer nos segmentos 1 e 2 e o resto ficar igual.
4. Gravar o preço dele pelo C5Facil, que é a prova final.

Se funcionar, a ativação pode virar um passo depois do produto, com a aprovação do operador e a lista de segmentos em
parâmetro. Até lá, a ativação é pela tela.

## Gravação de preço no Consinco — resolvido (24/11/2026): o POST grava o preço base

A rota é `POST /PrecificacaoAPI/api/v1/Preco/inclusao-preco-simples` (especificação em
[apis/api_consinco_precificacaoapi.json](apis/api_consinco_precificacaoapi.json)). Corpo usado:

```json
[{"nroLinha": 1, "nroEmpresa": 1, "nroSegmento": 1, "seqProduto": 14, "qtdEmbalagem": 1,
  "preco": 7.00, "motivoAltManual": "SINCRONIZACAO C5FACIL"}]
```

O Consinco tem dois preços:

- **preço base**: é o que o POST da PrecificacaoAPI grava. Só vale a partir do dia seguinte;
- **preço praticado**: é o de venda, que vale na hora e é o que o `GET precos-produtos` mostra.

Uma rotina do servidor, uma vez por dia, transforma o preço base em preço praticado. Para fazer na hora, pela tela do
Consinco: **Preço › Atacado/Varejo › Geração de Preço** e depois **Preço › Atacado/Varejo › Validação de Preço**.

Por isso, logo depois do POST o `GET precos-produtos` ainda mostra o preço antigo (ou 0,00 em produto novo): o preço
base não foi gerado e validado ainda. Foi o que aconteceu no produto 11 (teste de 03/11/2026,
[testes-postman/consinco_post_PrecificacaoAPI_inclusao-preco-simples.txt](testes-postman/consinco_post_PrecificacaoAPI_inclusao-preco-simples.txt)).
No produto 14 (23/11/2026,
[testes-postman/consinco_post_PrecificacaoAPI_inclusao-preco-simples_produto14.txt](testes-postman/consinco_post_PrecificacaoAPI_inclusao-preco-simples_produto14.txt))
o preço de R$ 7,00 apareceu na tela depois da geração e validação.

Como o C5Facil trata isso (`precos_gravacao = precificacao`):

- a tela de comparação explica que o C5Facil grava o preço base e como ele vira preço de venda;
- depois de gravar, se o preço de venda ainda é outro, avisa "Preço base R$ X gravado… O preço de venda ainda mostra…";
- durante `precos_aguardar_horas` (48) depois do envio, o mesmo preço não é mandado de novo: na comparação o item
  aparece como "Gravado", com o aviso de que espera a geração e validação, e uma gravação do mesmo valor não sai;
- passado esse tempo, ou se o preço do VF mudou, o item volta para revisão com o aviso do envio anterior (data,
  usuário, registro), e o operador decide.

Ainda em aberto: a rotina diária nunca aplicou o registro do produto 11 (em 19/11, 16 dias depois, continuava 0,00).
Talvez o produto, criado pelo Postman antes da lista de venda da família, não entre na geração. Se acontecer com produto
criado pelo C5Facil, procure o registro (`seqLogPreco`) na Geração de Preço.

## Fornecedor que já existe como pessoa

Pela API não há rota para transformar uma pessoa existente em fornecedor. Quando o CNPJ já existe como pessoa,
a tela de revisão avisa e o operador escolhe:

- cadastrar o fornecedor pela tela do Consinco;
- ou excluir a pessoa no Consinco para o C5Facil criar o fornecedor.

O C5Facil nunca exclui nada. Se aparecer uma rota para isso, ela entra em `app/importacao/fornecedor.py`.

## EAN que já é de outro produto no Consinco (09/12/2026) — decidido em 10/12/2026

**O caso:** um produto foi cadastrado à mão na tela do Consinco, sem o código de transição (`I`), mas com o mesmo EAN do
produto que vai ser importado. O C5Facil acha o produto só pelo `I`, então não reconhecia esse produto.

**Decisão da equipe:** o item entra como **Inconsistente**, com a causa, e o operador resolve na tela do Consinco. Não há
parâmetro: o conflito sempre impede a gravação. O C5Facil não grava nem corrige nada no produto que já está lá.
- **Se for o mesmo produto:** inclua nele o código de transição (tipo `I`, o id do VF). Na conferência seguinte o item
  fica Migrado.
- **Se não for:** tire o EAN do produto errado. Na conferência seguinte o item volta para A migrar.

**Como ficou** (`ean_em_outro_produto` em `app/importacao/servico.py`, pela consulta `codigos_de_acesso`, código exato):
1. **Ao preparar** (lista e Importação manual): o produto que não está no Consinco pelo `I` tem cada EAN procurado lá.
2. **No "Conferir no Consinco" da lista e ao abrir a proposta:** confere de novo, também os itens A migrar.
3. **Ao aprovar:** confere os EANs da tela e recusa a aprovação. Assim o `estruturais` não cria família e produto sem o
   EAN, e o `smprodutos` não leva a recusa do Consinco (testado em 10/12/2026: 400 com ORA-00001, POST desfeito; veja
   "Confirmado no Postman"). Um cadastro pelo `estruturais` já começado continua com a conferência de cada código antes
   do POST dele.
4. **Se o Consinco recusar assim mesmo** por código repetido (`MAP_PRODCODIGOPK`): o C5Facil procura qual é. EAN vira
   Inconsistente; outro código fica Recusado, com o código e o produto dono dele.

## Produto 23 com o código de transição errado (24/11/2026) — corrigido

O produto 23 (CHA CAVALINHA ESTAR BEM 15G, VF 245722) foi importado digitando `00000000245722`, como sai no relatório
do VF. O VF acha o produto assim, e o C5Facil gravou o código de transição com os zeros: `I = 00000000245722`, quando
deveria ser `245722`. Foi o único (auditoria 28). O C5Facil já foi corrigido: o código digitado vira o id que o VF
devolve, e a consulta pelo `I` também tenta o id com zeros, para não duplicar este produto.

Corrigido pela tela do Consinco em 24/11/2026: o código de transição do produto 23 agora é `245722`. A consulta
pelo `I` com zeros ficou como proteção. O preço base que foi para ele (registro 52) está na auditoria como
`preco:00000000245722`; uma nova comparação do 245722 não reconhece esse envio, então confira na Geração de Preço
antes de gravar de novo.

## Decisões da equipe

- **Família** (24/11/2026): as informações de família do VF são ignoradas por completo. No VF ela só agrupa produtos
  parecidos e não é a família do Consinco. A família nova leva o nome igual à descrição completa do produto (o campo
  acompanha a descrição na tela). Para usar uma família que já existe, o operador digita o número ou procura pelo nome.
  O parâmetro `familia_agrupar_pela_origem` saiu; se ainda estiver no banco, não aparece em Configurações.
- **Descrição completa** (25/11/2026): o Consinco monta a descrição completa do produto com o nome da família + o
  complemento e ignora a que vem no POST. O campo saiu da tela: a família nova vem com a descrição do VF (até 35
  caracteres) e a tela mostra como a descrição vai ficar. O C5Facil continua mandando `descricaoCompleta` montada do
  mesmo jeito, porque o POST do CadastrosEstruturais exige o campo (até 50 caracteres); na família existente, lê o nome
  dela no Consinco ao aprovar (e recusa se o número não existe). Ainda não conferido se o Consinco junta com espaço.
- **Preço na importação** (24/11/2026): a proposta traz o preço de venda do VF (`precoVenda1` da loja
  `precos_loja_vf`) num campo editável, obrigatório. Ele vai pelo `inclusao-preco-simples` logo depois do produto
  (nos dois métodos de cadastro), como preço base. Se falhar, o produto fica gravado com aviso e o botão
  "Completar o cadastro" tenta de novo, depois de consultar o preço de venda e os envios recentes. Com
  `precos_gravacao = indisponivel`, a importação não leva preço.
- **Sincronização de preços por lista** (24/11/2026): o operador cola os códigos (código do produto no VF ou código
  auxiliar, como na importação), em vez de comparar tudo o que foi migrado. Cada código é procurado no Consinco pelo
  código de transição; se não for, pelo código auxiliar no VF (e, para produto do Consinco sem código de transição,
  pelo mesmo código de barras). A lista mostra todos os códigos: preço igual, diferente, sem preço no VF, não achado ou
  repetido.
- **Categoria (árvore mercadológica)**: fica fora da importação de propósito. A árvore atual é a padrão do Consinco; a
  equipe vai montar à mão até 3 níveis parecidos com seção › grupo › subgrupo do VF. Depois disso dá para criar uma
  equivalência de subgrupo do VF → categoria do Consinco.
- **Marca**: não é usada. Vai sempre a marca do parâmetro `marca_padrao` (1 = SEM MARCA), salvo equivalência cadastrada.
- **Códigos de venda**: todo código auxiliar do VF da unidade (EAN ou LITERAL) vai como `E` com `IndUtilVenda = S`.
  Sem nenhum, o código do VF vai também como código interno, com `S`, para o produto vender no caixa.
- **EAN de outro produto** (10/12/2026): o produto que não está no Consinco pelo código de transição, mas tem um EAN
  que já é de outro produto de lá, fica Inconsistente, com a causa. O operador resolve na tela do Consinco; o conflito
  sempre impede a gravação (veja "EAN que já é de outro produto no Consinco").
- **Código no fornecedor** (30/11/2026): a `referencia` do fornecedor principal no VF vem no campo "Código no
  fornecedor" da proposta e vai como `TipoCodigo F`, pelo `produto-codigo` do CadastrosEstruturais nos dois métodos
  (veja "Ainda para testar no Postman", item 6).
- **IPI conforme NCM** (09/12/2026): o cadastro continua pelo método `smprodutos`, e a equipe muda o IPI conforme NCM
  para `N` na tela do Consinco, família por família. Na 26.07, a API recusa o PATCH do campo (item 9 de "Ainda para
  testar no Postman"), e o método `estruturais` não foi adotado por isso. Depois de corrigir na tela, o botão
  "Completar o cadastro" confere a família e marca o passo como feito.
- **Ainda fora da importação**: os códigos de caixa (código auxiliar com fator maior que 1, que pede uma embalagem com
  essa quantidade). Eles aparecem só em "Outros códigos", junto com os códigos que têm letras.
