/* Colunas das tabelas da Lista de importação e da Listagem: quais aparecem e em que ordem.
   A escolha fica só no navegador de cada pessoa (localStorage). Sem ele (janela anônima, dados apagados),
   a tabela fica na ordem padrão. Só mexe no cabeçalho; a página desenha as linhas com `visiveis()`. */
(function () {
  function ler(chave) { try { return JSON.parse(localStorage.getItem(chave) || "null"); } catch (e) { return null; } }
  function gravar(chave, valor) { try { localStorage.setItem(chave, JSON.stringify(valor)); } catch (e) {} }
  function apagar(chave) { try { localStorage.removeItem(chave); } catch (e) {} }

  // opcoes: tabela, chave (do localStorage), fixas (colunas que não se escondem), botao (abre o painel),
  // aoMudar(escondidasAgora) (a página redesenha; o filtro das colunas escondidas agora já vem limpo).
  window.ArranjoDeColunas = function (opcoes) {
    var tabela = opcoes.tabela, fixas = opcoes.fixas || [];
    var linhaTitulos = tabela.tHead.rows[0], linhaFiltros = tabela.tHead.rows[1];
    var titulos = {}, filtros = {}, nomes = {}, padrao = [], arrastada = null;

    Array.prototype.forEach.call(linhaTitulos.querySelectorAll("th[data-coluna]"), function (th) {
      var c = th.dataset.coluna;
      padrao.push(c);
      titulos[c] = th;
      var campo = linhaFiltros && linhaFiltros.querySelector('[data-filtro="' + c + '"]');
      filtros[c] = campo ? campo.closest("th") : null;
      nomes[c] = th.querySelector(".ordenar").textContent.trim();
    });

    var ordem = padrao.slice(), escondidas = new Set();
    var salvo = ler(opcoes.chave);
    if (salvo && Array.isArray(salvo.ordem)) {
      ordem = salvo.ordem.filter(function (c, i) { return padrao.indexOf(c) >= 0 && salvo.ordem.indexOf(c) === i; });
      // Coluna nova (que não existia quando a pessoa salvou) entra na posição padrão.
      padrao.forEach(function (c, i) { if (ordem.indexOf(c) < 0) ordem.splice(Math.min(i, ordem.length), 0, c); });
      (salvo.escondidas || []).forEach(function (c) {
        if (padrao.indexOf(c) >= 0 && fixas.indexOf(c) < 0) escondidas.add(c);
      });
    }

    function desenhar() {
      ordem.forEach(function (c) {
        var esconder = escondidas.has(c);
        titulos[c].hidden = esconder;
        linhaTitulos.appendChild(titulos[c]);  // as colunas sem data-coluna (caixas de marcar) ficam na frente
        if (filtros[c]) {
          filtros[c].hidden = esconder;
          linhaFiltros.appendChild(filtros[c]);
        }
      });
    }

    function salvar() {
      var igual = !escondidas.size && ordem.every(function (c, i) { return c === padrao[i]; });
      if (igual) apagar(opcoes.chave);
      else gravar(opcoes.chave, { ordem: ordem, escondidas: Array.from(escondidas) });
    }

    function mudou(escondidasAgora) {
      escondidasAgora.forEach(function (c) {
        var campo = filtros[c] && filtros[c].querySelector("[data-filtro]");
        if (campo) campo.value = "";
      });
      salvar();
      desenhar();
      montarLista();
      if (opcoes.aoMudar) opcoes.aoMudar(escondidasAgora);
    }

    function mover(c, posicao) {
      ordem.splice(ordem.indexOf(c), 1);
      ordem.splice(posicao, 0, c);
      mudou([]);
    }

    // Arrastar pelo ⋮⋮ do título (o clique no título continua ordenando).
    function limparMarcas() {
      padrao.forEach(function (c) { titulos[c].classList.remove("arrastando", "soltar-antes", "soltar-depois"); });
    }
    function depoisDoMeio(e, th) {
      var r = th.getBoundingClientRect();
      return e.clientX > r.left + r.width / 2;
    }
    padrao.forEach(function (c) {
      var th = titulos[c], alca = document.createElement("span");
      alca.className = "alca";
      alca.draggable = true;
      alca.textContent = "⋮⋮";
      alca.title = "Arraste para mudar a coluna de lugar";
      alca.setAttribute("aria-hidden", "true");
      th.insertBefore(alca, th.firstChild);
      alca.addEventListener("dragstart", function (e) {
        arrastada = c;
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", c);
        th.classList.add("arrastando");
      });
      alca.addEventListener("dragend", function () { arrastada = null; limparMarcas(); });
      th.addEventListener("dragover", function (e) {
        if (!arrastada || arrastada === c) return;
        e.preventDefault();
        var depois = depoisDoMeio(e, th);
        th.classList.toggle("soltar-antes", !depois);
        th.classList.toggle("soltar-depois", depois);
      });
      th.addEventListener("dragleave", function () { th.classList.remove("soltar-antes", "soltar-depois"); });
      th.addEventListener("drop", function (e) {
        if (!arrastada || arrastada === c) return;
        e.preventDefault();
        var movida = arrastada, depois = depoisDoMeio(e, th);
        arrastada = null;
        limparMarcas();
        ordem.splice(ordem.indexOf(movida), 1);
        ordem.splice(ordem.indexOf(c) + (depois ? 1 : 0), 0, movida);
        mudou([]);
      });
    });

    // Painel "Colunas…": mostrar ou esconder e mudar a ordem pelas setas (teclado e tela de toque).
    var painel = document.createElement("dialog");
    painel.className = "modal painel-colunas";
    painel.setAttribute("aria-label", "Colunas da tabela");
    painel.innerHTML = '<h2>Colunas da tabela</h2>' +
      '<p class="dica">Marque as colunas que devem aparecer e use as setas para mudar a ordem. Também dá para ' +
      'arrastar pelo ⋮⋮ do título. A escolha fica só neste navegador.</p>' +
      '<ol class="lista-colunas"></ol>' +
      '<div class="acoes"><button type="button" data-fechar>Fechar</button>' +
      '<button type="button" class="secundario" data-padrao>Ordem original</button></div>';
    document.body.appendChild(painel);
    var lista = painel.querySelector(".lista-colunas");

    function seta(texto, rotulo, ativa, aoClicar) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "secundario";
      b.textContent = texto;
      b.setAttribute("aria-label", rotulo);
      b.disabled = !ativa;
      b.addEventListener("click", aoClicar);
      return b;
    }

    function montarLista() {
      lista.replaceChildren();
      ordem.forEach(function (c, i) {
        var li = document.createElement("li"), rotulo = document.createElement("label"), caixa = document.createElement("input");
        rotulo.className = "opcao";
        caixa.type = "checkbox";
        caixa.checked = !escondidas.has(c);
        if (fixas.indexOf(c) >= 0) {
          caixa.disabled = true;
          rotulo.title = "Esta coluna identifica a linha e sempre aparece.";
        }
        caixa.addEventListener("change", function () {
          if (caixa.checked) { escondidas.delete(c); mudou([]); }
          else { escondidas.add(c); mudou([c]); }
        });
        rotulo.appendChild(caixa);
        rotulo.appendChild(document.createTextNode(nomes[c]));
        li.appendChild(rotulo);
        li.appendChild(seta("↑", "Subir " + nomes[c], i > 0, function () { mover(c, i - 1); focar(c, "↑"); }));
        li.appendChild(seta("↓", "Descer " + nomes[c], i < ordem.length - 1, function () { mover(c, i + 1); focar(c, "↓"); }));
        li.dataset.coluna = c;
        lista.appendChild(li);
      });
    }
    function focar(c, texto) {  // depois de mover pelas setas, o foco fica na mesma seta da coluna
      var li = lista.querySelector('li[data-coluna="' + c + '"]');
      if (!li) return;
      var botao = Array.prototype.filter.call(li.querySelectorAll("button"), function (b) { return b.textContent === texto && !b.disabled; })[0];
      (botao || li.querySelector("input")).focus();
    }

    painel.querySelector("[data-fechar]").addEventListener("click", function () { painel.close(); });
    painel.querySelector("[data-padrao]").addEventListener("click", function () {
      ordem = padrao.slice();
      escondidas.clear();
      mudou([]);
    });
    if (opcoes.botao) opcoes.botao.addEventListener("click", function () { montarLista(); painel.showModal(); });

    desenhar();

    return {
      // As colunas a desenhar, na ordem da tela; `colunas` são as da página ({chave, ...}).
      visiveis: function (colunas) {
        var por = {};
        colunas.forEach(function (c) { por[c.chave] = c; });
        return ordem.filter(function (c) { return !escondidas.has(c) && por[c]; }).map(function (c) { return por[c]; });
      }
    };
  };
})();
