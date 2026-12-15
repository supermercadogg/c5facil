# Lista de importação

Desenho da lista que guarda, dentro do C5Facil, o que deve ser migrado do Varejo Fácil e o que já foi. Combinado com a
equipe em 10/12/2026 e implementado no mesmo dia (`app/lista/`, `app/web/lista.py`, telas
`templates/importacao/lista.html`).

**Mudança de 15/12/2026, por decisão da equipe:** a planilha de revisão e o grupo de família foram desativados, porque
não ficaram práticos no uso. Agora os marcados geram um lote de importação, igual ao da Importação manual (veja
[Gerar lote de importação](#gerar-lote-de-importação)). O desenho antigo está no histórico deste arquivo no git.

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
- **Migrar vários gera um lote de importação** com os itens marcados (desde 15/12/2026; antes, uma planilha).
- **Aprovação por item:** cada produto do lote é aprovado na proposta dele. A regra "não existe
  gravação em lote sem aprovação item a item" fica como está.
- **Vários produtos na mesma família:** o operador aprova o primeiro com família nova e, nos outros, escolhe "Família
  existente" e procura pelo nome (desde 15/12/2026; antes, o grupo de família).
- **Item migrado não sai da lista:** o botão "Deletar" é bloqueado para ele. A lista também é o registro do que já foi.
- **O `main` perde o `max-width: 1200px`** (`app/static/estilo.css`), para a lista usar a tela toda.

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

O lote gerado pelos marcados é outro, do tipo `importacao`, com propostas próprias. A lista continua com uma proposta por
produto, e fica em dia pelo `marcar_na_lista` quando o lote grava o produto ou o acha no Consinco.

**Campo `rascunho` na proposta** (JSON): era o que o operador editava na planilha. Hoje nada grava nele; fica para as
sugestões da Análise cadastral.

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
- **Por um lote de importação** (gerado da lista ou da Importação manual): quando ele grava um produto que está na lista,
  ou o acha já cadastrado no Consinco, a linha da lista passa a Migrado na hora.

## Adicionar e deletar

- **"Adicionar códigos":** a mesma caixa de hoje, com a mesma leitura (`ler_chaves`).
  - Um código que já está na lista não entra de novo, e a tela avisa quantos eram.
  - O que só se mostra repetido depois da leitura do VF (um EAN de um produto que já está na lista) é ignorado: sai
    da lista na preparação, e o resto segue (desde 10/12/2026; antes ficava "Repetido na lista").
- **"Deletar":** tira os itens marcados da lista, só no C5Facil. Nunca mexe no Consinco nem no VF. Pede confirmação com
  a quantidade. Fica bloqueado para:
  - item Migrado;
  - item com escrita em andamento ou incerta (Gravando…, Conferir antes de tentar de novo);
  - cadastro pelo `estruturais` já começado, porque parte dele já está no Consinco.
- A auditoria das tentativas de gravação continua depois de deletar: ela não depende da proposta.

## Tela da lista

- **Funcionamento:** igual à Listagem de produtos e famílias (`/listagem`). Os dados vêm em JSON, e busca, filtros,
  ordenação e páginas ficam no navegador.
- **Colunas do quadro "Como está no Varejo Fácil":** código, descrição, descrição reduzida, códigos de barras, unidade,
  balança, NCM, CEST, PIS, COFINS, natureza da receita, fornecedor, preço, código interno, fora de linha, data de
  inclusão e data de alteração.
- **Colunas a mais:** situação, produto e família no Consinco, quando foi lido do VF, e quem adicionou e quando. A
  "Família no Consinco" mostra o número e, embaixo, o nome (desde 14/12/2026), que vem da cópia do Consinco da Listagem;
  a família criada depois da última sincronização mostra o nome que o C5Facil mandou.
- **Seleção:** uma caixa por linha e "marcar todos os filtrados" (por exemplo, todos de um fornecedor).
- **Botões para os marcados:** Gerar lote de importação, Deletar, Conferir no Consinco e Ler de novo do VF.
- **Cada código abre a proposta de um item**, como hoje.

## Gerar lote de importação

Desde 15/12/2026, no lugar da planilha de revisão.

- **O que faz:** cria um lote com os códigos dos marcados, como se fossem colados na Importação manual, e abre a tela
  dele. O C5Facil lê de novo no VF (um item pode ficar semanas na lista, e o preço muda) e confere no Consinco.
- **Aprovação:** cada produto do lote vira uma proposta, revisada e aprovada na tela dela. Não há "aprovar todos".
- **Não entram no lote, com aviso na tela:**
  - os Migrados e os Não migrar (reabra antes, se for o caso);
  - os com gravação em andamento ou incerta (Gravando…, Conferir antes de tentar de novo);
  - cadastro pelo `estruturais` já começado, que termina pela proposta dele: outro lote criaria a família em dobro.
- **Limite:** 1000 itens por lote, o que a tela do lote mostra.
- **Onde achar depois:** em "Lotes anteriores", na Importação manual (os 20 mais recentes).
- **Aprovar sem lote:** o código na lista continua abrindo a proposta do item, que também pode ser aprovada ali.

## Análise cadastral

A lista é a entrada do módulo. Os dados do VF já ficam em cada item (`dados_fonte`), e é deles que sai a impressão
digital para não reprocessar. As sugestões (nome, família) vão para o `rascunho`, e o operador revisa na
proposta. Nenhuma decisão de [analise-cadastral.md](analise-cadastral.md) muda.
