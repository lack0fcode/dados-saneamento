const formatadorInteiro = new Intl.NumberFormat("pt-BR", {
  maximumFractionDigits: 0,
});

const formatadorDecimal = new Intl.NumberFormat("pt-BR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const NOMES_MESES_CURTOS = [
  "Jan",
  "Fev",
  "Mar",
  "Abr",
  "Mai",
  "Jun",
  "Jul",
  "Ago",
  "Set",
  "Out",
  "Nov",
  "Dez",
];

const ROTULOS_CATEGORIA = {
  residencial: "Residencial",
  comercial: "Comercial",
  industrial: "Industrial",
  publico: "Público",
};

const ROTULOS_STATUS_IMOVEL = {
  ativo: "Ativo",
  inativo: "Inativo",
};

const ROTULOS_TIPO_CHAMADO = {
  reclamação: "Reclamação",
  solicitação: "Solicitação",
  informação: "Informação",
  todos: "Todos os tipos",
};

const ROTULOS_FONTE = {
  imoveis: "Imóveis (ERP)",
  servicos: "Serviços (OS)",
  faturas: "Faturas (ERP)",
  chamados: "Chamados (CRM)",
  ordens_servico: "Ordens de Serviço",
  chuva: "Chuva (Open-Meteo)",
  consolidado: "Consolidado",
};

const ROTULOS_MOTIVO_REJEICAO = {
  campo_obrigatorio: "Campo obrigatório",
  chave_inexistente: "Chave inexistente",
  data_incoerente: "Data incoerente",
  duplicado: "Duplicado",
};

const ROTULOS_STATUS_CARGA = {
  sucesso: "Sucesso",
  falha: "Falha",
  em_andamento: "Em andamento",
};

const ROTULOS_STATUS_PAGAMENTO = {
  paga: "Paga",
  em_aberto: "Em aberto",
  vencida: "Vencida",
};

function ehNumeroValido(valor) {
  return valor !== null && valor !== undefined && !Number.isNaN(Number(valor));
}

export function formatarInteiro(valor) {
  return ehNumeroValido(valor) ? formatadorInteiro.format(Number(valor)) : "—";
}

export function formatarDecimal(valor) {
  return ehNumeroValido(valor) ? formatadorDecimal.format(Number(valor)) : "—";
}

export function formatarPercentual(valor) {
  return ehNumeroValido(valor) ? `${formatadorDecimal.format(Number(valor))}%` : "—";
}

export function formatarHoras(valor) {
  return ehNumeroValido(valor) ? `${formatadorDecimal.format(Number(valor))} h` : "—";
}

export function formatarDataBr(isoDate) {
  if (!isoDate || typeof isoDate !== "string") {
    return "—";
  }
  const partes = isoDate.slice(0, 10).split("-");
  if (partes.length !== 3) {
    return isoDate;
  }
  return `${partes[2]}/${partes[1]}/${partes[0]}`;
}

export function formatarMesAno(anoMes) {
  if (!anoMes || typeof anoMes !== "string") {
    return "—";
  }
  const partes = anoMes.trim().split("-");
  if (partes.length !== 2) {
    return anoMes;
  }
  const indice = Number(partes[1]) - 1;
  const mes = NOMES_MESES_CURTOS[indice];
  return mes ? `${mes}/${partes[0]}` : anoMes;
}

export function formatarCategoria(categoria) {
  if (!categoria || typeof categoria !== "string") {
    return "—";
  }
  return ROTULOS_CATEGORIA[categoria] || categoria;
}

export function formatarMilimetros(valor) {
  return ehNumeroValido(valor) ? `${formatadorDecimal.format(Number(valor))} mm` : "—";
}

export function formatarDuracaoSegundos(valor) {
  return ehNumeroValido(valor) ? `${formatadorDecimal.format(Number(valor))} s` : "—";
}

export function formatarDataHoraBr(isoTimestamp) {
  if (!isoTimestamp || typeof isoTimestamp !== "string") {
    return "—";
  }
  const dataBr = formatarDataBr(isoTimestamp);
  const posT = isoTimestamp.indexOf("T");
  const posEspaco = isoTimestamp.indexOf(" ");
  const sep = posT >= 0 ? posT : posEspaco;
  if (sep < 0 || isoTimestamp.length < sep + 6) {
    return dataBr;
  }
  const hora = isoTimestamp.slice(sep + 1, sep + 9);
  return `${dataBr} ${hora}`;
}

export function formatarStatusImovel(status) {
  return ROTULOS_STATUS_IMOVEL[status] || status || "—";
}

export function formatarTipoChamado(tipo) {
  return ROTULOS_TIPO_CHAMADO[tipo] || tipo || "—";
}

export function formatarFonte(fonte) {
  return ROTULOS_FONTE[fonte] || fonte || "—";
}

export function formatarMotivoRejeicao(motivo) {
  return ROTULOS_MOTIVO_REJEICAO[motivo] || motivo || "—";
}

export function formatarStatusCarga(status) {
  return ROTULOS_STATUS_CARGA[status] || status || "—";
}

export function formatarStatusPagamento(status) {
  return ROTULOS_STATUS_PAGAMENTO[status] || status || "—";
}
