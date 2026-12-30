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

export function formatarInteiro(valor) {
  if (valor === null || valor === undefined || Number.isNaN(Number(valor))) {
    return "—";
  }
  return formatadorInteiro.format(Number(valor));
}

export function formatarDecimal(valor) {
  if (valor === null || valor === undefined || Number.isNaN(Number(valor))) {
    return "—";
  }
  return formatadorDecimal.format(Number(valor));
}

export function formatarPercentual(valor) {
  if (valor === null || valor === undefined || Number.isNaN(Number(valor))) {
    return "—";
  }
  return `${formatadorDecimal.format(Number(valor))}%`;
}

export function formatarHoras(valor) {
  if (valor === null || valor === undefined || Number.isNaN(Number(valor))) {
    return "—";
  }
  return `${formatadorDecimal.format(Number(valor))} h`;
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
