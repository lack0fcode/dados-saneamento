import {
  formatarCategoria,
  formatarDataBr,
  formatarDecimal,
  formatarHoras,
  formatarInteiro,
  formatarMesAno,
  formatarPercentual,
} from "./formatters.js";
import {
  lerFiltrosCompartilhadosUrl,
  montarQueryGerencial,
  sincronizarFiltrosCompartilhadosUrl,
} from "./state.js";

const CORES = {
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
  grid: "#e3eaef",
  texto: "#13222e",
  textoSuave: "#465b6b",
};

function definirOpcoesSelect(select, opcoes, valorAtual, rotuloPadrao) {
  if (!select) {
    return;
  }
  const primeiro = document.createElement("option");
  primeiro.value = "";
  primeiro.textContent = rotuloPadrao;
  const itens = [primeiro];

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
  select.value = valorEncontrado ? valorAtual : "";
}

function destruirGrafico(mapa, chave) {
  const existente = mapa.get(chave);
  if (existente && typeof existente.destroy === "function") {
    existente.destroy();
  }
  mapa.delete(chave);
}

function alternarEstadoVazio(canvasId, vazioId, semDados, mensagem) {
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

export function criarControladorGerencial({ obterEstadoPronto }) {
  const graficos = new Map();
  const filtrosIniciais = lerFiltrosCompartilhadosUrl();
  let estadoFiltros = {
    data_inicio: filtrosIniciais.data_inicio,
    data_fim: filtrosIniciais.data_fim,
    bairro: filtrosIniciais.bairro,
    categoria: "",
    servico_id: filtrosIniciais.servico_id,
  };
  let filtrosAplicadosNaUi = false;
  let sequenciaRequisicao = 0;

  function obterElementosFiltro() {
    return {
      form: document.getElementById("form-filtros-gerencial"),
      dataInicio: document.getElementById("filtro-gerencial-inicio"),
      dataFim: document.getElementById("filtro-gerencial-fim"),
      bairro: document.getElementById("filtro-gerencial-bairro"),
      categoria: document.getElementById("filtro-gerencial-categoria"),
      servico: document.getElementById("filtro-gerencial-servico"),
      btnLimpar: document.getElementById("btn-limpar-filtros-gerencial"),
      erroFiltros: document.getElementById("gerencial-erro-filtros"),
    };
  }

  function lerFiltrosDoFormulario() {
    const els = obterElementosFiltro();
    return {
      data_inicio: (els.dataInicio?.value || "").trim(),
      data_fim: (els.dataFim?.value || "").trim(),
      bairro: (els.bairro?.value || "").trim(),
      categoria: (els.categoria?.value || "").trim(),
      servico_id: (els.servico?.value || "").trim(),
    };
  }

  function sincronizarFormularioComEstado() {
    const els = obterElementosFiltro();
    if (els.dataInicio) {
      els.dataInicio.value = estadoFiltros.data_inicio;
    }
    if (els.dataFim) {
      els.dataFim.value = estadoFiltros.data_fim;
    }
    if (els.bairro) {
      els.bairro.value = estadoFiltros.bairro;
    }
    if (els.categoria) {
      els.categoria.value = estadoFiltros.categoria;
    }
    if (els.servico) {
      els.servico.value = estadoFiltros.servico_id;
    }
  }

  function limparErroValidacao() {
    const els = obterElementosFiltro();
    if (els.dataInicio) {
      els.dataInicio.removeAttribute("aria-invalid");
    }
    if (els.dataFim) {
      els.dataFim.removeAttribute("aria-invalid");
    }
    if (els.erroFiltros) {
      els.erroFiltros.textContent = "";
      els.erroFiltros.hidden = true;
    }
  }

  function exibirErroValidacao(mensagem) {
    const els = obterElementosFiltro();
    if (els.dataInicio) {
      els.dataInicio.setAttribute("aria-invalid", "true");
    }
    if (els.dataFim) {
      els.dataFim.setAttribute("aria-invalid", "true");
    }
    if (els.erroFiltros) {
      els.erroFiltros.textContent = mensagem;
      els.erroFiltros.hidden = false;
    }
  }

  function atualizarAvisosEscopo(filtros) {
    const periodoAtivo = Boolean(filtros.data_inicio || filtros.data_fim);
    const servicoAtivo = Boolean(filtros.servico_id);

    for (const id of ["nota-backlog-periodo", "nota-grafico-backlog-periodo"]) {
      const el = document.getElementById(id);
      if (el) {
        el.dataset.avisoAtivo = String(periodoAtivo);
        el.textContent = periodoAtivo
          ? "Período ativo não recorta o Backlog (posição fixa na Data de Referência)."
          : "Não recortado por Período (posição fixa na Data de Referência).";
      }
    }

    for (const id of ["nota-reclamacoes-servico", "nota-grafico-reclamacoes-servico"]) {
      const el = document.getElementById(id);
      if (el) {
        el.dataset.avisoAtivo = String(servicoAtivo);
        el.textContent = servicoAtivo
          ? "Serviço ativo não filtra Reclamações por mil imóveis."
          : "Não filtrado por Serviço (fato_chamado sem vínculo de Serviço).";
      }
    }
  }

  function atualizarMensagemErroApi(mensagem) {
    const el = document.getElementById("gerencial-erro-api");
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

  function destruirTodosGraficos() {
    for (const chave of Array.from(graficos.keys())) {
      destruirGrafico(graficos, chave);
    }
  }

  function renderizarKpis(kpis) {
    const setText = (id, texto) => {
      const el = document.getElementById(id);
      if (el) {
        el.textContent = texto;
      }
    };

    const prazo = kpis.os_no_prazo;
    setText("kpi-os-prazo-valor", formatarPercentual(prazo.pct_no_prazo));
    setText(
      "kpi-os-prazo-detalhe",
      `${formatarInteiro(prazo.os_no_prazo)} no prazo · ` +
        `${formatarInteiro(prazo.os_fora_prazo)} fora · ` +
        `${formatarInteiro(prazo.os_concluidas)} concluídas`,
    );

    const tma = kpis.tempo_medio_atendimento;
    setText("kpi-tma-valor", formatarHoras(tma.tempo_medio_horas));
    setText(
      "kpi-tma-detalhe",
      `${formatarInteiro(tma.os_concluidas)} OS concluídas consideradas`,
    );

    const backlog = kpis.backlog;
    setText("kpi-backlog-valor", formatarInteiro(backlog.total_backlog));
    setText(
      "kpi-backlog-ref",
      `Data de Referência: ${formatarDataBr(backlog.data_referencia)}`,
    );
    setText(
      "kpi-backlog-detalhe",
      `${formatarInteiro(backlog.abertas)} abertas · ` +
        `${formatarInteiro(backlog.em_andamento)} em andamento`,
    );

    const reinc = kpis.reincidencia;
    setText("kpi-reincidencia-valor", formatarPercentual(reinc.pct_reincidencia));
    setText(
      "kpi-reincidencia-detalhe",
      `${formatarInteiro(reinc.os_reincidentes)} reincidentes de ` +
        `${formatarInteiro(reinc.os_nao_canceladas)} OS não canceladas`,
    );

    const rec = kpis.reclamacoes_por_mil_imoveis;
    setText("kpi-reclamacoes-valor", formatarDecimal(rec.reclamacoes_por_mil_imoveis));
    setText(
      "kpi-reclamacoes-detalhe",
      rec.imoveis_ativos === 0
        ? `${formatarInteiro(rec.reclamacoes)} reclamações · 0 imóveis ativos`
        : `${formatarInteiro(rec.reclamacoes)} reclamações · ` +
          `${formatarInteiro(rec.imoveis_ativos)} ativos ` +
          `(${formatarInteiro(rec.imoveis_totais)} totais)`,
    );
  }

  function aplicarFiltroViaBarra(campo, valor) {
    const els = obterElementosFiltro();
    const mapa = {
      servico_id: els.servico,
      bairro: els.bairro,
    };
    const input = mapa[campo];
    if (!input) {
      return;
    }
    const proximo = estadoFiltros[campo] === valor ? "" : valor;
    input.value = proximo;
    estadoFiltros = lerFiltrosDoFormulario();
    limparErroValidacao();
    sincronizarFiltrosCompartilhadosUrl(estadoFiltros);
    atualizarAvisosEscopo(estadoFiltros);
    void carregar();
  }

  function renderizarGraficoOsPrazo(serie) {
    const ChartCtor = window.Chart;
    destruirGrafico(graficos, "os-prazo");
    if (!serie || serie.length === 0) {
      alternarEstadoVazio(
        "chart-gerencial-os-prazo",
        "vazio-gerencial-os-prazo",
        true,
        "Nenhuma Ordem de Serviço concluída para os filtros aplicados.",
      );
      return;
    }
    alternarEstadoVazio("chart-gerencial-os-prazo", "vazio-gerencial-os-prazo", false);
    const canvas = document.getElementById("chart-gerencial-os-prazo");
    if (!canvas || typeof ChartCtor !== "function") {
      return;
    }

    const chart = new ChartCtor(canvas, {
      data: {
        labels: serie.map((item) => formatarMesAno(item.ano_mes)),
        datasets: [
          {
            type: "bar",
            label: "OS concluídas",
            data: serie.map((item) => item.os_concluidas),
            backgroundColor: CORES.slateBar,
            borderColor: CORES.slateBorder,
            borderWidth: 1,
            yAxisID: "yQtd",
            order: 2,
          },
          {
            type: "line",
            label: "OS no prazo (%)",
            data: serie.map((item) => item.pct_no_prazo),
            borderColor: CORES.accent,
            backgroundColor: CORES.accentSoft,
            tension: 0.25,
            pointRadius: 3,
            pointHoverRadius: 5,
            yAxisID: "yPct",
            order: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { position: "bottom" },
          tooltip: {
            callbacks: {
              afterBody(items) {
                const idx = items[0]?.dataIndex;
                const item = idx === undefined ? null : serie[idx];
                if (!item) {
                  return [];
                }
                return [
                  `No prazo: ${formatarInteiro(item.os_no_prazo)}`,
                  `Fora do prazo: ${formatarInteiro(item.os_fora_prazo)}`,
                ];
              },
              label(ctx) {
                if (ctx.dataset.yAxisID === "yPct") {
                  return `${ctx.dataset.label}: ${formatarPercentual(ctx.parsed.y)}`;
                }
                return `${ctx.dataset.label}: ${formatarInteiro(ctx.parsed.y)}`;
              },
            },
          },
        },
        scales: {
          yQtd: {
            type: "linear",
            position: "left",
            beginAtZero: true,
            title: { display: true, text: "OS concluídas" },
            grid: { color: CORES.grid },
          },
          yPct: {
            type: "linear",
            position: "right",
            min: 0,
            max: 100,
            title: { display: true, text: "% no prazo" },
            grid: { drawOnChartArea: false },
            ticks: {
              callback: (v) => `${v}%`,
            },
          },
        },
      },
    });
    graficos.set("os-prazo", chart);
  }

  function renderizarGraficoTempoServico(serie) {
    const ChartCtor = window.Chart;
    destruirGrafico(graficos, "tempo-servico");
    if (!serie || serie.length === 0) {
      alternarEstadoVazio(
        "chart-gerencial-tempo-servico",
        "vazio-gerencial-tempo-servico",
        true,
        "Nenhum Serviço encontrado para os filtros aplicados.",
      );
      return;
    }
    alternarEstadoVazio(
      "chart-gerencial-tempo-servico",
      "vazio-gerencial-tempo-servico",
      false,
    );
    const canvas = document.getElementById("chart-gerencial-tempo-servico");
    if (!canvas || typeof ChartCtor !== "function") {
      return;
    }

    const chart = new ChartCtor(canvas, {
      type: "bar",
      data: {
        labels: serie.map((item) => item.servico_nome),
        datasets: [
          {
            label: "Tempo médio (h)",
            data: serie.map((item) => item.tempo_medio_horas),
            backgroundColor: CORES.accentBar,
            borderRadius: 4,
          },
          {
            label: "Prazo padrão (h)",
            data: serie.map((item) => item.prazo_horas),
            backgroundColor: CORES.prazoSoft,
            borderColor: CORES.prazoLine,
            borderWidth: 1.5,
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
          if (item) {
            aplicarFiltroViaBarra("servico_id", item.servico_id);
          }
        },
        plugins: {
          legend: { position: "bottom" },
          tooltip: {
            callbacks: {
              label(ctx) {
                return `${ctx.dataset.label}: ${formatarHoras(ctx.parsed.x)}`;
              },
              afterBody(items) {
                const idx = items[0]?.dataIndex;
                const item = idx === undefined ? null : serie[idx];
                if (!item) {
                  return [];
                }
                return [`OS concluídas: ${formatarInteiro(item.os_concluidas)}`];
              },
            },
          },
        },
        scales: {
          x: {
            beginAtZero: true,
            title: { display: true, text: "Horas corridas" },
            grid: { color: CORES.grid },
          },
        },
      },
    });
    graficos.set("tempo-servico", chart);
  }

  function renderizarGraficoReclamacoesBairro(serie) {
    const ChartCtor = window.Chart;
    destruirGrafico(graficos, "reclamacoes-bairro");
    if (!serie || serie.length === 0) {
      alternarEstadoVazio(
        "chart-gerencial-reclamacoes-bairro",
        "vazio-gerencial-reclamacoes-bairro",
        true,
        "Nenhum bairro encontrado para os filtros aplicados.",
      );
      return;
    }
    alternarEstadoVazio(
      "chart-gerencial-reclamacoes-bairro",
      "vazio-gerencial-reclamacoes-bairro",
      false,
    );
    const canvas = document.getElementById("chart-gerencial-reclamacoes-bairro");
    if (!canvas || typeof ChartCtor !== "function") {
      return;
    }

    const chart = new ChartCtor(canvas, {
      type: "bar",
      data: {
        labels: serie.map((item) => item.bairro),
        datasets: [
          {
            label: "Reclamações por mil imóveis ativos",
            data: serie.map((item) => item.reclamacoes_por_mil_imoveis),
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
          if (item) {
            aplicarFiltroViaBarra("bairro", item.bairro);
          }
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label(ctx) {
                const item = serie[ctx.dataIndex];
                if (!item || item.imoveis_ativos === 0) {
                  return "Taxa: — (sem imóveis ativos)";
                }
                return `Taxa: ${formatarDecimal(item.reclamacoes_por_mil_imoveis)} / mil ativos`;
              },
              afterBody(items) {
                const idx = items[0]?.dataIndex;
                const item = idx === undefined ? null : serie[idx];
                if (!item) {
                  return [];
                }
                return [
                  `Reclamações: ${formatarInteiro(item.reclamacoes)}`,
                  `Imóveis ativos: ${formatarInteiro(item.imoveis_ativos)}`,
                  `Imóveis totais: ${formatarInteiro(item.imoveis_totais)}`,
                ];
              },
            },
          },
        },
        scales: {
          x: {
            beginAtZero: true,
            title: { display: true, text: "Por mil imóveis ativos" },
            grid: { color: CORES.grid },
          },
        },
      },
    });
    graficos.set("reclamacoes-bairro", chart);
  }

  function renderizarGraficoBacklog(backlog) {
    const ChartCtor = window.Chart;
    destruirGrafico(graficos, "backlog");
    if (!backlog || backlog.total_backlog === 0) {
      alternarEstadoVazio(
        "chart-gerencial-backlog",
        "vazio-gerencial-backlog",
        true,
        "Backlog zerado para os filtros aplicados.",
      );
      return;
    }
    alternarEstadoVazio("chart-gerencial-backlog", "vazio-gerencial-backlog", false);
    const canvas = document.getElementById("chart-gerencial-backlog");
    if (!canvas || typeof ChartCtor !== "function") {
      return;
    }

    const total = backlog.total_backlog;
    const chart = new ChartCtor(canvas, {
      type: "doughnut",
      data: {
        labels: ["Abertas", "Em andamento"],
        datasets: [
          {
            data: [backlog.abertas, backlog.em_andamento],
            backgroundColor: [CORES.backlogAberta, CORES.backlogAndamento],
            borderWidth: 2,
            borderColor: "#ffffff",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "60%",
        plugins: {
          legend: { position: "bottom" },
          tooltip: {
            callbacks: {
              label(ctx) {
                const qtd = Number(ctx.parsed || 0);
                const pct = total > 0 ? (qtd * 100) / total : 0;
                return `${ctx.label}: ${formatarInteiro(qtd)} (${formatarPercentual(pct)})`;
              },
            },
          },
        },
      },
    });
    graficos.set("backlog", chart);
  }

  function vincularEventos() {
    const els = obterElementosFiltro();
    if (els.form) {
      els.form.addEventListener("submit", (event) => {
        event.preventDefault();
        const candidatos = lerFiltrosDoFormulario();
        if (
          candidatos.data_inicio &&
          candidatos.data_fim &&
          candidatos.data_inicio > candidatos.data_fim
        ) {
          exibirErroValidacao("A data inicial deve ser menor ou igual à data final.");
          return;
        }
        limparErroValidacao();
        estadoFiltros = candidatos;
        sincronizarFiltrosCompartilhadosUrl(estadoFiltros);
        atualizarAvisosEscopo(estadoFiltros);
        if (obterEstadoPronto()) {
          void carregar();
        }
      });
    }

    for (const input of [els.dataInicio, els.dataFim]) {
      if (input) {
        input.addEventListener("input", limparErroValidacao);
      }
    }

    if (els.btnLimpar) {
      els.btnLimpar.addEventListener("click", () => {
        estadoFiltros = {
          data_inicio: "",
          data_fim: "",
          bairro: "",
          categoria: "",
          servico_id: "",
        };
        sincronizarFormularioComEstado();
        limparErroValidacao();
        sincronizarFiltrosCompartilhadosUrl(estadoFiltros);
        atualizarAvisosEscopo(estadoFiltros);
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
    const els = obterElementosFiltro();
    const periodo = filtrosMeta.periodo || {};
    if (els.dataInicio) {
      if (periodo.data_min) {
        els.dataInicio.min = periodo.data_min;
      }
      if (periodo.data_max) {
        els.dataInicio.max = periodo.data_max;
      }
    }
    if (els.dataFim) {
      if (periodo.data_min) {
        els.dataFim.min = periodo.data_min;
      }
      if (periodo.data_max) {
        els.dataFim.max = periodo.data_max;
      }
    }

    definirOpcoesSelect(
      els.bairro,
      (filtrosMeta.bairros || []).map((b) => ({ value: b, label: b })),
      estadoFiltros.bairro,
      "Todos os bairros",
    );
    definirOpcoesSelect(
      els.categoria,
      (filtrosMeta.categorias || []).map((c) => ({
        value: c,
        label: formatarCategoria(c),
      })),
      estadoFiltros.categoria,
      "Todas as categorias",
    );
    definirOpcoesSelect(
      els.servico,
      (filtrosMeta.servicos || []).map((s) => ({
        value: s.servico_id,
        label: `${s.nome} (${formatarInteiro(s.prazo_horas)} h)`,
      })),
      estadoFiltros.servico_id,
      "Todos os serviços",
    );

    estadoFiltros = {
      ...estadoFiltros,
      bairro: els.bairro?.value ?? estadoFiltros.bairro,
      categoria: els.categoria?.value ?? estadoFiltros.categoria,
      servico_id: els.servico?.value ?? estadoFiltros.servico_id,
    };
    if (!filtrosAplicadosNaUi) {
      sincronizarFormularioComEstado();
      filtrosAplicadosNaUi = true;
    }
    atualizarAvisosEscopo(estadoFiltros);
  }

  function limparParaBaseIndisponivel() {
    sequenciaRequisicao += 1;
    destruirTodosGraficos();
    atualizarMensagemErroApi("");
    const conteudo = document.getElementById("gerencial-conteudo");
    if (conteudo) {
      conteudo.hidden = true;
    }
  }

  async function carregar() {
    if (!obterEstadoPronto()) {
      limparParaBaseIndisponivel();
      return false;
    }

    const reqId = ++sequenciaRequisicao;
    const conteudo = document.getElementById("gerencial-conteudo");
    const statusCarregamento = document.getElementById("gerencial-status-carregamento");
    if (statusCarregamento) {
      statusCarregamento.hidden = false;
      statusCarregamento.textContent = "Carregando indicadores gerenciais…";
    }
    atualizarMensagemErroApi("");

    const query = montarQueryGerencial(estadoFiltros).toString();
    const url = query ? `/api/gerencial?${query}` : "/api/gerencial";

    let dados;
    try {
      const resp = await fetch(url, { cache: "no-store" });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      dados = await resp.json();
    } catch (err) {
      if (reqId !== sequenciaRequisicao) {
        return false;
      }
      console.error("Falha ao carregar visão Gerencial:", err);
      atualizarMensagemErroApi(
        'Não foi possível carregar os indicadores gerenciais. Clique em "Atualizar dados".',
      );
      if (statusCarregamento) {
        statusCarregamento.hidden = true;
      }
      return false;
    }

    if (reqId !== sequenciaRequisicao) {
      return false;
    }

    if (statusCarregamento) {
      statusCarregamento.hidden = true;
    }

    if (!dados || !dados.pronto || !dados.kpis) {
      limparParaBaseIndisponivel();
      return false;
    }

    if (conteudo) {
      conteudo.hidden = false;
    }
    atualizarAvisosEscopo(estadoFiltros);
    renderizarKpis(dados.kpis);
    renderizarGraficoOsPrazo(dados.series?.os_no_prazo_mensal || []);
    renderizarGraficoTempoServico(dados.series?.tempo_medio_por_servico || []);
    renderizarGraficoReclamacoesBairro(dados.series?.reclamacoes_por_bairro || []);
    renderizarGraficoBacklog(dados.series?.backlog_composicao || null);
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
