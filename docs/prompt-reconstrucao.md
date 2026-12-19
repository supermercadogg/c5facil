# Prompt para reconstruir o C5Facil em outra stack

Copie tudo a partir de "INÍCIO DO PROMPT" e cole na outra IA. Antes, troque o trecho entre colchetes em
"Stack escolhida" pelas tecnologias que você quer usar.

Anexe junto, nesta ordem de importância:

1. As skills `skills/consinco/` e `skills/varejofacil/`: o comportamento real das APIs, com o grau de certeza de cada
   fato.
2. `docs/analise-cadastral.md` e `docs/lista-importacao.md`: o desenho desses dois módulos e as decisões da equipe.
3. `docs/apis/`: as especificações oficiais (são grandes; mande só se a IA aceitar arquivos desse tamanho).
4. `docs/testes-postman/`: requisições e respostas reais, para a IA copiar o formato.

O prompt não tem host, senha, chave nem nome de pessoa. Não anexe o `.env`.

---

INÍCIO DO PROMPT

# Reconstruir o C5Facil

Você vai me ajudar a reconstruir uma aplicação web que já existe e funciona em produção, usando outra stack. Abaixo
está tudo o que ela faz, as regras que não podem ser quebradas e o que aprendemos sobre as APIs. Os arquivos anexos
trazem os detalhes das APIs; quando este texto e um anexo divergirem sobre uma API, vale o anexo marcado como
**Confirmado**.

## Stack escolhida

[DESCREVA AQUI: linguagem, framework web, banco de dados, como vai rodar (ex.: containers), biblioteca de testes.]

Requisitos que a stack precisa atender: servidor web com telas renderizadas no servidor ou SPA simples; banco
relacional com campos JSON; cliente HTTP assíncrono ou com fila de tarefas; tarefas em segundo plano com andamento
visível na tela; testes automatizados que simulem as APIs externas sem chamá-las.

## Como quero que você trabalhe

1. Leia tudo antes de escrever código. Depois, me mande: o plano em fases (seção "Ordem de entrega"), o modelo de dados
   na stack escolhida e a lista de dúvidas. Espere minha resposta antes de começar.
2. Não invente comportamento de API. Se um anexo marca algo como **Não testado** ou **Só na documentação**, trate como
   incerto: isole numa função, avise e proponha um teste no Postman.
3. Entregue cada fase com testes que simulam o Consinco e o Varejo Fácil (nunca chame as APIs reais nos testes).
4. Telas, mensagens e código em português. Telas sem jargão de sistema. Mensagens de erro dizem o que aconteceu e o que
   o operador deve fazer.
5. Arquivos que serão abertos no terminal por SSH (variáveis de ambiente, configuração de containers, scripts) ficam só
   em ASCII: sem acentos nem cedilha, nem nos comentários.

## O que a aplicação é

O C5Facil ajuda a equipe de um supermercado a migrar o cadastro de produtos do sistema antigo, o **Varejo Fácil (VF)**,
para o ERP novo, o **Consinco** (TOTVS). Ele lê do VF, monta uma proposta de cadastro para cada produto, o operador
confere e ajusta na tela, e o C5Facil grava no Consinco pelas APIs só o que foi aprovado. Também compara e sincroniza
preços, mantém uma cópia do catálogo do Consinco para consulta, lê os XMLs das notas fiscais de entrada para conferir
dados do fornecedor e aponta problemas no cadastro (Análise cadastral).

Usuários: poucos operadores da equipe de cadastro, ao mesmo tempo. Volume: alguns milhares de produtos.

## Regras invioláveis

1. **Nada é gravado no Consinco sem aprovação do operador.** Cada item aparece numa tela com a proposta em campos
   editáveis; o operador ajusta, aprova ou rejeita, e grava-se exatamente a versão aprovada. Não existe gravação em
   lote sem aprovação item a item. Única exceção, decidida pela equipe: nas telas de preço, uma caixa "marcar todos"
   marca os preços que podem ser gravados no filtro atual, e o botão pede confirmação com a quantidade.
2. **O Consinco é a verdade.** Consulte o Consinco antes de decidir. O banco local guarda só fluxo de trabalho (lotes,
   propostas, auditoria, configuração) e nunca é fonte de cadastro. Exceções: a cópia do catálogo (só para telas de
   consulta, nomes de família e Análise cadastral) e o índice das notas fiscais (só para mostrar e sugerir). Nenhuma
   decisão de gravação lê delas.
3. **Fontes externas são somente leitura.** O cliente do VF bloqueia tudo que não for GET (exceto o login). A pasta de
   XMLs é montada só para leitura: nunca altere, mova ou apague um XML.
4. **Nada é apagado automaticamente**, nem no Consinco nem no VF. Não use rotas DELETE.
5. **Escrita nunca é repetida às cegas.** Depois de qualquer falha ou resposta incerta (timeout, queda), consulte o
   Consinco pelo código de transição (tipo `I`) antes de tentar de novo. O cliente HTTP repete só leituras, nunca
   escritas.
6. **Toda escrita é auditada** numa tabela `auditoria`: usuário, sistema, método, rota, referência, payload, código
   HTTP, resposta, erro e método de cadastro. A auditoria é gravada antes do envio e completada com a resposta.
7. **Decisão de negócio fica em configuração** (tabelas `parametro` e `equivalencia`), não no código.

## Conceitos

- **Código de transição:** o produto no Consinco recebe um código do tipo `I` igual ao id do produto no VF, sem zeros
  à esquerda. É a chave entre os sistemas: "já migrado" = existe produto no Consinco com esse `I`.
- **Família (Consinco):** guarda nome (até 35 caracteres), NCM, CEST, CSTs de PIS/COFINS, natureza da receita, marca,
  divisão (com a tributação), embalagens, fornecedores e lista de venda. O produto pertence a uma família. A família do
  VF é ignorada por completo: não é lida.
- **Família nova** = uma por produto, com o nome igual à descrição do produto no VF cortada em 35 caracteres. Para
  vários produtos na mesma família, o operador aprova o primeiro com família nova e, nos outros, escolhe "Família
  existente".
- **Descrição completa:** o Consinco monta como nome da família + complemento (até 15 caracteres, maiúsculas, opcional)
  e ignora a enviada. O C5Facil manda montada igual (até 50) e a descrição genérica igual à completa.
- **Preço base x preço de venda:** a API grava o preço base; ele só vira preço de venda pela rotina diária do Consinco
  ou pela tela (geração e validação de preço).

## Login e sessão

- O operador entra com o usuário e a senha **do Consinco**. O C5Facil autentica na API de autenticação do Consinco e
  guarda o token no servidor, associado a um id de sessão aleatório no cookie (o token nunca vai para o navegador).
- Todas as chamadas ao Consinco usam o token do operador da sessão, e a auditoria registra esse usuário.
- Sessão expirada no Consinco: o operador volta à tela de entrada, e a tela de origem é retomada depois.
- O VF usa uma chave de API única da instalação, configurada no servidor.

## Modelo de dados

Datas gravadas em UTC; as telas mostram no fuso do servidor.

| Tabela | Campos principais | Para quê |
|---|---|---|
| `auditoria` | criado_em, usuario, sistema, metodo, rota, referencia, payload (JSON), status_http, resposta (JSON/texto), erro, metodo_cadastro | Toda escrita |
| `parametro` | chave, valor, descricao, atualizado_em | Decisões de negócio editáveis (lista abaixo) |
| `equivalencia` | tipo, fonte, valor_fonte, valor_consinco, descricao | De-para: unidade → sigla da embalagem; tipo de fornecedor; tipo de logradouro |
| `lote` | tipo (`importacao`, `lista`, `precos`, `precos_todos`), fonte, criado_por, criado_em, situacao, mensagem, total, processados | Um trabalho com vários itens |
| `proposta` | lote_id, chave_fonte, resumo, situacao, dados_fonte (JSON), comparacao (JSON), aprovada (JSON), id_consinco, id_familia, mensagem, atualizado_por/em, rascunho (JSON), lido_em, adicionado_por/em | Um item de um lote |
| `sincronizacao` | iniciado_por/em, concluido_em, situacao, etapa, mensagem, familias, produtos | Cópia do catálogo |
| `catalogo_familia` | id_familia, nome, ncm, cest, 4 CSTs, natureza_receita, tributacoes (JSON), marca, embalagens (JSON), fornecedores (JSON) | Cópia do Consinco |
| `catalogo_produto` | id_produto, id_familia, descricao_completa, descricao_reduzida, preco, codigos (JSON) | Cópia do Consinco |
| `leitura_nfe` | iniciado_por/em, concluido_em, situacao, etapa, mensagem | Leitura da pasta de XMLs |
| `nfe_arquivo` | caminho, tamanho, modificado, situacao, mensagem, chave, numero, serie, data_emissao, emitente_documento, emitente_nome, lido_em | Índice dos XMLs |
| `nfe_item` | arquivo_id, chave, n_item, codigo (cProd), descricao, ean, unidade, quantidade, ean_tributado, unidade_tributada, quantidade_tributada, ncm, cest | Itens das notas |
| `analise_rodada` | iniciado_por/em, concluido_em, situacao, mensagem, novos, abertos, corrigidos | Uma execução da análise |
| `analise_achado` | chave, alvo, alvo_id, regra, gravidade, texto, sugestao, valor, evidencias (JSON), origem, situacao, criado_em, visto_em, decidido_por/em, motivo | Uma crítica |

**Situações da proposta:** `pendente` (aguardando o operador), `ja_cadastrado` (achado pelo `I`), `nao_encontrado`
(não existe no VF), `inconsistente` (EAN já é de outro produto no Consinco), `gravando` (escrita enviada, sem
resposta), `gravado`, `falha` (o Consinco recusou; dá para corrigir e aprovar de novo), `verificar` (não se sabe se
gravou; consulta obrigatória antes de tentar de novo), `rejeitado`, `sem_divergencia` (preços iguais).
**Situações da crítica:** `aberta`, `aceita` (a corrigir na tela do Consinco), `rejeitada` (com motivo; não volta
enquanto o dado for o mesmo), `corrigida` (sumiu numa rodada).

## Parâmetros (valor inicial)

A tela de Configurações mostra todos, com a descrição, e as equivalências. Novos parâmetros entram com o valor inicial
sem apagar o que o operador mudou.

| Chave | Inicial | O que decide |
|---|---|---|
| `cadastro_produto_api` | smprodutos | Método de cadastro: `smprodutos` ou `estruturais` |
| `tributacao_padrao` | 999 | Tributação dos produtos novos ("A DEFINIR"; a equipe fiscal classifica depois) |
| `origem_padrao` | 0 | Origem da mercadoria (Tabela A do CST); não aparece na tela |
| `divisao_padrao` | 1 | Divisão das famílias novas |
| `comprador_padrao` | 1 | Comprador das famílias novas |
| `finalidade_familia` | R | Mercadoria para revenda |
| `forma_abastecimento` | L | Forma de abastecimento |
| `marca_padrao` | 1 | Marca de toda família nova (SEM MARCA); não aparece na tela |
| `categoria_padrao` | (vazio) | Vazio = família sem categoria, classificada depois na tela do Consinco |
| `permite_multiplicacao` | N | Multiplicação de quantidade no PDV |
| `familia_ipi_conforme_ncm` | N | IPI conforme NCM (vai num PATCH que o Consinco recusa; ver abaixo) |
| `familia_lista_venda` / `_status` | 1 / A | Lista de venda obrigatória da família |
| `familia_vasilhame` | N | Sem o campo, a API grava `I` |
| `familia_checa_peso`, `familia_fator_atendimento`, `familia_margem_lucro`, `produto_processo_fabricacao` | conforme a instalação | Campos fixos do cadastro |
| `ncm_inexistente` | impedir | `impedir`: família nova com NCM inexistente ou inativo não é aprovada; `avisar`: só avisa |
| `pis_cofins_tabela_vf` / `pis_cofins_regime_vf` | conforme a instalação | Tabela e regime do VF de onde vêm os CSTs |
| `embalagem_sigla_padrao` | UN | Sigla quando a unidade não tem equivalência |
| `fornecedor_cnpj_padrao`, `fornecedor_tipo_padrao`, `fornecedor_condicao_frete` (C), `fornecedor_micro_empresa` (N), `fornecedor_pais` (BRASIL) | | Cadastro de fornecedor novo |
| `codigo_interno_tipo` | B | Tipo do código interno de venda quando o produto não tem código de barras |
| `precos_loja_vf` | 1 | Loja do VF de onde vem o preço |
| `precos_empresa_consinco` / `_segmento_` / `_embalagem_` | 1 / 1 / 1 | Preço comparado no Consinco |
| `precos_tolerancia` | 0.00 | Diferença abaixo da qual o preço é igual |
| `precos_gravacao` | precificacao | `indisponivel` = não grava preço |
| `precos_aguardar_horas` | 48 | Tempo em que um preço enviado não é reenviado |
| `precos_motivo` | SINCRONIZACAO C5FACIL | Motivo registrado no Consinco |

## Módulos e telas

Menu: Início, Importação (Lista de importação, Importação manual), Preços (Sincronização de preços, Sincronização
manual), Listagem de produtos e famílias, Análise cadastral, Configurações, Histórico de gravações (a auditoria),
Sair.

Tudo o que demora roda em segundo plano, com andamento na tela (a página se atualiza sozinha) e, quando faz sentido,
uma execução de cada tipo por vez.

### 1. Importação manual

1. O operador cola uma lista de códigos. Cada código pode ser o id do VF ou um código auxiliar (EAN, LITERAL).
2. O id com zeros à esquerda, como sai no relatório do VF ("00000000029554"), vira o id da API ("29554"). Se o código
   não é um id, procure nos códigos auxiliares do VF (o EAN-13 também com o zero na frente, como o VF guarda). Código de
   mais de um produto não é escolhido sozinho: o item fica para o operador. Código de um produto que já está na lista
   é ignorado.
3. O lote é preparado em segundo plano: para cada produto, lê o VF, consulta o Consinco pelo `I` (também com o id com
   zeros até 14 dígitos, como proteção) e cria a proposta. Já cadastrado vira `ja_cadastrado`.
4. A tela do lote lista as propostas (até 1000), com filtro por situação. Lotes anteriores aparecem na tela inicial
   da importação.

### 2. Proposta (a tela central)

Campos editáveis, preenchidos pela proposta:

- Códigos do VF (só leitura), descrição reduzida, complemento (vazio; o VF não tem), EANs, outros códigos, código de
  transição (só leitura).
- Unidade e sigla da embalagem (pela equivalência), embalagem de compra (sigla e quantidade), pesável, permite decimal.
- NCM (com aviso ao lado se não existe ou está inativo no Consinco), CEST, CSTs de PIS e COFINS de entrada e saída,
  natureza da receita (lista dos itens das tabelas do CST; ver abaixo).
- Fornecedor (CNPJ) e código do produto no fornecedor.
- Família: **nova** (nome editável, até 35) ou **existente** (número digitado ou busca por nome).
- Preço de venda do VF (obrigatório, a menos que `precos_gravacao` = indisponivel).
- Bloco "Dados do fornecedor" (só leitura): um por fornecedor, com a nota mais recente em que o produto aparece.

Cada campo tem um ícone "i" que diz de que campo JSON do VF ele vem e para que campo do Consinco ele vai. Esse mapa é
um arquivo só e há um teste que cobra que todo campo de tela tenha entrada nele.

Botões: Aprovar, Rejeitar, Reabrir, Conferir no Consinco, Cadastrar fornecedor (quando ele não existe), Completar o
cadastro (quando um passo depois do produto falhou).

#### Regras de preenchimento

- **Códigos de venda:** o produto precisa de pelo menos um código com `IndUtilVenda="S"`. Todo código auxiliar do VF da
  unidade (fator 1, EAN ou LITERAL numérico) vai como `E` com `S`. Sem nenhum, o id do VF vai também como código
  interno com `S`, do tipo `codigo_interno_tipo`. O `I` vai sempre com `N`.
- **Fornecedor e código no fornecedor:** os da nota de entrada mais recente do produto. Com o XML na pasta, o código é o
  `cProd` do item; sem XML (nota só no VF), a `referencia` desse fornecedor no VF (com mais de uma, a de quantidade
  igual à embalagem de compra). Sem nota nenhuma, o fornecedor principal do VF e a referência dele. Fornecedor com CPF
  vai sem código. É só sugestão: grava-se o que está na tela.
- **CST de PIS e COFINS:** vêm do VF (impostos federais do produto, na tabela e no regime dos parâmetros). Vazio não vai.
- **Natureza da receita** (só família nova): a tabela vem do CST de saída do PIS (sem ele, o da COFINS), pelas tabelas
  4.3.10 a 4.3.17 da EFD-Contribuições. O VF traz só o código. A proposta mostra os itens da tabela (cópia de 30
  minutos; a aprovação lê de novo) e vem com o item de mesmo código, comparado como número (4 = "004"). Com mais de
  um, o operador escolhe. CST que usa natureza não é aprovado sem ela.
- **Tributação, origem e marca:** dos parâmetros, sem campo na tela (entram ao aprovar).

#### Conferências

- **EAN de outro produto:** produto que não está no Consinco pelo `I`, mas tem um EAN que já é de outro produto lá,
  fica `inconsistente`, com a causa. O C5Facil não grava nem corrige nada: o operador resolve na tela do Consinco. A
  conferência é feita ao preparar, no "Conferir no Consinco", ao abrir a proposta (o item volta a pendente, ou fica
  migrado, quando foi resolvido) e de novo ao aprovar, com os EANs da tela (a aprovação é recusada).
- **Código repetido recusado pelo Consinco** (400 com `ORA-00001`, e o POST inteiro é desfeito): descubra qual código é.
  EAN vira `inconsistente`; outro código fica `falha`, com o código e o produto dono dele.
- **NCM:** consultado ao abrir e ao aprovar; com `ncm_inexistente` = impedir, família nova com NCM inexistente ou
  inativo não é aprovada.
- **Família existente:** ao aprovar, leia a família no Consinco (nome, fornecedores, embalagem de compra). O código no
  fornecedor só vai se o fornecedor é da família, na embalagem de compra dela; se não for, a aprovação é recusada e o
  operador apaga o código.
- **Migrado de novo:** ao abrir uma proposta migrada ou no "Conferir", confira o `I` de novo. Se foi para outro
  produto, aponte para ele; se saiu do Consinco, volte a pendente e confira os EANs.

#### Gravação

Grave `aprovada` = os campos da tela + campos fixos, com o método usado. Situação `gravando` antes de enviar;
`gravado`, `falha` ou `verificar` depois.

- **Método `smprodutos` (padrão):**
  1. `POST` do produto no SMProdutos (cria família nova, produto e códigos de uma vez).
  2. Ajustes da família, num passo à parte: `PATCH` da divisão com a origem; `PATCH` da família com a natureza da
     receita e o IPI conforme NCM; `POST` da lista de venda. O PATCH do IPI é sempre recusado pela API; o passo é
     marcado como "corrigir na tela do Consinco".
  3. Código no fornecedor: `POST` do código `F` pelo CadastrosEstruturais, com `cgcFornecedor` = 8 primeiros dígitos
     do CNPJ, na embalagem de compra. Nunca pelo SMProdutos (grava a raiz com zero e a tela não acha o fornecedor).
  4. Preço: `POST` do preço simples na Precificação.
  Cada passo depois do produto que falhar fica pendente, e o botão "Completar o cadastro" confere e tenta de novo.
- **Método `estruturais`:** um POST do CadastrosEstruturais por parte, nesta ordem: família, embalagens, divisão (com
  a origem), categoria, fornecedor, lista de venda, produto e códigos (o `I` primeiro). Família e produto vão sem
  número (o Consinco tira da sequência) e levam o id do VF no campo de id de importação, para serem achados de novo.
  Antes de cada POST, confira o Consinco. Cada passo fica salvo e uma nova tentativa continua de onde parou. Um
  cadastro começado por esse método termina por ele, mesmo que o parâmetro mude.

#### Cadastro de fornecedor

Quando o CNPJ da proposta não existe como fornecedor, uma tela mostra os dados vindos do VF (documento, razão social,
fantasia, inscrição estadual, contribuinte de ICMS, produtor rural, tipo, CEP, cidade, UF, bairro, tipo de logradouro,
logradouro, número, complemento, e-mail) para o operador conferir e aprovar. O Consinco cria pessoa e fornecedor
juntos e recusa se a pessoa já existir: nesse caso a tela avisa e o operador decide (tela do Consinco); o C5Facil
nunca exclui.

### 3. Lista de importação

Leia `docs/lista-importacao.md`. Resumo: é um lote permanente (um por fonte) com o que migrar e o que já foi; cada
produto aparece uma vez. Os códigos entram colados como na Importação manual. "Migrado" vem sempre do Consinco (código
`I`): na preparação, no botão "Conferir no Consinco" e quando a Importação manual grava o mesmo produto. Itens podem
ser marcados como "Não migrar" e deletados da lista (exceto migrados ou com escrita em andamento). Colunas movíveis,
com a família no Consinco (número e nome). "Gerar lote de importação" cria, com os marcados (até 1000), um lote igual
ao da Importação manual; ficam de fora os migrados, os "Não migrar" e os com gravação em andamento, incerta ou começada
pelo método `estruturais`. Depois de cada preparação, a pasta de XMLs é lida de novo (só arquivos novos ou alterados).

### 4. Preços

- **Sincronização manual:** o operador cola códigos (como na importação). Para cada um, compara o preço de venda no
  Consinco (empresa, segmento e embalagem dos parâmetros) com o do VF (loja do parâmetro).
- **Sincronização de preços:** compara todos os produtos que têm código `I` no Consinco, lidos na hora (não da cópia
  do catálogo). Produto sem `I` fica de fora, com a contagem na tela. Uma por vez.
- Tabela das duas: Código VF, Descrição, Produto no Consinco, Família no Consinco, Consinco, Varejo Fácil, Gravar
  (preço editável), Situação; filtro por situação; caixa por linha e "marcar todos".
- Preço já enviado e ainda não gerado (zerado ou diferente no GET logo depois) não é reenviado durante
  `precos_aguardar_horas`; a tela avisa.
- **Gravar os marcados** roda em segundo plano, um item por vez, com andamento ("Gravando 120 de 633"); cada preço é
  conferido de novo no Consinco antes. Para na sessão expirada; o que faltou continua marcável. O formulário precisa
  aceitar dezenas de milhares de campos.
- Produto sem vínculo com a empresa ou o segmento é recusado (400): mostre que é preciso ativá-lo na tela do Consinco.
- Auditoria de cada preço com a referência `preco:{id do VF}`.

### 5. Limite de requisições do Consinco

O Consinco limita por usuário e rota. A documentação fala em 2000 leituras e 500 escritas por minuto, mas a
Precificação recusou (429) a partir da 101ª gravação. Por isso: no máximo 90 escritas por minuto por usuário em cada
rota (janela deslizante). O 429 de uma escrita significa que nada foi gravado: pause a rota por um minuto, passe de
novo pela consulta ao Consinco e tente o mesmo item (até 3 vezes); depois, pare. Leituras esperam e repetem no 429.

### 6. Listagem de produtos e famílias

Botão "Sincronizar com o Consinco": lê tudo, página por página (famílias com divisões, embalagens e fornecedores;
produtos; códigos; fornecedores; tributações; marcas; preços) e troca a cópia local numa transação só, quando a
leitura inteira deu certo. Uma linha por produto com os dados da família; família sem produto aparece sozinha. Os
dados vão para o navegador em JSON, e busca, filtros, ordenação, páginas e colunas movíveis são no navegador. Mostra
quantas críticas abertas cada linha tem. Ao terminar, roda a Análise cadastral.

### 7. Dados do fornecedor pelo XML da NF-e

Leia `references/nfe-xml.md` da skill `varejofacil`. Resumo: a pasta de XMLs (somente leitura) é indexada em
`nfe_arquivo` e `nfe_item`; o botão "Ler a pasta de XMLs" lê só arquivos novos ou alterados e tira do índice os que
saíram. Para cada fornecedor do produto, a proposta mostra a nota mais recente em que ele aparece: o produto é achado
pela chave da nota do VF (item de mesmo número, conferido pelo código de barras), pelo `cProd` igual à referência do
fornecedor (também sem zeros à esquerda) ou pelo código de barras (8 dígitos ou mais). Mostra `xProd`, `cProd`,
`cEAN`, `cEANTrib`, `NCM`, `CEST`, com avisos de diferença para o VF.

### 8. Análise cadastral

Leia `docs/analise-cadastral.md`: as decisões ali já foram tomadas pela equipe, não as reabra. Só as críticas por regra
estão implementadas (sem IA, sem nenhuma escrita no Consinco). Rodam depois de cada sincronização e no botão "Analisar
o catálogo". Cada crítica tem uma chave com alvo, regra e valor criticado: a que continua igual mantém a decisão; a que
sumiu fica corrigida; se o dado mudar, é outra crítica. As regras da casa (vocabulário, abreviações) são aprendidas do
próprio catálogo: a maioria vira regra a partir de 3 famílias, e formas do tipo só se juntam no mesmo capítulo do NCM.
Inclui críticas do código `F` (raiz do CNPJ fora dos fornecedores da família ou embalagem que não é dela; falta o do
fornecedor da nota mais recente) e do fornecedor principal da família.

### 9. Auditoria e Configurações

- Auditoria: lista das escritas com filtro por referência, mostrando payload e resposta.
- Configurações: edição dos parâmetros e das equivalências (incluir e remover).

## Requisitos não funcionais

- Cliente HTTP com: tempo limite; repetição só de leituras (erros de rede, 5xx e 429, com espera); ritmo de escritas;
  separação clara entre "recusado" (4xx com mensagem), "resultado incerto" (timeout, queda depois do envio) e "sessão
  expirada".
- Tarefas em segundo plano que sobrevivem ao fechamento do navegador. Se o servidor cair no meio de uma escrita, a
  proposta fica em `gravando`; passado um tempo, o botão "Conferir no Consinco" consulta pelo `I` e a marca como
  gravada ou a devolve para nova aprovação. Nunca se reenvia sem essa consulta.
- Configuração por variáveis de ambiente (endereços das APIs do Consinco, endereço e chave do VF, pasta de XMLs,
  segredo da sessão, banco). Nenhuma credencial no código.
- Fuso: datas em UTC no banco, exibidas no fuso do servidor.
- Testes: cada regra acima com um teste, usando um Consinco e um VF falsos que guardam o que receberam.

## Ordem de entrega

1. Base: configuração, banco, login pelo Consinco, cliente HTTP (leitura, escrita auditada, ritmo), parâmetros e
   equivalências.
2. Importação manual com a proposta e a gravação pelo método `smprodutos`, incluindo "Completar o cadastro".
3. Conferências (EAN de outro produto, código repetido, NCM, família existente) e cadastro de fornecedor.
4. Preços: sincronização manual e de todos, gravação em segundo plano, limite de requisições.
5. Listagem (cópia do catálogo).
6. Índice das NF-e e dados do fornecedor na proposta.
7. Lista de importação.
8. Método `estruturais`.
9. Análise cadastral (críticas por regra).

Ao fim de cada fase: testes passando, instruções para subir, e a lista do que ficou de fora ou não foi testado.

FIM DO PROMPT
