import {
  formatarDataBr,
  formatarDecimal,
  formatarFonte,
  formatarInteiro,
  formatarMesAno,
  formatarStatusImovel,
  formatarStatusPagamento,
} from "../formatters.js";
import {
  atualizarMensagemErro,
  atualizarTexto,
  criarCelula,
  definirOpcoesSelect,
} from "../ui.js";

const copyTimers = new WeakMap();
let listenersCopiaRegistrados = false;
let ultimaMensagemCopia = "";

function legacyCopy(text) {
  if (typeof document.execCommand !== "function" || !document.body) {
    return false;
  }
  const previousFocus = document.activeElement;
  const field = document.createElement("textarea");
  field.value = text;
  field.setAttribute("readonly", "");
  field.style.cssText = "position:fixed;inset-block-start:0;opacity:0";
  document.body.append(field);
  field.select();
  try {
    return document.execCommand("copy");
  } finally {
    field.remove();
    previousFocus?.focus?.({ preventScroll: true });
  }
}

function reportarCopia(button, ok) {
  const tip = button.nextElementSibling;
  clearTimeout(copyTimers.get(button));
  button.removeAttribute("data-copied");
  button.removeAttribute("data-failed");

  let message = ok ? "SQL copiado" : "Falha ao copiar";
  if (message === ultimaMensagemCopia) {
    message += "\u00A0";
  }
  ultimaMensagemCopia = message;

  if (tip) {
    tip.textContent = "";
  }
  void button.offsetWidth;
  button.setAttribute(ok ? "data-copied" : "data-failed", "");
  requestAnimationFrame(() => {
    if (tip) {
      tip.textContent = message;
    }
  });

  copyTimers.set(
    button,
    setTimeout(() => {
      button.removeAttribute("data-copied");
      button.removeAttribute("data-failed");
      if (tip) {
        tip.textContent = "";
      }
    }, 2200),
  );
}

async function executarCopia(button, target) {
  const text = target.matches("input, textarea") ? target.value : target.innerText.trim();
  if (!text) {
    return;
  }
  try {
    if (!navigator.clipboard?.writeText) {
      throw new Error("clipboard API indisponível");
    }
    await navigator.clipboard.writeText(text);
    reportarCopia(button, true);
  } catch {
    const ok = legacyCopy(text);
    reportarCopia(button, ok);
  }
}

function registrarHandlersCopia() {
  if (listenersCopiaRegistrados) {
    return;
  }
  listenersCopiaRegistrados = true;

  if ("CommandEvent" in window) {
    document.addEventListener(
      "command",
      (event) => {
        if (event.command === "--copy" && event.source && event.target) {
          void executarCopia(event.source, event.target);
        }
      },
      true,
    );
    return;
  }

  document.addEventListener("click", (event) => {
    if (event.defaultPrevented) {
      return;
    }
    const button = event.target?.closest?.('button[command^="--copy"]');
    if (!button) {
      return;
    }
    const targetId = button.getAttribute("commandfor");
    const target = targetId ? document.getElementById(targetId) : null;
    if (target) {
      void executarCopia(button, target);
    }
  });
}

function formatarMesReferencia(isoDate) {
  if (!isoDate || typeof isoDate !== "string") {
    return "—";
  }
  return formatarMesAno(isoDate.slice(0, 7));
}

function formatarMoedaBr(valor) {
  if (valor === null || valor === undefined || Number.isNaN(Number(valor))) {
    return "—";
  }
  return `R$ ${formatarDecimal(valor)}`;
}

export function criarControladorGovernanca({ obterEstadoPronto, aoCarregarComSucesso }) {
  let consultasCache = [];
  let sequenciaRequisicao = 0;

  registrarHandlersCopia();

  function renderizarAuditoriaLgpd(auditoria) {
    const resumoBadge = document.getElementById("gov-lgpd-resumo");
    if (resumoBadge) {
      resumoBadge.className = `badge ${auditoria.todas_aprovadas ? "badge-ok" : "badge-err"}`;
      resumoBadge.textContent = auditoria.todas_aprovadas
        ? `Aprovado (${auditoria.usuario_conectado})`
        : `Pendências (${auditoria.usuario_conectado})`;
    }

    const lista = document.getElementById("lista-gov-lgpd");
    if (!lista) {
      return;
    }
    const itens = (auditoria.checks || []).map((check) => {
      const li = document.createElement("li");
      li.className = "audit-item";
      li.dataset.aprovado = String(Boolean(check.aprovado));

      const header = document.createElement("div");
      header.className = "audit-item-header";

      const badge = document.createElement("span");
      badge.className = `badge ${check.aprovado ? "badge-ok" : "badge-err"}`;
      badge.textContent = check.aprovado ? "Aprovado" : "Falhou";

      const titulo = document.createElement("strong");
      titulo.textContent = check.titulo;

      header.appendChild(badge);
      header.appendChild(titulo);

      const detalhe = document.createElement("p");
      detalhe.className = "audit-detail";
      detalhe.textContent = check.detalhe;

      li.appendChild(header);
      li.appendChild(detalhe);
      return li;
    });
    lista.replaceChildren(...itens);
  }

  function renderizarSaudeDw(saude) {
    const dim = saude.dim_data || {};
    atualizarTexto(
      "gov-dim-data-intervalo",
      dim.data_min && dim.data_max
        ? `${formatarDataBr(dim.data_min)} a ${formatarDataBr(dim.data_max)}`
        : "—",
    );
    atualizarTexto(
      "gov-dim-data-detalhe",
      `${formatarInteiro(dim.total_dias)} dias · ${formatarInteiro(dim.total_meses)} meses`,
    );

    const statusImoveis = (saude.distribuicao_imoveis || [])
      .map((item) => `${formatarStatusImovel(item.status)}: ${formatarInteiro(item.quantidade)}`)
      .join(" · ");
    atualizarTexto("gov-imoveis-status", statusImoveis || "—");

    const invBadge = document.getElementById("gov-invariantes-badge");
    if (invBadge) {
      invBadge.className = `badge ${saude.todas_invariantes_ok ? "badge-ok" : "badge-err"}`;
      invBadge.textContent = saude.todas_invariantes_ok
        ? "Todas as invariantes OK"
        : "Divergência detectada";
    }

    const tbodyTabelas = document.getElementById("tbody-gov-tabelas");
    if (tbodyTabelas) {
      const linhas = (saude.contagens_tabelas || []).map((item) => {
        const tr = document.createElement("tr");
        tr.appendChild(criarCelula("th", `${item.schema_nome}.${item.tabela}`, { scope: "row" }));
        tr.appendChild(
          criarCelula("td", formatarInteiro(item.registros), { className: "num-cell" }),
        );
        return tr;
      });
      tbodyTabelas.replaceChildren(...linhas);
    }

    const tbodyServicos = document.getElementById("tbody-gov-servicos");
    if (tbodyServicos) {
      const linhas = (saude.servicos || []).map((item) => {
        const tr = document.createElement("tr");
        tr.appendChild(criarCelula("th", item.servico_id, { scope: "row" }));
        tr.appendChild(criarCelula("td", item.nome));
        tr.appendChild(
          criarCelula("td", `${formatarInteiro(item.prazo_horas)} h`, { className: "num-cell" }),
        );
        return tr;
      });
      tbodyServicos.replaceChildren(...linhas);
    }

    const tbodyInv = document.getElementById("tbody-gov-invariantes");
    if (tbodyInv) {
      const linhas = (saude.invariantes_fontes || []).map((item) => {
        const tr = document.createElement("tr");
        if (item.fonte === "consolidado") {
          tr.dataset.consolidado = "true";
        }
        tr.appendChild(criarCelula("th", formatarFonte(item.fonte), { scope: "row" }));
        tr.appendChild(
          criarCelula("td", formatarInteiro(item.recebidos), { className: "num-cell" }),
        );
        tr.appendChild(
          criarCelula("td", formatarInteiro(item.aceitos), { className: "num-cell" }),
        );
        tr.appendChild(
          criarCelula("td", formatarInteiro(item.rejeitados), { className: "num-cell" }),
        );
        const tdOk = document.createElement("td");
        const badge = document.createElement("span");
        badge.className = `badge ${item.invariante_ok ? "badge-ok" : "badge-err"}`;
        badge.textContent = item.invariante_ok ? "OK" : "Divergente";
        tdOk.appendChild(badge);
        tr.appendChild(tdOk);
        return tr;
      });
      tbodyInv.replaceChildren(...linhas);
    }
  }

  function renderizarFaturas(evidencia) {
    atualizarTexto("gov-faturas-aviso", evidencia.aviso);
    atualizarTexto("kpi-gov-faturas-total", formatarInteiro(evidencia.total_faturas));
    atualizarTexto(
      "kpi-gov-faturas-cobertura",
      evidencia.mes_min && evidencia.mes_max
        ? `${formatarMesReferencia(evidencia.mes_min)} a ${formatarMesReferencia(evidencia.mes_max)} ` +
          `(${formatarInteiro(evidencia.meses_cobertos)} meses)`
        : "—",
    );

    const tbody = document.getElementById("tbody-gov-faturas-status");
    if (!tbody) {
      return;
    }
    const linhas = (evidencia.por_status_pagamento || []).map((item) => {
      const tr = document.createElement("tr");
      tr.appendChild(
        criarCelula("th", formatarStatusPagamento(item.status_pagamento), { scope: "row" }),
      );
      tr.appendChild(
        criarCelula("td", formatarInteiro(item.quantidade), { className: "num-cell" }),
      );
      tr.appendChild(
        criarCelula("td", `${formatarDecimal(item.volume_total_m3)} m³`, { className: "num-cell" }),
      );
      tr.appendChild(
        criarCelula("td", formatarMoedaBr(item.valor_total), { className: "num-cell" }),
      );
      return tr;
    });
    tbody.replaceChildren(...linhas);
  }

  function exibirConsultaSelecionada(arquivo) {
    const item = consultasCache.find((c) => c.arquivo === arquivo) || consultasCache[0];
    if (!item) {
      atualizarTexto("gov-sql-titulo", "—");
      atualizarTexto("governanca-sql-codigo", "");
      return;
    }
    atualizarTexto("gov-sql-titulo", item.titulo);
    atualizarTexto("governanca-sql-codigo", item.sql);
  }

  function renderizarConsultasSql(consultas) {
    consultasCache = consultas || [];
    const select = document.getElementById("select-gov-sql");
    if (!select) {
      return;
    }
    const valorAtual = select.value || consultasCache[0]?.arquivo || "";
    definirOpcoesSelect(
      select,
      consultasCache.map((c) => ({ value: c.arquivo, label: c.arquivo })),
      valorAtual,
      null,
    );
    exibirConsultaSelecionada(select.value);
  }

  function vincularEventos() {
    const select = document.getElementById("select-gov-sql");
    if (select) {
      select.addEventListener("change", () => {
        exibirConsultaSelecionada(select.value);
      });
    }
  }

  function limparParaBaseIndisponivel() {
    sequenciaRequisicao += 1;
    atualizarMensagemErro("governanca-erro-api", "");
    const conteudo = document.getElementById("governanca-conteudo");
    if (conteudo) conteudo.hidden = true;
  }

  async function carregar() {
    if (!obterEstadoPronto()) {
      limparParaBaseIndisponivel();
      return false;
    }

    const reqId = ++sequenciaRequisicao;
    const statusEl = document.getElementById("governanca-status-carregamento");
    if (statusEl) {
      statusEl.hidden = false;
      statusEl.textContent = "Executando verificações de governança e LGPD…";
    }
    atualizarMensagemErro("governanca-erro-api", "");

    let dados;
    try {
      const resp = await fetch("/api/governanca", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      dados = await resp.json();
    } catch (err) {
      if (reqId !== sequenciaRequisicao) return false;
      console.error("Falha ao carregar visão Verificação & Governança:", err);
      atualizarMensagemErro(
        "governanca-erro-api",
        'Não foi possível carregar as verificações de governança. Clique em "Atualizar dados".',
      );
      if (statusEl) statusEl.hidden = true;
      return false;
    }

    if (reqId !== sequenciaRequisicao) return false;
    if (statusEl) statusEl.hidden = true;

    if (!dados || !dados.pronto || !dados.auditoria_lgpd) {
      limparParaBaseIndisponivel();
      return false;
    }

    const conteudo = document.getElementById("governanca-conteudo");
    if (conteudo) conteudo.hidden = false;
    renderizarAuditoriaLgpd(dados.auditoria_lgpd);
    renderizarSaudeDw(dados.saude_dw);
    renderizarFaturas(dados.evidencia_faturas);
    renderizarConsultasSql(dados.consultas_sql || []);
    aoCarregarComSucesso?.();
    return true;
  }

  vincularEventos();

  return {
    carregar,
    limparParaBaseIndisponivel,
  };
}
