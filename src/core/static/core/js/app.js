/* Casa de Acolhimento Rosa Mística — comportamento da interface.
   Sem scripts inline (a CSP bloqueia); tudo por delegação de eventos, o que mantém
   o funcionamento após as trocas de página feitas pelo htmx (hx-boost). */
(function () {
  "use strict";

  const $ = (seletor, raiz = document) => raiz.querySelector(seletor);
  const $$ = (seletor, raiz = document) => Array.from(raiz.querySelectorAll(seletor));

  /* --- Notificações ------------------------------------------------------- */

  function fecharNotificacao(el) {
    if (!el || el.classList.contains("is-saindo")) return;
    el.classList.add("is-saindo");
    setTimeout(() => el.remove(), 220);
  }

  function agendarNotificacoes(raiz) {
    $$("[data-notificacao]", raiz).forEach((el) => {
      if (el.dataset.agendada) return;
      el.dataset.agendada = "1";
      const erro = el.classList.contains("notificacao--error");
      setTimeout(() => fecharNotificacao(el), erro ? 9000 : 5200);
    });
  }

  function notificar(texto, tipo = "success") {
    const area = $("#notificacoes");
    if (!area) return;
    const el = document.createElement("div");
    el.className = `notificacao notificacao--${tipo}`;
    el.setAttribute("role", "status");
    el.dataset.notificacao = "";
    const span = document.createElement("span");
    span.className = "notificacao__texto";
    span.textContent = texto;
    const fechar = document.createElement("button");
    fechar.className = "notificacao__fechar";
    fechar.type = "button";
    fechar.dataset.fecharNotificacao = "";
    fechar.setAttribute("aria-label", "Fechar aviso");
    fechar.textContent = "×";
    el.append(span, fechar);
    area.append(el);
    agendarNotificacoes(area);
  }

  document.addEventListener("click", (evento) => {
    const botao = evento.target.closest("[data-fechar-notificacao]");
    if (botao) fecharNotificacao(botao.closest("[data-notificacao]"));
  });

  // Respostas htmx podem pedir uma notificação: HX-Trigger: {"notificar": {"texto": "...", "tipo": "success"}}
  document.body.addEventListener("notificar", (evento) => {
    const d = evento.detail || {};
    notificar(d.texto || d.value || "", d.tipo || "success");
  });

  /* --- Menu lateral (celular) e barra superior ----------------------------- */

  function alternarMenu(abrir) {
    const aberto = abrir ?? !document.body.classList.contains("menu-aberto");
    document.body.classList.toggle("menu-aberto", aberto);
    const botao = $("[data-alternar-menu]");
    if (botao) botao.setAttribute("aria-expanded", String(aberto));
  }

  document.addEventListener("click", (evento) => {
    if (evento.target.closest("[data-alternar-menu]")) {
      alternarMenu();
      return;
    }
    if (document.body.classList.contains("menu-aberto") && !evento.target.closest("#menu")) {
      alternarMenu(false);
    }
  });

  document.addEventListener("htmx:beforeRequest", () => alternarMenu(false));

  window.addEventListener(
    "scroll",
    () => {
      const barra = $("#barra");
      if (barra) barra.classList.toggle("is-rolada", window.scrollY > 4);
    },
    { passive: true }
  );

  /* --- Menus suspensos (<details>) ------------------------------------------- */

  document.addEventListener("click", (evento) => {
    $$("details[data-suspenso][open]").forEach((menu) => {
      if (!menu.contains(evento.target) || evento.target.closest(".suspenso__item")) {
        menu.removeAttribute("open");
      }
    });
  });

  /* --- Busca global ------------------------------------------------------------ */

  function campoBusca() {
    return $("#busca-global");
  }

  function resultadosBusca() {
    return $("#busca-resultados");
  }

  function limparBusca() {
    const r = resultadosBusca();
    if (r) r.innerHTML = "";
  }

  document.addEventListener("keydown", (evento) => {
    const ativo = document.activeElement;
    const digitando = ativo && (ativo.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(ativo.tagName));
    if ((evento.key === "/" && !digitando) || (evento.key.toLowerCase() === "k" && (evento.ctrlKey || evento.metaKey))) {
      const campo = campoBusca();
      if (campo) {
        evento.preventDefault();
        campo.focus();
        campo.select();
      }
      return;
    }
    if (evento.key === "Escape") {
      limparBusca();
      alternarMenu(false);
      $$("details[data-suspenso][open]").forEach((menu) => menu.removeAttribute("open"));
    }
  });

  document.addEventListener("keydown", (evento) => {
    if (!evento.target.matches("#busca-global")) return;
    const itens = $$(".busca__item", resultadosBusca() || document);
    if (!itens.length) return;
    const atual = itens.findIndex((item) => item.classList.contains("is-focado"));
    let proximo = atual;
    if (evento.key === "ArrowDown") proximo = Math.min(itens.length - 1, atual + 1);
    else if (evento.key === "ArrowUp") proximo = Math.max(0, atual - 1);
    else if (evento.key === "Enter") {
      const alvo = itens[atual >= 0 ? atual : 0];
      if (alvo) {
        evento.preventDefault();
        alvo.click();
      }
      return;
    } else return;
    evento.preventDefault();
    itens.forEach((item, i) => item.classList.toggle("is-focado", i === proximo));
    itens[proximo].scrollIntoView({ block: "nearest" });
  });

  document.addEventListener("click", (evento) => {
    if (!evento.target.closest("[data-busca]")) limparBusca();
    if (evento.target.closest(".busca__item")) {
      const campo = campoBusca();
      if (campo) campo.value = "";
      limparBusca();
    }
  });

  /* --- Confirmação de ações ----------------------------------------------------- */

  const confirmacao = {
    resolver: null,
    abrir(texto, opcoes = {}) {
      const dialogo = $("#confirmacao");
      if (!dialogo || typeof dialogo.showModal !== "function") {
        return Promise.resolve(window.confirm(texto));
      }
      $("[data-confirmacao-texto]", dialogo).textContent = texto;
      $("#confirmacao-titulo", dialogo).textContent = opcoes.titulo || "Confirmar ação";
      const ok = $("[data-confirmacao-ok]", dialogo);
      ok.textContent = opcoes.botao || "Confirmar";
      ok.className = `btn ${opcoes.perigo ? "btn-perigo" : "btn-primario"}`;
      dialogo.showModal();
      ok.focus();
      return new Promise((resolve) => {
        this.resolver = resolve;
      });
    },
    fechar(resultado) {
      const dialogo = $("#confirmacao");
      if (dialogo && dialogo.open) dialogo.close();
      if (this.resolver) {
        this.resolver(resultado);
        this.resolver = null;
      }
    },
  };

  document.addEventListener("click", (evento) => {
    if (evento.target.closest("[data-confirmacao-ok]")) confirmacao.fechar(true);
    else if (evento.target.closest("[data-confirmacao-cancelar]")) confirmacao.fechar(false);
  });
  document.addEventListener("close", (evento) => {
    if (evento.target.id === "confirmacao") confirmacao.fechar(false);
  }, true);

  function opcoesConfirmacao(el) {
    return {
      titulo: el.dataset.confirmarTitulo,
      botao: el.dataset.confirmarBotao,
      perigo: el.hasAttribute("data-confirmar-perigo"),
    };
  }

  // Formulários com data-confirmar pedem confirmação antes do envio (com ou sem htmx).
  document.addEventListener(
    "submit",
    (evento) => {
      const form = evento.target;
      const emissor = evento.submitter;
      const origem = emissor && emissor.dataset.confirmar ? emissor : form;
      const texto = origem.dataset.confirmar;
      if (!texto || form.dataset.confirmado === "1") {
        delete form.dataset.confirmado;
        return;
      }
      evento.preventDefault();
      evento.stopImmediatePropagation();
      confirmacao.abrir(texto, opcoesConfirmacao(origem)).then((ok) => {
        if (!ok) return;
        form.dataset.confirmado = "1";
        if (typeof form.requestSubmit === "function") form.requestSubmit(emissor || undefined);
        else form.submit();
      });
    },
    true
  );

  /* --- Modal com conteúdo carregado via htmx ---------------------------------- */

  document.addEventListener("htmx:afterSwap", (evento) => {
    if (evento.target.id === "modal-conteudo") {
      const modal = $("#modal");
      if (modal && !modal.open) modal.showModal();
      const primeiro = $("input:not([type=hidden]), select, textarea", modal);
      if (primeiro) primeiro.focus();
    }
  });

  document.addEventListener("click", (evento) => {
    if (evento.target.closest("[data-modal-fechar]")) {
      const modal = evento.target.closest("dialog");
      if (modal) modal.close();
    }
    // Clique no fundo escurecido fecha o modal.
    if (evento.target.tagName === "DIALOG" && evento.target.id === "modal") evento.target.close();
  });

  document.body.addEventListener("fecharModal", () => {
    const modal = $("#modal");
    if (modal && modal.open) modal.close();
  });

  /* --- Máscaras de entrada --------------------------------------------------------- */

  const mascaras = {
    cpf(v) {
      const d = v.replace(/\D/g, "").slice(0, 11);
      return d
        .replace(/^(\d{3})(\d)/, "$1.$2")
        .replace(/^(\d{3})\.(\d{3})(\d)/, "$1.$2.$3")
        .replace(/\.(\d{3})(\d{1,2})$/, ".$1-$2");
    },
    cnpjcpf(v) {
      const d = v.replace(/\D/g, "").slice(0, 14);
      if (d.length <= 11) return mascaras.cpf(d);
      return d
        .replace(/^(\d{2})(\d)/, "$1.$2")
        .replace(/^(\d{2})\.(\d{3})(\d)/, "$1.$2.$3")
        .replace(/\.(\d{3})(\d)/, ".$1/$2")
        .replace(/(\d{4})(\d{1,2})$/, "$1-$2");
    },
    telefone(v) {
      const d = v.replace(/\D/g, "").slice(0, 11);
      if (d.length <= 2) return d.length ? `(${d}` : "";
      if (d.length <= 6) return `(${d.slice(0, 2)}) ${d.slice(2)}`;
      if (d.length <= 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`;
      return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`;
    },
    valor(v, campo) {
      // O sinal de menos só é aceito em campos marcados (ex.: saldo inicial da conta).
      const negativo = Boolean(campo && campo.hasAttribute("data-permite-negativo") && v.trim().startsWith("-"));
      const sinal = negativo ? "-" : "";
      const d = v.replace(/\D/g, "").replace(/^0+(?=\d)/, "");
      if (!d) return sinal;
      const centavos = d.padStart(3, "0");
      const inteiro = centavos.slice(0, -2).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
      return `${sinal}${inteiro},${centavos.slice(-2)}`;
    },
  };

  document.addEventListener("input", (evento) => {
    const campo = evento.target;
    const tipo = campo.dataset && campo.dataset.mascara;
    if (!tipo || !mascaras[tipo]) return;
    const fimAntes = campo.value.length - campo.selectionEnd;
    campo.value = mascaras[tipo](campo.value, campo);
    const posicao = Math.max(0, campo.value.length - fimAntes);
    try {
      campo.setSelectionRange(posicao, posicao);
    } catch (_) {
      /* alguns tipos de campo não aceitam seleção */
    }
  });

  /* --- Filtros que se aplicam sozinhos ------------------------------------------------ */

  let temporizadorFiltro = null;
  function enviarFiltro(form, atraso) {
    clearTimeout(temporizadorFiltro);
    temporizadorFiltro = setTimeout(() => {
      if (typeof form.requestSubmit === "function") form.requestSubmit();
      else form.submit();
    }, atraso);
  }
  document.addEventListener("change", (evento) => {
    const form = evento.target.closest("form[data-auto-enviar]");
    if (form && evento.target.matches("select, input[type=date], input[type=month], input[type=checkbox], input[type=radio]")) {
      enviarFiltro(form, 0);
    }
  });
  document.addEventListener("input", (evento) => {
    const form = evento.target.closest("form[data-auto-enviar]");
    if (form && evento.target.matches("input[type=search], input[type=text]")) enviarFiltro(form, 450);
  });

  /* --- Seleção em massa (conciliação) ------------------------------------------------- */

  function atualizarSelecao(form) {
    if (!form) return;
    const marcados = $$("input[data-selecionavel]:checked", form);
    $$("[data-contagem-selecao]", form).forEach((el) => {
      el.textContent = String(marcados.length);
    });
    let soma = 0;
    marcados.forEach((m) => {
      soma += parseFloat(m.dataset.valor || "0");
    });
    $$("[data-soma-selecao]", form).forEach((el) => {
      el.textContent = soma.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
    });
    $$("[data-requer-selecao]", form).forEach((el) => {
      el.disabled = marcados.length === 0;
    });
    $$("tr", form).forEach((linha) => {
      const caixa = $("input[data-selecionavel]", linha);
      if (caixa) linha.classList.toggle("is-selecionada", caixa.checked);
    });
  }

  document.addEventListener("change", (evento) => {
    const alvo = evento.target;
    if (alvo.matches("[data-selecionar-todos]")) {
      const form = alvo.closest("form");
      $$("input[data-selecionavel]", form).forEach((caixa) => {
        caixa.checked = alvo.checked;
      });
      atualizarSelecao(form);
    } else if (alvo.matches("input[data-selecionavel]")) {
      atualizarSelecao(alvo.closest("form"));
    }
  });

  /* --- Impressão e textos longos --------------------------------------------------------- */

  document.addEventListener("click", (evento) => {
    if (evento.target.closest("[data-imprimir]")) {
      evento.preventDefault();
      window.print();
    }
  });

  function ajustarAltura(area) {
    area.style.height = "auto";
    area.style.height = `${Math.min(area.scrollHeight + 2, 640)}px`;
  }
  document.addEventListener("input", (evento) => {
    if (evento.target.matches("textarea[data-auto-altura]")) ajustarAltura(evento.target);
  });

  // Aviso de alterações não salvas em formulários longos (relatos, relatórios).
  let formularioAlterado = null;
  document.addEventListener("input", (evento) => {
    const form = evento.target.closest("form[data-avisar-saida]");
    if (form) formularioAlterado = form;
  });
  document.addEventListener("submit", (evento) => {
    if (evento.target === formularioAlterado) formularioAlterado = null;
  });
  window.addEventListener("beforeunload", (evento) => {
    if (formularioAlterado && document.body.contains(formularioAlterado)) {
      evento.preventDefault();
      evento.returnValue = "";
    }
  });
  document.addEventListener(
    "click",
    (evento) => {
      const link = evento.target.closest("a[href]");
      if (!link || !formularioAlterado || !document.body.contains(formularioAlterado)) return;
      if (link.target === "_blank" || link.hasAttribute("download") || link.getAttribute("href").startsWith("#")) return;
      evento.preventDefault();
      evento.stopImmediatePropagation();
      confirmacao
        .abrir("Há alterações que ainda não foram salvas. Sair desta página e descartá-las?", {
          titulo: "Descartar alterações?",
          botao: "Sair sem salvar",
          perigo: true,
        })
        .then((ok) => {
          if (!ok) return;
          formularioAlterado = null;
          link.click();
        });
    },
    true
  );

  // Enquanto houver um formulário longo com alterações não salvas, renova a sessão a cada
  // 10 minutos: digitar não gera requisições e a sessão expira após 2 horas sem uso.
  function tokenCsrf() {
    try {
      return JSON.parse(document.body.getAttribute("hx-headers") || "{}")["X-CSRFToken"] || "";
    } catch (_) {
      return "";
    }
  }
  setInterval(() => {
    if (!formularioAlterado || !document.body.contains(formularioAlterado)) return;
    fetch("/sessao/manter/", {
      method: "POST",
      headers: { "X-CSRFToken": tokenCsrf() },
      credentials: "same-origin",
    }).catch(() => {});
  }, 10 * 60 * 1000);

  /* --- Inicialização de conteúdo novo (carga inicial e trocas do htmx) ------------------- */

  // Celular: barras de filtro recolhidas, com botão para mostrar os campos.
  function prepararFiltros(raiz) {
    $$("form.filtros", raiz).forEach((form) => {
      if (form.dataset.preparado) return;
      form.dataset.preparado = "1";
      const campos = $$(".campo:not(.filtros__busca)", form);
      if (!campos.length) return;
      const botao = document.createElement("button");
      botao.type = "button";
      botao.className = "btn btn-secundario btn-sm filtros__alternar";
      botao.setAttribute("aria-expanded", "false");
      botao.textContent = "Mostrar filtros";
      botao.addEventListener("click", () => {
        const aberto = form.classList.toggle("is-aberto");
        botao.setAttribute("aria-expanded", String(aberto));
        botao.textContent = aberto ? "Ocultar filtros" : "Mostrar filtros";
      });
      form.prepend(botao);
    });
  }

  function iniciar(raiz) {
    prepararFiltros(raiz);
    agendarNotificacoes(raiz);
    $$("textarea[data-auto-altura]", raiz).forEach(ajustarAltura);
    $$("form", raiz).forEach((form) => {
      if ($("input[data-selecionavel]", form)) atualizarSelecao(form);
    });
    const primeiroErro = $(".campo--erro input, .campo--erro select, .campo--erro textarea", raiz);
    if (primeiroErro && raiz === document.body) primeiroErro.focus();
  }

  document.addEventListener("htmx:load", (evento) => iniciar(evento.detail.elt));
  document.addEventListener("DOMContentLoaded", () => iniciar(document.body));

  window.RosaMistica = { notificar, confirmar: (texto, opcoes) => confirmacao.abrir(texto, opcoes) };
})();
