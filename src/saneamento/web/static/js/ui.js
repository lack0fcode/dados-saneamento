export const CORES = {
  accent: "#0b6e75",
  accentSoft: "rgba(11, 110, 117, 0.25)",
  accentBar: "rgba(11, 110, 117, 0.85)",
  slateBar: "rgba(70, 91, 107, 0.35)",
  slateBorder: "#465b6b",
  prazoLine: "#c47d0e",
  prazoSoft: "rgba(196, 125, 14, 0.18)",
  reclamacoesBar: "rgba(176, 58, 46, 0.82)",
  backlogAberta: "#c47d0e",
  backlogAndamento: "#0b6e75",
  chuvaBar: "rgba(37, 99, 171, 0.42)",
  chuvaBorder: "#2563ab",
  entupimentoBar: "rgba(196, 125, 14, 0.82)",
  vazamentoBar: "rgba(176, 58, 46, 0.82)",
  grid: "#e3eaef",
};

export function atualizarTexto(id, texto) {
  const el = document.getElementById(id);
  if (el) {
    el.textContent = texto;
  }
}

export function definirOpcoesSelect(select, opcoes, valorAtual, rotuloPadrao) {
  if (!select) {
    return;
  }
  const itens = [];
  if (rotuloPadrao !== null) {
    const primeiro = document.createElement("option");
    primeiro.value = "";
    primeiro.textContent = rotuloPadrao;
    itens.push(primeiro);
  }

  let valorEncontrado = false;
  for (const opcao of opcoes) {
    const el = document.createElement("option");
    el.value = opcao.value;
    el.textContent = opcao.label;
    if (opcao.value === valorAtual) {
      valorEncontrado = true;
    }
    itens.push(el);
  }

  select.replaceChildren(...itens);
  if (rotuloPadrao !== null) {
    select.value = valorEncontrado ? valorAtual : "";
  } else if (valorEncontrado) {
    select.value = valorAtual;
  } else if (opcoes.length > 0) {
    select.value = opcoes[0].value;
  }
}

export function destruirGrafico(mapa, chave) {
  const existente = mapa.get(chave);
  if (existente && typeof existente.destroy === "function") {
    existente.destroy();
  }
  mapa.delete(chave);
}

export function alternarEstadoVazio(canvasId, vazioId, semDados, mensagem) {
  const canvas = document.getElementById(canvasId);
  const vazio = document.getElementById(vazioId);
  if (canvas) {
    canvas.hidden = semDados;
  }
  if (vazio) {
    vazio.hidden = !semDados;
    if (mensagem) {
      vazio.textContent = mensagem;
    }
  }
}

export function prepararCanvasGrafico(graficos, chave, canvasId, vazioId, semDados, mensagemVazio) {
  const ChartCtor = window.Chart;
  destruirGrafico(graficos, chave);
  if (semDados) {
    alternarEstadoVazio(canvasId, vazioId, true, mensagemVazio);
    return null;
  }
  alternarEstadoVazio(canvasId, vazioId, false);
  const canvas = document.getElementById(canvasId);
  if (!canvas || typeof ChartCtor !== "function") {
    return null;
  }
  return { ChartCtor, canvas };
}

export function criarCelula(tagName, texto, { scope = null, className = null } = {}) {
  const cell = document.createElement(tagName);
  cell.textContent = texto;
  if (scope) {
    cell.setAttribute("scope", scope);
  }
  if (className) {
    cell.className = className;
  }
  return cell;
}

export function criarCelulaBadge(texto, classeBadge) {
  const cell = document.createElement("td");
  const badge = document.createElement("span");
  badge.className = `badge ${classeBadge}`;
  badge.textContent = texto;
  cell.appendChild(badge);
  return cell;
}

export function validarPeriodo(filtros) {
  if (filtros.data_inicio && filtros.data_fim && filtros.data_inicio > filtros.data_fim) {
    return "A data inicial deve ser menor ou igual à data final.";
  }
  return null;
}

export function renderizarPaginacao({
  infoId,
  prevId,
  nextId,
  paginacao,
  rotuloItem,
  rotuloTotalSemBusca = null,
}) {
  const totalItens = Number(paginacao?.total_itens || 0);
  const totalSemBusca = Number(paginacao?.total_sem_busca ?? totalItens);
  const pagina = Number(paginacao?.pagina || 1);
  const totalPaginas = Number(paginacao?.total_paginas || 0);

  const infoEl = document.getElementById(infoId);
  if (infoEl) {
    if (totalItens === 0) {
      infoEl.textContent =
        totalSemBusca > 0 && rotuloTotalSemBusca
          ? `0 ${rotuloItem} para a busca (${totalSemBusca} ${rotuloTotalSemBusca}).`
          : `0 ${rotuloItem} encontrados.`;
    } else {
      const sufixoBusca =
        totalItens !== totalSemBusca && rotuloTotalSemBusca
          ? ` (de ${totalSemBusca} ${rotuloTotalSemBusca})`
          : "";
      infoEl.textContent =
        `Página ${pagina} de ${totalPaginas} · ${totalItens} ${rotuloItem}${sufixoBusca}`;
    }
  }

  const prevBtn = document.getElementById(prevId);
  if (prevBtn) {
    prevBtn.disabled = pagina <= 1 || totalPaginas === 0;
  }

  const nextBtn = document.getElementById(nextId);
  if (nextBtn) {
    nextBtn.disabled = totalPaginas === 0 || pagina >= totalPaginas;
  }
}

export function atualizarMensagemErro(id, mensagem) {
  const el = document.getElementById(id);
  if (!el) {
    return;
  }
  if (mensagem) {
    el.textContent = mensagem;
    el.hidden = false;
  } else {
    el.textContent = "";
    el.hidden = true;
  }
}
