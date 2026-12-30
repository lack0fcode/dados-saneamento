import {
  formatarCategoria,
  formatarDataBr,
  formatarInteiro,
  formatarMilimetros,
  formatarStatusImovel,
  formatarTipoChamado,
} from "../formatters.js";
import {
  assinaturaFiltrosCompartilhados,
  lerFiltrosCompartilhadosUrl,
  montarQueryOperacional,
  sincronizarFiltrosCompartilhadosUrl,
} from "../state.js";
import {
  CORES,
  atualizarMensagemErro,
  atualizarTexto,
  criarCelula,
  definirOpcoesSelect,
  destruirGrafico,
  prepararCanvasGrafico,
  renderizarPaginacao,
  validarPeriodo,
} from "../ui.js";

const TAMANHO_PAGINA_PADRAO = 20;
const OPCOES_TIPO_CHAMADO = [
  { value: "reclamação", label: "Reclamação (padrão)" },
  { value: "solicitação", label: "Solicitação" },
  { value: "informação", label: "Informação" },
  { value: "todos", label: "Todos os tipos" },
];

export function criarControladorOperacional({
  obterEstadoPronto,
  aoCarregarComSucesso,
  aoAlterarFiltrosCompartilhados,
}) {
  const graficos = new Map();
  const compartilhadosIniciais = lerFiltrosCompartilhadosUrl();
  let estadoFiltros = {
    data_inicio: compartilhadosIniciais.data_inicio,
    data_fim: compartilhadosIniciais.data_fim,
    bairro: compartilhadosIniciais.bairro,
    servico_id: compartilhadosIniciais.servico_id,
    tipo_chamado: "reclamação",
    busca: "",
    pagina: 1,
    tamanho_pagina: TAMANHO_PAGINA_PADRAO,
  };
  let ultimaAssinaturaCompartilhada = assinaturaFiltrosCompartilhados(estadoFiltros);
  let ultimasPaginas = 0;
  let sequenciaRequisicao = 0;

  function obterElementos() {
    return {
      form: document.getElementById("form-filtros-operacional"),
      dataInicio: document.getElementById("filtro-op-inicio"),
      dataFim: document.getElementById("filtro-op-fim"),
      bairro: document.getElementById("filtro-op-bairro"),
      servico: document.getElementById("filtro-op-servico"),
      tipoChamado: document.getElementById("filtro-op-tipo-chamado"),
      btnLimpar: document.getElementById("btn-limpar-filtros-operacional"),
      erroFiltros: document.getElementById("operacional-erro-filtros"),
      formBusca: document.getElementById("form-busca-op-reincidencia"),
      busca: document.getElementById("filtro-op-busca"),
      btnLimparBusca: document.getElementById("btn-limpar-op-busca"),
      btnPrev: document.getElementById("btn-op-pag-anterior"),
      btnNext: document.getElementById("btn-op-pag-proxima"),
    };
  }

  function sincronizarFormulario() {
    const els = obterElementos();
    if (els.dataInicio) els.dataInicio.value = estadoFiltros.data_inicio;
    if (els.dataFim) els.dataFim.value = estadoFiltros.data_fim;
    if (els.bairro) els.bairro.value = estadoFiltros.bairro;
    if (els.servico) els.servico.value = estadoFiltros.servico_id;
    if (els.tipoChamado) els.tipoChamado.value = estadoFiltros.tipo_chamado;
    if (els.busca) els.busca.value = estadoFiltros.busca;
  }

  function limparErroValidacao() {
    const els = obterElementos();
    if (els.dataInicio) els.dataInicio.removeAttribute("aria-invalid");
    if (els.dataFim) els.dataFim.removeAttribute("aria-invalid");
    atualizarMensagemErro("operacional-erro-filtros", "");
  }

  function exibirErroValidacao(mensagem) {
    const els = obterElementos();
    if (els.dataInicio) els.dataInicio.setAttribute("aria-invalid", "true");
    if (els.dataFim) els.dataFim.setAttribute("aria-invalid", "true");
    atualizarMensagemErro("operacional-erro-filtros", mensagem);
  }

  function atualizarAvisosEscopo(filtros) {
    const servicoAtivo = Boolean(filtros.servico_id);
    const bairroAtivo = Boolean(filtros.bairro);

    const notaVaz = document.getElementById("nota-op-vazamentos-servico");
    if (notaVaz) {
      notaVaz.dataset.avisoAtivo = String(servicoAtivo);
      notaVaz.textContent = servicoAtivo
        ? "Serviço ativo não altera Vazamentos e Entupimentos (fixo nesses dois Serviços)."
        : "Fixo nos Serviços Vazamento e Entupimento (ignora filtro de Serviço).";
    }

    const notaPrecipBairro = document.getElementById("nota-op-precipitacao-bairro");
    if (notaPrecipBairro) {
      notaPrecipBairro.dataset.avisoAtivo = String(bairroAtivo);
      notaPrecipBairro.textContent = bairroAtivo
        ? `Bairro "${filtros.bairro}" não recorta Precipitação (mm) — total permanece da cidade.`
        : "Medição única da cidade (não recortada por Bairro).";
    }

    const notaChuvaBairro = document.getElementById("nota-op-chuva-bairro");
    if (notaChuvaBairro) {
      notaChuvaBairro.dataset.avisoAtivo = String(bairroAtivo);
      notaChuvaBairro.textContent = bairroAtivo
        ? `Bairro "${filtros.bairro}" recorta apenas Chamados; Precipitação (mm) permanece da cidade.`
        : "Filtrar Bairro recorta apenas Chamados; Precipitação (mm) representa a cidade.";
    }

    const notaChuvaServico = document.getElementById("nota-op-chuva-servico");
    if (notaChuvaServico) {
      notaChuvaServico.dataset.avisoAtivo = String(servicoAtivo);
      notaChuvaServico.textContent = servicoAtivo
        ? "Serviço ativo não altera Chamados vs. Chuva (fato_chamado sem vínculo de Serviço)."
        : "Não filtrado por Serviço (fato_chamado sem vínculo de Serviço).";
    }
  }

  function aplicarFiltros(candidatos) {
    const erro = validarPeriodo(candidatos);
    if (erro) {
      exibirErroValidacao(erro);
      return false;
    }
    limparErroValidacao();
    const novaAssinatura = assinaturaFiltrosCompartilhados(candidatos);
    const mudouCompartilhado = novaAssinatura !== ultimaAssinaturaCompartilhada;
    estadoFiltros = candidatos;
    ultimaAssinaturaCompartilhada = novaAssinatura;
    sincronizarFormulario();
    sincronizarFiltrosCompartilhadosUrl(estadoFiltros);
    atualizarAvisosEscopo(estadoFiltros);
    if (mudouCompartilhado) {
      aoAlterarFiltrosCompartilhados?.();
    }
    if (obterEstadoPronto()) {
      void carregar();
    }
    return true;
  }

  function renderizarKpis(kpis) {
    const ve = kpis.vazamentos_entupimentos;
    atualizarTexto("kpi-op-vazamentos-valor", formatarInteiro(ve.total_ocorrencias));
    atualizarTexto(
      "kpi-op-vazamentos-detalhe",
      `${formatarInteiro(ve.vazamentos)} vazamentos · ${formatarInteiro(ve.entupimentos)} entupimentos`,
    );

    const reinc = kpis.os_reincidentes;
    atualizarTexto("kpi-op-reincidentes-valor", formatarInteiro(reinc.total_reincidencias));
    atualizarTexto(
      "kpi-op-reincidentes-detalhe",
      `${formatarInteiro(reinc.imoveis_afetados)} imóveis com Reincidência`,
    );

    const cham = kpis.chamados;
    atualizarTexto("kpi-op-chamados-valor", formatarInteiro(cham.total_chamados));
    atualizarTexto(
      "kpi-op-chamados-detalhe",
      `Tipo: ${formatarTipoChamado(cham.tipo_filtro)} · ` +
        `${formatarInteiro(cham.dias_com_chamados)} dias com registros`,
    );

    const prec = kpis.precipitacao;
    atualizarTexto("kpi-op-precipitacao-valor", formatarMilimetros(prec.precipitacao_total_mm));
    atualizarTexto(
      "kpi-op-precipitacao-detalhe",
      `${formatarInteiro(prec.dias_com_chuva)} dias com chuva de ` +
        `${formatarInteiro(prec.dias_medidos)} medidos`,
    );
  }

  function renderizarGraficoVazamentos(serie) {
    const ctx = prepararCanvasGrafico(
      graficos,
      "op-vazamentos",
      "chart-operacional-vazamentos",
      "vazio-operacional-vazamentos",
      !serie || serie.length === 0,
      "Nenhum bairro encontrado para os filtros aplicados.",
    );
    if (!ctx) {
      return;
    }
    const { ChartCtor, canvas } = ctx;
    const chart = new ChartCtor(canvas, {
      type: "bar",
      data: {
        labels: serie.map((item) => item.bairro),
        datasets: [
          {
            label: "Vazamentos",
            data: serie.map((item) => item.vazamentos),
            backgroundColor: CORES.vazamentoBar,
            borderRadius: 3,
          },
          {
            label: "Entupimentos",
            data: serie.map((item) => item.entupimentos),
            backgroundColor: CORES.entupimentoBar,
            borderRadius: 3,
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
            const proximoBairro = estadoFiltros.bairro === item.bairro ? "" : item.bairro;
            aplicarFiltros({ ...estadoFiltros, bairro: proximoBairro, pagina: 1 });
          }
        },
        plugins: {
          legend: { position: "bottom" },
          tooltip: {
            callbacks: {
              label(tCtx) {
                return `${tCtx.dataset.label}: ${formatarInteiro(tCtx.parsed.x)}`;
              },
              afterBody(items) {
                const idx = items[0]?.dataIndex;
                const item = idx === undefined ? null : serie[idx];
                if (!item) return [];
                return [`Total: ${formatarInteiro(item.total_ocorrencias)}`];
              },
            },
          },
        },
        scales: {
          x: {
            stacked: true,
            beginAtZero: true,
            title: { display: true, text: "Ordens de Serviço (não canceladas)" },
            grid: { color: CORES.grid },
          },
          y: { stacked: true },
        },
      },
    });
    graficos.set("op-vazamentos", chart);
  }

  function renderizarGraficoChuva(serie) {
    const ctx = prepararCanvasGrafico(
      graficos,
      "op-chuva",
      "chart-operacional-chuva",
      "vazio-operacional-chuva",
      !serie || serie.length === 0,
      "Nenhuma medição diária encontrada para os filtros aplicados.",
    );
    if (!ctx) {
      return;
    }
    const { ChartCtor, canvas } = ctx;
    const chart = new ChartCtor(canvas, {
      data: {
        labels: serie.map((item) => formatarDataBr(item.data)),
        datasets: [
          {
            type: "bar",
            label: "Precipitação (mm)",
            data: serie.map((item) => item.precipitacao_mm),
            backgroundColor: CORES.chuvaBar,
            borderColor: CORES.chuvaBorder,
            borderWidth: 1,
            yAxisID: "yMm",
            order: 2,
          },
          {
            type: "line",
            label: "Chamados",
            data: serie.map((item) => item.qtd_chamados),
            borderColor: CORES.accent,
            backgroundColor: CORES.accentSoft,
            tension: 0.2,
            pointRadius: 2,
            pointHoverRadius: 4,
            yAxisID: "yQtd",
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
              label(tCtx) {
                if (tCtx.dataset.yAxisID === "yMm") {
                  return `${tCtx.dataset.label}: ${formatarMilimetros(tCtx.parsed.y)}`;
                }
                return `${tCtx.dataset.label}: ${formatarInteiro(tCtx.parsed.y)}`;
              },
            },
          },
        },
        scales: {
          yMm: {
            type: "linear",
            position: "left",
            beginAtZero: true,
            title: { display: true, text: "Precipitação (mm)" },
            grid: { color: CORES.grid },
          },
          yQtd: {
            type: "linear",
            position: "right",
            beginAtZero: true,
            title: { display: true, text: "Chamados" },
            grid: { drawOnChartArea: false },
          },
        },
      },
    });
    graficos.set("op-chuva", chart);
  }

  function renderizarTabelaReincidencia(paginado) {
    const tbody = document.getElementById("tbody-op-reincidencia");
    const vazio = document.getElementById("vazio-op-reincidencia");
    const itens = paginado?.itens || [];
    ultimasPaginas = Number(paginado?.total_paginas || 0);

    if (tbody) {
      const linhas = itens.map((item) => {
        const tr = document.createElement("tr");
        tr.appendChild(criarCelula("th", item.imovel_id, { scope: "row" }));
        tr.appendChild(criarCelula("td", item.bairro));
        tr.appendChild(criarCelula("td", formatarCategoria(item.categoria)));
        tr.appendChild(criarCelula("td", formatarStatusImovel(item.status_imovel)));
        tr.appendChild(criarCelula("td", item.servico_nome));
        tr.appendChild(
          criarCelula("td", formatarInteiro(item.qtd_reincidencias), { className: "num-cell" }),
        );
        tr.appendChild(criarCelula("td", formatarDataBr(item.primeira_reincidencia)));
        tr.appendChild(criarCelula("td", formatarDataBr(item.ultima_reincidencia)));
        return tr;
      });
      tbody.replaceChildren(...linhas);
    }

    if (vazio) {
      vazio.hidden = itens.length > 0;
    }

    renderizarPaginacao({
      infoId: "info-op-paginacao",
      prevId: "btn-op-pag-anterior",
      nextId: "btn-op-pag-proxima",
      paginacao: paginado,
      rotuloItem: "pares Imóvel/Serviço",
      rotuloTotalSemBusca: "no recorte atual",
    });
  }

  function vincularEventos() {
    const els = obterElementos();
    if (els.form) {
      els.form.addEventListener("submit", (event) => {
        event.preventDefault();
        aplicarFiltros({
          ...estadoFiltros,
          data_inicio: (els.dataInicio?.value || "").trim(),
          data_fim: (els.dataFim?.value || "").trim(),
          bairro: (els.bairro?.value || "").trim(),
          servico_id: (els.servico?.value || "").trim(),
          tipo_chamado: (els.tipoChamado?.value || "reclamação").trim() || "reclamação",
          pagina: 1,
        });
      });
    }

    for (const input of [els.dataInicio, els.dataFim]) {
      if (input) {
        input.addEventListener("input", limparErroValidacao);
      }
    }

    if (els.btnLimpar) {
      els.btnLimpar.addEventListener("click", () => {
        aplicarFiltros({
          data_inicio: "",
          data_fim: "",
          bairro: "",
          servico_id: "",
          tipo_chamado: "reclamação",
          busca: "",
          pagina: 1,
          tamanho_pagina: TAMANHO_PAGINA_PADRAO,
        });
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
    const periodo = filtrosMeta.periodo || {};
    for (const input of [els.dataInicio, els.dataFim]) {
      if (!input) continue;
      if (periodo.data_min) input.min = periodo.data_min;
      if (periodo.data_max) input.max = periodo.data_max;
    }

    definirOpcoesSelect(
      els.bairro,
      (filtrosMeta.bairros || []).map((b) => ({ value: b, label: b })),
      estadoFiltros.bairro,
      "Todos os bairros",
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
    definirOpcoesSelect(
      els.tipoChamado,
      OPCOES_TIPO_CHAMADO,
      estadoFiltros.tipo_chamado,
      null,
    );

    estadoFiltros = {
      ...estadoFiltros,
      bairro: els.bairro?.value ?? estadoFiltros.bairro,
      servico_id: els.servico?.value ?? estadoFiltros.servico_id,
    };
    ultimaAssinaturaCompartilhada = assinaturaFiltrosCompartilhados(estadoFiltros);
    sincronizarFormulario();
    atualizarAvisosEscopo(estadoFiltros);
  }

  function sincronizarComUrl() {
    const compartilhados = lerFiltrosCompartilhadosUrl();
    estadoFiltros = {
      ...estadoFiltros,
      data_inicio: compartilhados.data_inicio,
      data_fim: compartilhados.data_fim,
      bairro: compartilhados.bairro,
      servico_id: compartilhados.servico_id,
      pagina: 1,
    };
    ultimaAssinaturaCompartilhada = assinaturaFiltrosCompartilhados(estadoFiltros);
    sincronizarFormulario();
    atualizarAvisosEscopo(estadoFiltros);
  }

  function limparParaBaseIndisponivel() {
    sequenciaRequisicao += 1;
    for (const chave of Array.from(graficos.keys())) {
      destruirGrafico(graficos, chave);
    }
    atualizarMensagemErro("operacional-erro-api", "");
    const conteudo = document.getElementById("operacional-conteudo");
    if (conteudo) conteudo.hidden = true;
  }

  async function carregar() {
    if (!obterEstadoPronto()) {
      limparParaBaseIndisponivel();
      return false;
    }
    const erro = validarPeriodo(estadoFiltros);
    if (erro) {
      exibirErroValidacao(erro);
      return false;
    }

    const reqId = ++sequenciaRequisicao;
    const statusEl = document.getElementById("operacional-status-carregamento");
    if (statusEl) {
      statusEl.hidden = false;
      statusEl.textContent = "Carregando visão Operacional…";
    }
    atualizarMensagemErro("operacional-erro-api", "");

    const query = montarQueryOperacional(estadoFiltros).toString();
    const url = query ? `/api/operacional?${query}` : "/api/operacional";

    let dados;
    try {
      const resp = await fetch(url, { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      dados = await resp.json();
    } catch (err) {
      if (reqId !== sequenciaRequisicao) return false;
      console.error("Falha ao carregar visão Operacional:", err);
      atualizarMensagemErro(
        "operacional-erro-api",
        'Não foi possível carregar os dados operacionais. Clique em "Atualizar dados".',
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

    const conteudo = document.getElementById("operacional-conteudo");
    if (conteudo) conteudo.hidden = false;
    atualizarAvisosEscopo(estadoFiltros);
    renderizarKpis(dados.kpis);
    renderizarGraficoVazamentos(dados.series?.vazamentos_entupimentos_bairro || []);
    renderizarGraficoChuva(dados.series?.chamados_vs_chuva || []);
    renderizarTabelaReincidencia(dados.series?.imoveis_reincidencia || null);
    aoCarregarComSucesso?.();
    return true;
  }

  vincularEventos();
  atualizarAvisosEscopo(estadoFiltros);

  return {
    atualizarMetadadosFiltros,
    carregar,
    limparParaBaseIndisponivel,
    sincronizarComUrl,
  };
}
