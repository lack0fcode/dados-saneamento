import { formatarDataBr, formatarInteiro, formatarPercentual } from "./formatters.js";
import { criarControladorGerencial } from "./gerencial.js";

const APP_TITLE_SUFFIX = "Central de Dados de Esgoto e Atendimento";

function inicializarAbas(aoAtivarAba) {
  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
  const panels = new Map();

  for (const tab of tabs) {
    const id = tab.dataset.tab;
    const panel = document.getElementById(`panel-${id}`);
    if (panel) {
      panels.set(tab, panel);
    }
  }

  function ativarAba(selecionada, moverFoco = false) {
    for (const tab of tabs) {
      const ativa = tab === selecionada;
      tab.setAttribute("aria-selected", String(ativa));
      tab.tabIndex = ativa ? 0 : -1;

      const panel = panels.get(tab);
      if (panel) {
        if (ativa) {
          panel.removeAttribute("hidden");
          panel.tabIndex = 0;
        } else {
          panel.setAttribute("hidden", "until-found");
          panel.removeAttribute("tabindex");
        }
      }
    }

    const tituloAba = selecionada.dataset.title || selecionada.textContent.trim();
    document.title = `${tituloAba} | ${APP_TITLE_SUFFIX}`;
    selecionada.scrollIntoView({ block: "nearest", inline: "nearest" });
    if (moverFoco) {
      selecionada.focus();
    }

    if (typeof aoAtivarAba === "function" && selecionada.dataset.tab) {
      aoAtivarAba(selecionada.dataset.tab);
    }
  }

  for (const [index, tab] of tabs.entries()) {
    tab.addEventListener("click", () => ativarAba(tab, false));
    tab.addEventListener("keydown", (event) => {
      let destino = null;
      if (event.key === "ArrowRight") {
        destino = tabs[(index + 1) % tabs.length];
      } else if (event.key === "ArrowLeft") {
        destino = tabs[(index - 1 + tabs.length) % tabs.length];
      } else if (event.key === "Home") {
        destino = tabs[0];
      } else if (event.key === "End") {
        destino = tabs[tabs.length - 1];
      }

      if (destino) {
        event.preventDefault();
        ativarAba(destino, true);
      }
    });

    const panel = panels.get(tab);
    if (panel) {
      panel.addEventListener("beforematch", () => ativarAba(tab, false));
    }
  }
}

function atualizarStatusChartJs() {
  const el = document.getElementById("status-chartjs");
  if (!el) {
    return;
  }
  if (typeof window.Chart === "function") {
    const versao = window.Chart.version || "local";
    el.textContent = `Chart.js v${versao} (local/offline)`;
  } else {
    el.textContent = "Chart.js local não carregado";
  }
}

function renderizarStatus(status) {
  const pill = document.getElementById("status-carga");
  const pillTexto = document.getElementById("status-carga-texto");
  const bannerEstado = document.getElementById("banner-estado");
  const bannerTitulo = document.getElementById("banner-estado-titulo");
  const bannerMensagem = document.getElementById("banner-estado-mensagem");
  const bannerComando = document.getElementById("banner-estado-comando");
  const bannerFalha = document.getElementById("banner-alerta-falha");
  const bannerFalhaMsg = document.getElementById("banner-alerta-falha-mensagem");

  if (!pill || !pillTexto || !bannerEstado || !bannerTitulo || !bannerMensagem || !bannerComando) {
    return;
  }

  if (status.pronto && status.ultima_carga_sucesso) {
    const u = status.ultima_carga_sucesso;
    const dataBr = formatarDataBr(u.data_carga);
    const rej = formatarInteiro(u.total_rejeitados);
    const rec = formatarInteiro(u.total_recebidos);
    const taxa = formatarPercentual(u.taxa_rejeicao_pct);

    if (status.alerta_ultima_carga_falhou && status.ultima_carga_geral) {
      pill.dataset.estado = "alerta";
      pillTexto.textContent =
        `Carga #${u.carga_id} (${dataBr}) · ` +
        `última execução #${status.ultima_carga_geral.carga_id} falhou`;
    } else {
      pill.dataset.estado = "pronto";
      pillTexto.textContent = `Carga #${u.carga_id} · ${dataBr} · ${rej}/${rec} rejeitados (${taxa})`;
    }
    bannerEstado.hidden = true;
  } else {
    pill.dataset.estado = status.estado || "sem_carga";
    const titulos = {
      sem_carga: "Nenhuma Carga com sucesso encontrada",
      nao_inicializado: "Banco de dados ainda não inicializado",
      banco_indisponivel: "PostgreSQL indisponível",
      erro: "Não foi possível consultar o servidor local",
    };
    const rotulos = {
      sem_carga: "Sem Carga com sucesso",
      nao_inicializado: "Banco não inicializado",
      banco_indisponivel: "Banco indisponível",
      erro: "Falha ao consultar API local",
    };
    pillTexto.textContent = rotulos[status.estado] || "Aguardando Carga";
    bannerTitulo.textContent = titulos[status.estado] || "Base indisponível";
    bannerMensagem.textContent =
      status.mensagem || "Execute make run para inicializar o banco e carregar os dados.";
    bannerComando.textContent = status.comando_sugerido || "make run";
    bannerEstado.hidden = false;
  }

  if (bannerFalha && bannerFalhaMsg) {
    if (status.alerta_ultima_carga_falhou && status.ultima_carga_geral) {
      const f = status.ultima_carga_geral;
      const detalhe = f.mensagem_erro ? ` Detalhe: ${f.mensagem_erro}` : "";
      const prefixo = status.pronto
        ? `A execução #${f.carga_id} (${formatarDataBr(f.data_carga)}) terminou em falha. Os dados da última Carga com sucesso permanecem preservados.`
        : `A execução #${f.carga_id} (${formatarDataBr(f.data_carga)}) terminou em falha antes de existir uma Carga com sucesso.`;
      bannerFalhaMsg.textContent = `${prefixo}${detalhe}`;
      bannerFalha.hidden = false;
    } else {
      bannerFalha.hidden = true;
    }
  }
}

function renderizarFiltros(filtros) {
  const strip = document.getElementById("resumo-filtros");
  if (!strip) {
    return;
  }

  if (!filtros.pronto) {
    strip.hidden = true;
    return;
  }

  const dataRef = document.getElementById("meta-data-referencia");
  const periodo = document.getElementById("meta-periodo");
  const bairros = document.getElementById("meta-bairros");
  const categorias = document.getElementById("meta-categorias");
  const servicos = document.getElementById("meta-servicos");
  const fontes = document.getElementById("meta-fontes");
  const tiposChamado = document.getElementById("meta-tipos-chamado");
  const motivosRejeicao = document.getElementById("meta-motivos-rejeicao");

  if (dataRef) {
    dataRef.textContent = formatarDataBr(filtros.data_referencia_padrao);
  }
  if (periodo) {
    const p = filtros.periodo || {};
    periodo.textContent =
      p.data_min && p.data_max
        ? `${formatarDataBr(p.data_min)} a ${formatarDataBr(p.data_max)}`
        : "—";
  }
  if (bairros) {
    bairros.textContent = `${formatarInteiro(filtros.bairros.length)} disponíveis`;
  }
  if (categorias) {
    categorias.textContent = filtros.categorias.join(", ") || "—";
  }
  if (servicos) {
    servicos.textContent = `${formatarInteiro(filtros.servicos.length)} cadastrados`;
  }
  if (fontes) {
    fontes.textContent = `${formatarInteiro(filtros.fontes.length)} integradas`;
  }
  if (tiposChamado) {
    tiposChamado.textContent = filtros.tipos_chamado.join(", ") || "—";
  }
  if (motivosRejeicao) {
    motivosRejeicao.textContent = `${formatarInteiro(filtros.motivos_rejeicao.length)} canônicos`;
  }

  strip.hidden = false;
}

let dadosProntos = false;
let abaAtiva = "gerencial";
let ultimosFiltrosMeta = null;
const abasCarregadas = new Set();
const controladoresLazy = new Map();
const promessasModulos = new Map();

const gerencialController = criarControladorGerencial({
  obterEstadoPronto: () => dadosProntos,
  aoCarregarComSucesso: () => {
    abasCarregadas.add("gerencial");
  },
  aoAlterarFiltrosCompartilhados: () => {
    abasCarregadas.delete("operacional");
    controladoresLazy.get("operacional")?.sincronizarComUrl?.();
  },
});

const factoriesLazy = {
  operacional: async () => {
    const mod = await import("./views/operacional.js");
    return mod.criarControladorOperacional({
      obterEstadoPronto: () => dadosProntos,
      aoCarregarComSucesso: () => {
        abasCarregadas.add("operacional");
      },
      aoAlterarFiltrosCompartilhados: () => {
        abasCarregadas.delete("gerencial");
        gerencialController.sincronizarComUrl();
      },
    });
  },
  qualidade: async () => {
    const mod = await import("./views/qualidade.js");
    return mod.criarControladorQualidade({
      obterEstadoPronto: () => dadosProntos,
      aoCarregarComSucesso: () => {
        abasCarregadas.add("qualidade");
      },
    });
  },
  governanca: async () => {
    const mod = await import("./views/governanca.js");
    return mod.criarControladorGovernanca({
      obterEstadoPronto: () => dadosProntos,
      aoCarregarComSucesso: () => {
        abasCarregadas.add("governanca");
      },
    });
  },
};

async function obterControladorLazy(abaId) {
  if (controladoresLazy.has(abaId)) {
    return controladoresLazy.get(abaId);
  }
  const factory = factoriesLazy[abaId];
  if (!factory) {
    return null;
  }
  if (!promessasModulos.has(abaId)) {
    promessasModulos.set(
      abaId,
      factory()
        .then((ctrl) => {
          controladoresLazy.set(abaId, ctrl);
          if (ultimosFiltrosMeta) {
            ctrl.atualizarMetadadosFiltros?.(ultimosFiltrosMeta);
          }
          return ctrl;
        })
        .catch((err) => {
          promessasModulos.delete(abaId);
          throw err;
        }),
    );
  }
  return promessasModulos.get(abaId);
}

async function carregarAbaSeNecessario(abaId) {
  if (!dadosProntos || abasCarregadas.has(abaId)) {
    return;
  }
  if (abaId === "gerencial") {
    const ok = await gerencialController.carregar();
    if (ok) {
      abasCarregadas.add("gerencial");
    }
    return;
  }
  let ctrl;
  try {
    ctrl = await obterControladorLazy(abaId);
  } catch (err) {
    console.error(`Falha ao carregar módulo da aba ${abaId}:`, err);
    return;
  }
  if (!ctrl || abaAtiva !== abaId || !dadosProntos) {
    return;
  }
  ctrl.sincronizarComUrl?.();
  if (ultimosFiltrosMeta) {
    ctrl.atualizarMetadadosFiltros?.(ultimosFiltrosMeta);
  }
  const ok = await ctrl.carregar();
  if (ok) {
    abasCarregadas.add(abaId);
  }
}

function limparTodosControladores() {
  gerencialController.limparParaBaseIndisponivel();
  for (const ctrl of controladoresLazy.values()) {
    ctrl.limparParaBaseIndisponivel?.();
  }
}

async function carregarDados() {
  const botao = document.getElementById("btn-atualizar");

  if (botao) {
    botao.disabled = true;
    botao.setAttribute("aria-busy", "true");
  }

  abasCarregadas.clear();

  let statusData;
  let filtrosData;

  try {
    try {
      const [statusResp, filtrosResp] = await Promise.all([
        fetch("/api/status", { cache: "no-store" }),
        fetch("/api/filtros", { cache: "no-store" }),
      ]);

      if (!statusResp.ok || !filtrosResp.ok) {
        throw new Error(`HTTP ${statusResp.status}/${filtrosResp.status}`);
      }

      [statusData, filtrosData] = await Promise.all([
        statusResp.json(),
        filtrosResp.json(),
      ]);
    } catch (err) {
      console.error("Falha ao consultar API local:", err);
      dadosProntos = false;
      ultimosFiltrosMeta = null;
      limparTodosControladores();
      renderizarStatus({
        pronto: false,
        estado: "erro",
        alerta_ultima_carga_falhou: false,
        ultima_carga_sucesso: null,
        ultima_carga_geral: null,
        mensagem:
          'Verifique se o servidor make web está ativo e tente clicar em "Atualizar dados".',
        comando_sugerido: "make web",
      });
      renderizarFiltros({ pronto: false });
      return;
    }

    dadosProntos = Boolean(statusData.pronto && filtrosData.pronto);
    renderizarStatus(statusData);
    renderizarFiltros(filtrosData);

    if (dadosProntos) {
      ultimosFiltrosMeta = filtrosData;
      gerencialController.atualizarMetadadosFiltros(filtrosData);
      for (const ctrl of controladoresLazy.values()) {
        ctrl.atualizarMetadadosFiltros?.(filtrosData);
      }
      await carregarAbaSeNecessario(abaAtiva);
    } else {
      ultimosFiltrosMeta = null;
      limparTodosControladores();
    }
  } finally {
    if (botao) {
      botao.disabled = false;
      botao.removeAttribute("aria-busy");
    }
  }
}

document.addEventListener("DOMContentLoaded", () => {
  inicializarAbas((abaId) => {
    abaAtiva = abaId;
    void carregarAbaSeNecessario(abaId);
  });
  atualizarStatusChartJs();

  const botao = document.getElementById("btn-atualizar");
  if (botao) {
    botao.addEventListener("click", () => {
      void carregarDados();
    });
  }

  void carregarDados();
});
