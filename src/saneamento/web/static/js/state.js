export const CHAVES_URL_COMPARTILHADAS = [
  "data_inicio",
  "data_fim",
  "bairro",
  "servico_id",
];

const PADRAO_DATA_ISO = /^\d{4}-\d{2}-\d{2}$/;

function limparValor(valor) {
  if (typeof valor !== "string") {
    return "";
  }
  return valor.trim();
}

function sanitizarDataIso(valor) {
  const limpo = limparValor(valor);
  return PADRAO_DATA_ISO.test(limpo) ? limpo : "";
}

export function lerFiltrosCompartilhadosUrl(search = window.location.search) {
  const params = new URLSearchParams(search || "");
  return {
    data_inicio: sanitizarDataIso(params.get("data_inicio")),
    data_fim: sanitizarDataIso(params.get("data_fim")),
    bairro: limparValor(params.get("bairro")),
    servico_id: limparValor(params.get("servico_id")),
  };
}

export function sincronizarFiltrosCompartilhadosUrl(filtros) {
  const params = new URLSearchParams(window.location.search || "");
  for (const chave of CHAVES_URL_COMPARTILHADAS) {
    const bruto = limparValor(filtros?.[chave]);
    const valor = chave.startsWith("data_") ? sanitizarDataIso(bruto) : bruto;
    if (valor) {
      params.set(chave, valor);
    } else {
      params.delete(chave);
    }
  }
  // Categoria é exclusiva da visão Gerencial e não é compartilhada na URL.
  params.delete("categoria");

  const query = params.toString();
  const caminho = window.location.pathname || "/";
  const hash = window.location.hash || "";
  const destino = query ? `${caminho}?${query}${hash}` : `${caminho}${hash}`;
  window.history.replaceState(null, "", destino);
}

export function montarQueryGerencial(filtros) {
  const params = new URLSearchParams();
  const campos = ["data_inicio", "data_fim", "bairro", "categoria", "servico_id"];
  for (const campo of campos) {
    const valor = limparValor(filtros?.[campo]);
    if (valor) {
      params.set(campo, valor);
    }
  }
  return params;
}

export function montarQueryOperacional(filtros) {
  const params = new URLSearchParams();
  const campos = ["data_inicio", "data_fim", "bairro", "servico_id", "tipo_chamado", "busca"];
  for (const campo of campos) {
    const valor = limparValor(filtros?.[campo]);
    if (valor) {
      params.set(campo, valor);
    }
  }
  if (filtros?.pagina) {
    params.set("pagina", String(filtros.pagina));
  }
  if (filtros?.tamanho_pagina) {
    params.set("tamanho_pagina", String(filtros.tamanho_pagina));
  }
  return params;
}

export function montarQueryQualidade(filtros) {
  const params = new URLSearchParams();
  const campos = ["fonte", "motivo", "busca"];
  for (const campo of campos) {
    const valor = limparValor(filtros?.[campo]);
    if (valor) {
      params.set(campo, valor);
    }
  }
  if (filtros?.pagina) {
    params.set("pagina", String(filtros.pagina));
  }
  if (filtros?.tamanho_pagina) {
    params.set("tamanho_pagina", String(filtros.tamanho_pagina));
  }
  return params;
}

export function assinaturaFiltrosCompartilhados(filtros) {
  return CHAVES_URL_COMPARTILHADAS.map((chave) => `${chave}=${limparValor(filtros?.[chave])}`).join(
    "&",
  );
}
