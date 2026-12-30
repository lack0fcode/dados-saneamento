import {
  formatarDataBr,
  formatarDataHoraBr,
  formatarDuracaoSegundos,
  formatarFonte,
  formatarInteiro,
  formatarMotivoRejeicao,
  formatarPercentual,
  formatarStatusCarga,
} from "../formatters.js";
import { montarQueryQualidade } from "../state.js";
import {
  CORES,
  atualizarMensagemErro,
  atualizarTexto,
  criarCelula,
  criarCelulaBadge,
  definirOpcoesSelect,
  destruirGrafico,
  prepararCanvasGrafico,
  renderizarPaginacao,
} from "../ui.js";

const TAMANHO_PAGINA_PADRAO = 20;

export function criarControladorQualidade({ obterEstadoPronto, aoCarregarComSucesso }) {
  const graficos = new Map();
  let estadoFiltros = {
    fonte: "",
    motivo: "",
    busca: "",
    pagina: 1,
    tamanho_pagina: TAMANHO_PAGINA_PADRAO,
  };
  let ultimasPaginas = 0;
  let sequenciaRequisicao = 0;

  function obterElementos() {
    return {
      form: document.getElementById("form-filtros-qualidade"),
      fonte: document.getElementById("filtro-qual-fonte"),
      motivo: document.getElementById("filtro-qual-motivo"),
      btnLimpar: document.getElementById("btn-limpar-filtros-qualidade"),
      formBusca: document.getElementById("form-busca-qual-rejeitados"),
      busca: document.getElementById("filtro-qual-busca"),
      btnLimparBusca: document.getElementById("btn-limpar-qual-busca"),
      btnPrev: document.getElementById("btn-qual-pag-anterior"),
      btnNext: document.getElementById("btn-qual-pag-proxima"),
    };
  }

  function sincronizarFormulario() {
    const els = obterElementos();
    if (els.fonte) els.fonte.value = estadoFiltros.fonte;
    if (els.motivo) els.motivo.value = estadoFiltros.motivo;
    if (els.busca) els.busca.value = estadoFiltros.busca;
  }

  function atualizarAvisosEscopo(filtros) {
    const motivoAtivo = Boolean(filtros.motivo);
    const nota = document.getElementById("nota-qual-motivo-escopo");
    if (nota) {
      nota.dataset.avisoAtivo = String(motivoAtivo);
      nota.textContent = motivoAtivo
        ? `Motivo "${formatarMotivoRejeicao(filtros.motivo)}" filtra apenas os visuais de quality.rejeitados (gráfico e tabela).`
        : "O filtro de Motivo atua apenas sobre quality.rejeitados (gráfico por motivo e tabela detalhada).";
    }

    const fonteAtiva = Boolean(filtros.fonte);
    const notaHist = document.getElementById("nota-qual-historico-fonte");
    if (notaHist) {
      notaHist.dataset.avisoAtivo = String(fonteAtiva);
      notaHist.textContent = fonteAtiva
        ? `Totais do histórico filtrados para a Fonte "${formatarFonte(filtros.fonte)}" (execuções com falha permanecem visíveis).`
        : "Exibindo totais consolidados de todas as Fontes (execuções com falha são sempre preservadas).";
    }
  }

  function renderizarAlertaAdr0002(dados) {
    const banner = document.getElementById("qualidade-alerta-falha");
    const msg = document.getElementById("qualidade-alerta-falha-mensagem");
    if (!banner || !msg) {
      return;
    }
    if (dados.alerta_ultima_carga_falhou && dados.ultima_carga_geral && dados.ultima_carga_sucesso) {
      const f = dados.ultima_carga_geral;
      const u = dados.ultima_carga_sucesso;
      const detalhe = f.mensagem_erro ? ` Detalhe: ${f.mensagem_erro}` : "";
      msg.textContent =
        `A execução mais recente (#${f.carga_id} em ${formatarDataBr(f.data_carga)}) terminou em falha. ` +
        `Os cartões e Registros Rejeitados permanecem ancorados na última Carga com sucesso ` +
        `(#${u.carga_id} em ${formatarDataBr(u.data_carga)}), conforme ADR 0002.${detalhe}`;
      banner.hidden = false;
    } else {
      banner.hidden = true;
    }
  }

  function renderizarKpis(dados) {
    const kpis = dados.kpis;
    const u = dados.ultima_carga_sucesso;
    atualizarTexto("kpi-qual-taxa-valor", formatarPercentual(kpis.taxa_rejeicao_pct));
    atualizarTexto(
      "kpi-qual-taxa-detalhe",
      u ? `Carga #${u.carga_id} · ${formatarDataBr(u.data_carga)}` : `Carga #${kpis.carga_id}`,
    );
    atualizarTexto("kpi-qual-recebidos-valor", formatarInteiro(kpis.recebidos));
    atualizarTexto("kpi-qual-aceitos-valor", formatarInteiro(kpis.aceitos));
    atualizarTexto("kpi-qual-rejeitados-valor", formatarInteiro(kpis.rejeitados));
    const geral = dados.ultima_carga_geral;
    atualizarTexto(
      "kpi-qual-ultima-geral-valor",
      geral ? formatarStatusCarga(geral.status) : "—",
    );
    atualizarTexto(
      "kpi-qual-ultima-geral-detalhe",
      geral ? `Carga #${geral.carga_id} · ${formatarDataBr(geral.data_carga)}` : "—",
    );
  }

  function renderizarMatriz(linhasMatriz) {
    const tbody = document.getElementById("tbody-qual-matriz");
    if (!tbody) {
      return;
    }
    const linhas = (linhasMatriz || []).map((item) => {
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
      tr.appendChild(
        criarCelula("td", formatarPercentual(item.taxa_rejeicao_pct), { className: "num-cell" }),
      );
      const ok = item.recebidos === item.aceitos + item.rejeitados;
      tr.appendChild(
        criarCelulaBadge(ok ? "OK" : "Divergente", ok ? "badge-ok" : "badge-err"),
      );
      return tr;
    });
    tbody.replaceChildren(...linhas);
  }

  function renderizarGraficoMotivos(serie) {
    const ctx = prepararCanvasGrafico(
      graficos,
      "qual-motivos",
      "chart-qualidade-motivos",
      "vazio-qualidade-motivos",
      !serie || serie.length === 0,
      "Nenhum Registro Rejeitado encontrado para os filtros aplicados.",
    );
    if (!ctx) {
      return;
    }
    const { ChartCtor, canvas } = ctx;
    const chart = new ChartCtor(canvas, {
      type: "bar",
      data: {
        labels: serie.map((item) => formatarMotivoRejeicao(item.motivo)),
        datasets: [
          {
            label: "Registros Rejeitados",
            data: serie.map((item) => item.quantidade),
            backgroundColor: CORES.reclamacoesBar,
            borderRadius: 4,
          },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        onClick(_event, elements) {
          const item = elements?.[0] ? serie[elements[0].index] : null;
          if (!item) return;
          const proximoMotivo = estadoFiltros.motivo === item.motivo ? "" : item.motivo;
          estadoFiltros = { ...estadoFiltros, motivo: proximoMotivo, pagina: 1 };
          sincronizarFormulario();
          atualizarAvisosEscopo(estadoFiltros);
          if (obterEstadoPronto()) {
            void carregar();
          }
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label(tCtx) {
                return `Rejeitados: ${formatarInteiro(tCtx.parsed.x)}`;
              },
            },
          },
        },
        scales: {
          x: {
            beginAtZero: true,
            title: { display: true, text: "Registros Rejeitados" },
            grid: { color: CORES.grid },
          },
        },
      },
    });
    graficos.set("qual-motivos", chart);
  }

  function renderizarTabelaRejeitados(paginado) {
    const tbody = document.getElementById("tbody-qual-rejeitados");
    const vazio = document.getElementById("vazio-qual-rejeitados");
    const itens = paginado?.itens || [];
    ultimasPaginas = Number(paginado?.total_paginas || 0);

    if (tbody) {
      const linhas = itens.map((item) => {
        const tr = document.createElement("tr");
        tr.appendChild(criarCelula("th", item.registro_identificador, { scope: "row" }));
        tr.appendChild(criarCelula("td", formatarFonte(item.fonte)));
        tr.appendChild(criarCelula("td", formatarMotivoRejeicao(item.motivo)));
        tr.appendChild(criarCelula("td", item.detalhe));
        tr.appendChild(criarCelula("td", formatarDataHoraBr(item.registrado_em)));
        return tr;
      });
      tbody.replaceChildren(...linhas);
    }

    if (vazio) {
      vazio.hidden = itens.length > 0;
    }

    renderizarPaginacao({
      infoId: "info-qual-paginacao",
      prevId: "btn-qual-pag-anterior",
      nextId: "btn-qual-pag-proxima",
      paginacao: paginado,
      rotuloItem: "Registros Rejeitados",
      rotuloTotalSemBusca: "no recorte atual",
    });
  }

  function renderizarHistorico(historico) {
    const tbody = document.getElementById("tbody-qual-historico");
    if (!tbody) {
      return;
    }
    const linhas = (historico || []).map((item) => {
      const tr = document.createElement("tr");
      tr.appendChild(criarCelula("th", `#${item.carga_id}`, { scope: "row" }));
      tr.appendChild(criarCelula("td", formatarDataBr(item.data_carga)));

      const classe =
        item.status === "sucesso"
          ? "badge-ok"
          : item.status === "falha"
            ? "badge-err"
            : "badge-warn";
      tr.appendChild(criarCelulaBadge(formatarStatusCarga(item.status), classe));

      tr.appendChild(
        criarCelula("td", formatarDuracaoSegundos(item.duracao_segundos), { className: "num-cell" }),
      );
      tr.appendChild(
        criarCelula("td", formatarInteiro(item.total_recebidos), { className: "num-cell" }),
      );
      tr.appendChild(
        criarCelula("td", formatarInteiro(item.total_aceitos), { className: "num-cell" }),
      );
      tr.appendChild(
        criarCelula("td", formatarInteiro(item.total_rejeitados), { className: "num-cell" }),
      );
      tr.appendChild(
        criarCelula("td", formatarPercentual(item.taxa_rejeicao_pct), { className: "num-cell" }),
      );
      tr.appendChild(criarCelula("td", item.mensagem_erro || "—"));
      return tr;
    });
    tbody.replaceChildren(...linhas);
  }

  function vincularEventos() {
    const els = obterElementos();
    if (els.form) {
      els.form.addEventListener("submit", (event) => {
        event.preventDefault();
        estadoFiltros = {
          ...estadoFiltros,
          fonte: (els.fonte?.value || "").trim(),
          motivo: (els.motivo?.value || "").trim(),
          pagina: 1,
        };
        atualizarAvisosEscopo(estadoFiltros);
        if (obterEstadoPronto()) {
          void carregar();
        }
      });
    }

    if (els.btnLimpar) {
      els.btnLimpar.addEventListener("click", () => {
        estadoFiltros = {
          fonte: "",
          motivo: "",
          busca: "",
          pagina: 1,
          tamanho_pagina: TAMANHO_PAGINA_PADRAO,
        };
        sincronizarFormulario();
        atualizarAvisosEscopo(estadoFiltros);
        if (obterEstadoPronto()) {
          void carregar();
        }
      });
    }

    if (els.formBusca) {
      els.formBusca.addEventListener("submit", (event) => {
        event.preventDefault();
        estadoFiltros = {
          ...estadoFiltros,
          busca: (els.busca?.value || "").trim(),
          pagina: 1,
        };
        if (obterEstadoPronto()) {
          void carregar();
        }
      });
    }

    if (els.btnLimparBusca) {
      els.btnLimparBusca.addEventListener("click", () => {
        if (els.busca) els.busca.value = "";
        estadoFiltros = { ...estadoFiltros, busca: "", pagina: 1 };
        if (obterEstadoPronto()) {
          void carregar();
        }
      });
    }

    if (els.btnPrev) {
      els.btnPrev.addEventListener("click", () => {
        if (estadoFiltros.pagina <= 1) return;
        estadoFiltros = { ...estadoFiltros, pagina: estadoFiltros.pagina - 1 };
        if (obterEstadoPronto()) {
          void carregar();
        }
      });
    }

    if (els.btnNext) {
      els.btnNext.addEventListener("click", () => {
        if (estadoFiltros.pagina >= ultimasPaginas) return;
        estadoFiltros = { ...estadoFiltros, pagina: estadoFiltros.pagina + 1 };
        if (obterEstadoPronto()) {
          void carregar();
        }
      });
    }
  }

  function atualizarMetadadosFiltros(filtrosMeta) {
    if (!filtrosMeta || !filtrosMeta.pronto) {
      return;
    }
    const els = obterElementos();
    definirOpcoesSelect(
      els.fonte,
      (filtrosMeta.fontes || []).map((f) => ({ value: f, label: formatarFonte(f) })),
      estadoFiltros.fonte,
      "Todas as fontes",
    );
    definirOpcoesSelect(
      els.motivo,
      (filtrosMeta.motivos_rejeicao || []).map((m) => ({
        value: m,
        label: formatarMotivoRejeicao(m),
      })),
      estadoFiltros.motivo,
      "Todos os motivos",
    );
    estadoFiltros = {
      ...estadoFiltros,
      fonte: els.fonte?.value ?? estadoFiltros.fonte,
      motivo: els.motivo?.value ?? estadoFiltros.motivo,
    };
    sincronizarFormulario();
    atualizarAvisosEscopo(estadoFiltros);
  }

  function limparParaBaseIndisponivel() {
    sequenciaRequisicao += 1;
    for (const chave of Array.from(graficos.keys())) {
      destruirGrafico(graficos, chave);
    }
    atualizarMensagemErro("qualidade-erro-api", "");
    const conteudo = document.getElementById("qualidade-conteudo");
    if (conteudo) conteudo.hidden = true;
  }

  async function carregar() {
    if (!obterEstadoPronto()) {
      limparParaBaseIndisponivel();
      return false;
    }

    const reqId = ++sequenciaRequisicao;
    const statusEl = document.getElementById("qualidade-status-carregamento");
    if (statusEl) {
      statusEl.hidden = false;
      statusEl.textContent = "Carregando dados de qualidade…";
    }
    atualizarMensagemErro("qualidade-erro-api", "");

    const query = montarQueryQualidade(estadoFiltros).toString();
    const url = query ? `/api/qualidade?${query}` : "/api/qualidade";

    let dados;
    try {
      const resp = await fetch(url, { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      dados = await resp.json();
    } catch (err) {
      if (reqId !== sequenciaRequisicao) return false;
      console.error("Falha ao carregar visão Qualidade:", err);
      atualizarMensagemErro(
        "qualidade-erro-api",
        'Não foi possível carregar os dados de qualidade. Clique em "Atualizar dados".',
      );
      if (statusEl) statusEl.hidden = true;
      return false;
    }

    if (reqId !== sequenciaRequisicao) return false;
    if (statusEl) statusEl.hidden = true;

    if (!dados || !dados.pronto || !dados.kpis) {
      limparParaBaseIndisponivel();
      return false;
    }

    const conteudo = document.getElementById("qualidade-conteudo");
    if (conteudo) conteudo.hidden = false;
    atualizarAvisosEscopo(estadoFiltros);
    renderizarAlertaAdr0002(dados);
    renderizarKpis(dados);
    renderizarMatriz(dados.taxa_rejeicao_por_fonte || []);
    renderizarGraficoMotivos(dados.rejeitados_por_motivo || []);
    renderizarTabelaRejeitados(dados.rejeitados || null);
    renderizarHistorico(dados.historico_cargas || []);
    aoCarregarComSucesso?.();
    return true;
  }

  vincularEventos();
  atualizarAvisosEscopo(estadoFiltros);

  return {
    atualizarMetadadosFiltros,
    carregar,
    limparParaBaseIndisponivel,
  };
}
