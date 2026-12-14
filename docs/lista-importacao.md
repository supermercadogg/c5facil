# Lista de importação

Desenho da lista que guarda, dentro do C5Facil, o que deve ser migrado do Varejo Fácil e o que já foi. Combinado com a
equipe em 10/12/2026 e implementado no mesmo dia (`app/lista/`, `app/web/lista.py`, telas
`templates/importacao/lista.html` e `revisao.html`).

## Por quê

Hoje a planilha com os códigos é colada em Importação › Varejo Fácil a cada rodada. Em 10/12/2026 eram 166 listas, com
2.990 códigos diferentes, e 2.511 deles colados em mais de uma lista. A Lista de importação guarda cada produto uma vez
só, com a situação dele, e é a entrada do módulo de [Análise cadastral](analise-cadastral.md).

## Decisões

- **Menu:** Importação › Varejo Fácil › Listagem (a Lista de importação) e Importação › Varejo Fácil › Importação
  manual (a tela de hoje, sem mudança).
- **Os produtos entram só colando códigos**, como hoje: id do VF, EAN ou LITERAL, com ou sem zeros na frente.
- **Cada linha mostra o quadro "Como está no Varejo Fácil"** da proposta, lido do VF ao adicionar.
- **"Migrado" vem sempre do Consinco** (código de transição `I`), nunca da planilha.
- **Caixa de seleção em cada linha**, para migrar ou deletar vários de uma vez.
- **Migrar vários abre uma planilha** com os itens marcados, editável linha a linha.
- **Aprovação por linha:** cada linha tem o seu botão "Aprovar", que grava só aquele produto. A regra "não existe
  gravação em lote sem aprovação item a item" fica como está.
- **Vários produtos na mesma família nova:** o primeiro cria a família e os outros entram nela (ver
  [Grupo de família](#grupo-de-família)).
- **Item migrado não sai da lista:** o botão "Deletar" é bloqueado para ele. A lista também é o registro do que já foi.
- **O `main` perde o `max-width: 1200px`** (`app/static/estilo.css`), para a lista e a planilha usarem a tela toda.

## Menu e endereços

- **Importação › Varejo Fácil › Listagem:** `/importacao/varejo-facil/lista`, com o título "Lista de importação".
- **Importação › Varejo Fácil › Importação manual:** `/importacao/varejo-facil/manual`. O endereço antigo
  (`/importacao/varejo-facil`) leva para ela. As listas antigas, com os itens ainda pendentes, continuam abertas por lá.
- **Importação › Sincronização de preços:** sem mudança.
- **Notas fiscais de entrada (XML):** o quadro da pasta de XMLs vai para a Lista de importação. A pasta continua sendo
  lida depois de cada preparação, nas duas telas.

## Onde a lista fica guardada

A lista é um **lote permanente** (`lote.tipo = "lista"`), um por fonte, e cada produto é uma `proposta` dele. Assim ela
reaproveita, sem mudança:

- **A preparação em segundo plano** (`preparar_lote`): lê o VF, confere o Consinco pelo `I`, troca o EAN ou o código com
  zeros pelo id do VF, e tem o "Continuar preparação".
- **Um código por lote** (`UniqueConstraint(lote_id, chave_fonte)`): o mesmo produto não entra duas vezes na lista.
- **O fluxo de um item:** a tela da proposta, `aprovar_e_gravar`, a auditoria, o "Completar o cadastro" e o
  `estruturais` que continua de onde parou.

A alternativa, uma tabela `lista_item` que criaria um lote a cada "Migrar", foi descartada: guardaria a situação em dois
lugares que precisam ficar iguais.

**Campo novo na proposta: `rascunho`** (JSON), com o que o operador editou e ainda não aprovou. Quem sai da planilha não
perde o que editou. É também onde fica o grupo de família e onde a Análise cadastral vai deixar as sugestões dela.

## Situações na lista

| Na lista | Situação da proposta |
|---|---|
| A migrar | `pendente` |
| Migrado | `gravado` (pelo C5Facil) ou `ja_cadastrado` (já estava no Consinco), com o número do produto e da família |
| Migrado, falta completar | `gravado`, com ajuste pendente (origem, IPI, natureza, lista de venda, código F ou preço) |
| Não está no VF | `nao_encontrado` |
| Inconsistente | `inconsistente` (não está no Consinco pelo `I`, mas um EAN dele já é de outro produto de lá; o operador resolve na tela do Consinco e clica em "Conferir no Consinco"). Desde 10/12/2026 |
| Gravando…, Recusado pelo Consinco, Conferir antes de tentar de novo | como hoje |
| Não migrar | `rejeitado`, com "Reabrir" |

"Migrado, falta completar" vai pegar quase todo produto de família nova pelo `smprodutos`, por causa do IPI conforme
NCM, até ele ser corrigido na tela do Consinco (veja "Decisões da equipe" em [pendencias.md](pendencias.md)). O filtro
mostra à equipe o que ainda falta.

O que já está no Consinco ao entrar na lista também é lido no Varejo Fácil, depois da preparação, para a lista mostrar
os dados dele (a preparação comum não lê a origem do que já existe).

A lista fica em dia com o Consinco de três formas:

- **Ao adicionar:** cada código é conferido no Consinco pelo `I`, como na preparação de hoje.
- **Botão "Conferir no Consinco":** confere de novo os itens marcados, para pegar o que foi cadastrado por fora (pela
  Importação manual ou pela tela do Consinco). Desde 14/12/2026 confere também os migrados: se o código de transição
  saiu do produto na tela do Consinco, o item volta a "A migrar" (ou fica Inconsistente, se um EAN dele ainda está
  noutro produto); se foi para outro produto, a linha passa a mostrar esse. Abrir a proposta faz a mesma conferência.
- **Pela Importação manual:** quando ela grava um produto que está na lista, a linha da lista passa a Migrado na hora.

## Adicionar e deletar

- **"Adicionar códigos":** a mesma caixa de hoje, com a mesma leitura (`ler_chaves`).
  - Um código que já está na lista não entra de novo, e a tela avisa quantos eram.
  - O que só se mostra repetido depois da leitura do VF (um EAN de um produto que já está na lista) é ignorado: sai
    da lista na preparação, e o resto segue (desde 10/12/2026; antes ficava "Repetido na lista").
- **"Deletar":** tira os itens marcados da lista, só no C5Facil. Nunca mexe no Consinco nem no VF. Pede confirmação com
  a quantidade. Fica bloqueado para:
  - item Migrado;
  - item com escrita em andamento ou incerta (Gravando…, Conferir antes de tentar de novo);
  - cadastro pelo `estruturais` já começado, porque parte dele já está no Consinco;
  - líder de um grupo com membros ainda não migrados: o C5Facil pede para escolher outro líder antes.
- A auditoria das tentativas de gravação continua depois de deletar: ela não depende da proposta.

## Tela da lista

- **Funcionamento:** igual à Listagem de produtos e famílias (`/listagem`). Os dados vêm em JSON, e busca, filtros,
  ordenação e páginas ficam no navegador.
- **Colunas do quadro "Como está no Varejo Fácil":** código, descrição, descrição reduzida, códigos de barras, unidade,
  balança, NCM, CEST, PIS, COFINS, natureza da receita, fornecedor, preço, código interno, fora de linha, data de
  inclusão e data de alteração.
- **Colunas a mais:** situação, grupo de família (ver [Grupo de família](#grupo-de-família)), produto e família no Consinco,
  quando foi lido do VF, e quem adicionou e quando.
- **Seleção:** uma caixa por linha e "marcar todos os filtrados" (por exemplo, todos de um fornecedor).
- **Botões para os marcados:** Migrar, Deletar, Conferir no Consinco e Ler de novo do VF.
- **Cada código abre a proposta de um item**, como hoje.

## Planilha de revisão ("Migrar selecionados")

- **Antes de abrir:** relê do VF e confere no Consinco os itens marcados, em segundo plano e mostrando o andamento. Um
  item pode ficar semanas na lista, e o preço muda.
- **Limite:** 50 itens por vez. Um grupo de família conta inteiro.
- **Uma linha por produto e uma coluna por campo editável** da proposta de hoje (`CAMPOS` em `app/web/importacao.py`).
  - O valor do VF aparece junto de cada campo.
  - Os avisos ficam na linha: NCM que não existe, natureza a escolher, fornecedor não cadastrado.
  - A primeira coluna fica parada, e o resto rola para o lado.
- **"Preencher a coluna":** copia um valor para as linhas marcadas (CST, NCM, fornecedor, preço…).
- **Detalhes de cada linha:** abrem ao lado com o quadro do VF e as notas dos fornecedores, as mesmas peças da proposta
  de hoje.
- **Exceções continuam na proposta de um item**, por um link na linha: cadastrar o fornecedor, "Completar o cadastro" e
  conferir uma gravação travada.
- **Edições não aprovadas** ficam no `rascunho`, salvas ao sair de cada campo. Só o banco do C5Facil; nada vai ao
  Consinco.

### Aprovação

- **Cada linha tem "Aprovar" e "Não migrar".** "Aprovar" grava só aquela linha, com as mesmas conferências de hoje:
  consulta o Consinco antes, reserva o item e registra na auditoria. Não há "aprovar todos".
- **O resultado aparece na própria linha:**
  - quando grava, a linha passa a Migrado, com o número do produto e da família;
  - quando o Consinco recusa ou falta algo, o erro aparece no campo daquela linha, e as outras continuam como estavam.

## Grupo de família

Produtos que vão para a mesma família nova, como os tamanhos de uma sandália ou os sabores de um suco.

- **Líder:** o produto que cria a família, como família nova, igual a hoje.
- **Membros:** os outros. Entram como família existente, com o número da família do líder. É o caminho que já existe
  hoje para família digitada pelo número (239 produtos gravados assim pelo `smprodutos` até 10/12/2026).
- **O líder pode ser um produto já migrado** numa rodada anterior: os novos entram na família dele.
- **O grupo fica no `rascunho` de cada membro**, como "mesma família do produto VF X" (nomes provisórios:
  `familia_modo = "grupo"` e `familia_de` = id do líder no VF).
- **A família nova continua sendo uma por produto** quando o operador não junta nada.

### Na lista

- **Coluna "Grupo de família":** "nova", "cria a família de 4 produtos", "na família do VF 2810 (aguardando)" ou
  "família 112". Fica vazia no item migrado, porque a família dele já está em "Família no Consinco" (desde 11/12/2026).
- **Coluna "Família no Consinco":** o número e, embaixo, em letra pequena, o nome (desde 14/12/2026). O nome vem da
  cópia do Consinco da Listagem; a família criada depois da última sincronização mostra o nome que o C5Facil mandou.
- **Ordem:** os produtos do grupo ficam juntos, o líder primeiro.
- **Ao migrar:** se um membro for marcado, o grupo inteiro vai para a planilha. Nunca aparece membro sem o líder.

### Na planilha

- **Juntar:** marcar as linhas e clicar em "Mesma família". O líder é o primeiro marcado, e dá para trocar. "Separar"
  desfaz.
- **Campos da família:** só o líder edita. Nos membros, aparecem copiados do líder, sem edição: nome da família, NCM,
  CEST, CSTs de PIS e COFINS, natureza da receita, balança e decimal, unidade, embalagem de compra e fornecedor.
- **Campos de cada produto:** complemento, descrição reduzida, códigos de barras, código no fornecedor e preço.
- **Aviso no membro** quando o VF dele tem NCM, CST, fornecedor, unidade ou embalagem de compra diferente do líder. O
  operador decide se o produto é mesmo da mesma família.
- **Sugestão ao juntar:** o nome da família sai das palavras iniciais que as descrições do VF têm em comum, e o
  complemento de cada produto é o que sobra, se couber em 15 caracteres. Por exemplo, "CHINELO HAVAIANAS TOP PRETO
  35/36" e "CHINELO HAVAIANAS TOP PRETO 37/38" dão a família "CHINELO HAVAIANAS TOP PRETO", com os complementos "35/36"
  e "37/38". É só uma sugestão, editável; a Análise cadastral melhora depois.

### Complemento obrigatório no grupo

No Consinco, a descrição completa é o nome da família mais o complemento. Dois produtos da mesma família com o
complemento vazio ou igual ficariam com a mesma descrição. Por isso, no grupo (líder e membros):

- **Na planilha:** o complemento é obrigatório e diferente entre os produtos do grupo.
- **Ao aprovar um membro:** o C5Facil procura no Consinco produto com a mesma descrição completa
  (`GET /api/v1/Produto?DescricaoCompleta=`), porque a família pode já ter produtos que vieram de fora da lista. A
  comparação é refeita do lado do C5Facil, como no `codigos_de_acesso`. Falta testar o filtro (ver
  [A testar no Postman](#a-testar-no-postman)).

### Ordem da gravação

1. **O líder grava primeiro**, como família nova, com os ajustes da família (origem, IPI, natureza e lista de venda).
2. **O "Aprovar" dos membros fica travado**, com "Aguardando o produto X criar a família", até o líder estar Migrado.
3. **Ao aprovar um membro**, o C5Facil lê no Consinco o número e o nome da família, pelo código `I` do líder, e nunca do
   banco local. Daí em diante segue o caminho de família existente, que não refaz os ajustes da família.
4. **Se o líder não for migrado** (Não migrar, ou recusado sem conserto), o operador escolhe outro líder. Os membros
   nunca gravam sozinhos.
5. **No `estruturais`**, a família leva `idFamiliaImportacaoERP` = id do líder no VF, como já acontece.

### Código no fornecedor nos membros

Hoje o código F só vai com família nova. Num grupo, cada tamanho ou sabor tem a sua referência no fornecedor, e é por
ela que o Consinco acha o produto na nota.

- **O membro também leva o F**, na embalagem de compra da família, quando o fornecedor principal dele no VF é
  fornecedor da família no Consinco. Isso é lido no Consinco ao aprovar.
- **Se não for**, o campo mostra um aviso e o F não vai.
- **Família existente digitada pelo número:** a mesma conferência passa a valer para ela.

## Regras do CLAUDE.md que mudaram

- **"Família nova = uma por produto":** continua sendo o padrão. O grupo é escolha do operador, ou uma sugestão da
  Análise cadastral que ele aceita.
- **"Código no fornecedor só com família nova":** passa a valer também para membro de grupo e para família existente,
  com a conferência acima.
- **Complemento ("vazio não vai"):** no grupo, passa a ser obrigatório.
- **Mapa e telas:** a Importação manual muda de endereço, e as colunas novas ganham entrada em `app/web/campos_api.py`.

## Análise cadastral

A lista é a entrada do módulo. Os dados do VF já ficam em cada item (`dados_fonte`), e é deles que sai a impressão
digital para não reprocessar. As sugestões (nome, família, grupo) vão para o `rascunho`, e o operador revisa na
planilha. Nenhuma decisão de [analise-cadastral.md](analise-cadastral.md) muda.

## A testar no Postman

Também em "Ainda para testar no Postman" de [pendencias.md](pendencias.md).

- **`GET .../CadastrosEstruturaisAPI/api/v1/Produto?DescricaoCompleta=...`:** o filtro funciona? É pela descrição
  exata ou por "contém"? Teste com a descrição completa de um produto que existe e com um pedaço dela.
- **Descrição completa repetida:** o Consinco recusa um produto novo numa família que já tem outro com o mesmo
  complemento (ou os dois sem complemento)? Se aceitar, a conferência do C5Facil é a única proteção.
