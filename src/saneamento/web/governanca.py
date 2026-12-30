from datetime import date

import psycopg
from psycopg import sql

from saneamento.config import WebSettings
from saneamento.web.db import (
    COMANDO_CARGA,
    MENSAGEM_SEM_CARGA,
    as_int,
    as_optional_float,
    buscar_ultima_carga_sucesso,
    classificar_erro_banco,
    open_reader_connection,
)
from saneamento.web.kpi_runner import (
    carregar_sql_kpi,
    configurar_parametros_kpi,
    executar_sql_kpi,
    listar_arquivos_sql_kpi,
)
from saneamento.web.schemas import (
    AuditoriaLgpdBloco,
    CheckAuditoriaLgpd,
    ConsultaSqlKpiItem,
    ContagemTabelaItem,
    DistribuicaoStatusImovel,
    EstadoBanco,
    EvidenciaFaturasBloco,
    FaturaPorStatusItem,
    GovernancaResponse,
    IntervaloDimData,
    InvarianteFonteItem,
    SaudeDwBloco,
    ServicoFiltro,
)

COLUNAS_PROIBIDAS_PII: tuple[str, ...] = (
    "nome_titular",
    "nome_solicitante",
    "cpf",
    "cpf_titular",
    "cpf_solicitante",
    "cpf_hmac",
    "endereco",
    "endereco_completo",
)

TABELAS_AUDITADAS: tuple[tuple[str, str], ...] = (
    ("dw", "dim_data"),
    ("dw", "dim_imovel"),
    ("dw", "dim_servico"),
    ("dw", "fato_fatura"),
    ("dw", "fato_chamado"),
    ("dw", "fato_chuva"),
    ("dw", "fato_ordem_servico"),
    ("quality", "log_cargas"),
    ("quality", "log_cargas_fontes"),
    ("quality", "rejeitados"),
)

AVISO_EVIDENCIA_FATURAS = (
    "Evidência técnica de integração do ERP (dw.fato_fatura). "
    "Conforme o PRD, Faturas não compõem KPI gerencial no dashboard."
)


def _governanca_indisponivel(estado: EstadoBanco, mensagem: str) -> GovernancaResponse:
    return GovernancaResponse(
        pronto=False,
        estado=estado,
        data_referencia_padrao=None,
        mensagem=mensagem,
        comando_sugerido=COMANDO_CARGA,
        auditoria_lgpd=None,
        saude_dw=None,
        evidencia_faturas=None,
        consultas_sql=[],
    )


def _extrair_titulo_sql(arquivo: str, conteudo: str) -> str:
    for linha in conteudo.splitlines():
        limpa = linha.strip()
        if limpa.startswith("--"):
            titulo = limpa.lstrip("-").strip()
            if titulo:
                return titulo
        elif limpa:
            break
    return arquivo


def _executar_auditoria_lgpd(
    conn: psycopg.Connection[tuple[object, ...]],
) -> AuditoriaLgpdBloco:
    role_row = conn.execute(
        """
        SELECT
            current_user,
            r.rolsuper,
            r.rolcreatedb,
            r.rolcreaterole,
            r.rolreplication,
            pg_has_role(current_user, 'pg_read_server_files', 'MEMBER')
        FROM pg_roles AS r
        WHERE r.rolname = current_user
        """
    ).fetchone()
    assert role_row is not None
    usuario = str(role_row[0])
    rolsuper = bool(role_row[1])
    rolcreatedb = bool(role_row[2])
    rolcreaterole = bool(role_row[3])
    rolreplication = bool(role_row[4])
    read_server_files = bool(role_row[5])
    sem_admin = not any((rolsuper, rolcreatedb, rolcreaterole, rolreplication, read_server_files))

    check_role = CheckAuditoriaLgpd(
        codigo="role_sem_privilegios_admin",
        titulo="Role sem privilégios administrativos ou leitura de arquivos do servidor",
        aprovado=sem_admin,
        detalhe=(
            f"current_user={usuario}, super={rolsuper}, createdb={rolcreatedb}, "
            f"createrole={rolcreaterole}, replication={rolreplication}, "
            f"pg_read_server_files={read_server_files}"
        ),
    )

    schema_priv_row = conn.execute(
        """
        SELECT
            has_schema_privilege(current_user, 'staging', 'USAGE'),
            has_schema_privilege(current_user, 'staging', 'CREATE'),
            has_schema_privilege(current_user, 'public', 'USAGE'),
            has_schema_privilege(current_user, 'public', 'CREATE'),
            has_schema_privilege(current_user, 'dw', 'USAGE'),
            has_schema_privilege(current_user, 'dw', 'CREATE'),
            has_schema_privilege(current_user, 'quality', 'USAGE'),
            has_schema_privilege(current_user, 'quality', 'CREATE')
        """
    ).fetchone()
    assert schema_priv_row is not None
    stg_usage, stg_create, pub_usage, pub_create, dw_usage, dw_create, q_usage, q_create = (
        bool(item) for item in schema_priv_row
    )

    check_staging = CheckAuditoriaLgpd(
        codigo="bloqueio_staging",
        titulo="Acesso bloqueado ao schema staging",
        aprovado=not stg_usage and not stg_create,
        detalhe=f"staging: USAGE={stg_usage}, CREATE={stg_create}",
    )

    public_tabelas: list[tuple[object, ...]] = []
    if pub_usage:
        public_tabelas = conn.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND (
                  has_table_privilege(current_user, format('public.%I', table_name), 'SELECT')
                  OR has_table_privilege(current_user, format('public.%I', table_name), 'INSERT')
                  OR has_table_privilege(current_user, format('public.%I', table_name), 'UPDATE')
                  OR has_table_privilege(current_user, format('public.%I', table_name), 'DELETE')
              )
            ORDER BY table_name
            """
        ).fetchall()
    check_public = CheckAuditoriaLgpd(
        codigo="bloqueio_public",
        titulo="Acesso bloqueado ao schema public",
        aprovado=not pub_usage and not pub_create and len(public_tabelas) == 0,
        detalhe=(
            f"public: USAGE={pub_usage}, CREATE={pub_create}, "
            f"tabelas_acessiveis={len(public_tabelas)}"
        ),
    )

    table_priv_rows = conn.execute(
        """
        SELECT
            table_schema,
            table_name,
            has_table_privilege(current_user, format('%I.%I', table_schema, table_name), 'SELECT'),
            has_table_privilege(current_user, format('%I.%I', table_schema, table_name), 'INSERT'),
            has_table_privilege(current_user, format('%I.%I', table_schema, table_name), 'UPDATE'),
            has_table_privilege(current_user, format('%I.%I', table_schema, table_name), 'DELETE'),
            has_table_privilege(current_user, format('%I.%I', table_schema, table_name), 'TRUNCATE')
        FROM information_schema.tables
        WHERE table_schema IN ('dw', 'quality')
        ORDER BY table_schema, table_name
        """
    ).fetchall()
    tabelas_com_escrita = [
        f"{row[0]}.{row[1]}"
        for row in table_priv_rows
        if any(bool(flag) for flag in row[3:7])
    ]
    tabelas_sem_leitura = [f"{row[0]}.{row[1]}" for row in table_priv_rows if not bool(row[2])]
    somente_leitura_ok = (
        dw_usage
        and q_usage
        and not dw_create
        and not q_create
        and len(table_priv_rows) > 0
        and len(tabelas_com_escrita) == 0
        and len(tabelas_sem_leitura) == 0
    )
    check_ro = CheckAuditoriaLgpd(
        codigo="somente_leitura_dw_quality",
        titulo="Somente leitura (SELECT) nos schemas dw e quality",
        aprovado=somente_leitura_ok,
        detalhe=(
            f"{len(table_priv_rows)} tabelas/views auditadas em dw e quality; "
            f"dw(USAGE={dw_usage}, CREATE={dw_create}), "
            f"quality(USAGE={q_usage}, CREATE={q_create}), "
            f"com_escrita={len(tabelas_com_escrita)}"
        ),
    )

    pii_rows = conn.execute(
        """
        SELECT table_schema, table_name, column_name
        FROM information_schema.columns
        WHERE table_schema IN ('dw', 'quality')
          AND lower(column_name) = ANY(%s)
        ORDER BY table_schema, table_name, column_name
        """,
        (list(COLUNAS_PROIBIDAS_PII),),
    ).fetchall()
    colunas_encontradas = [f"{r[0]}.{r[1]}.{r[2]}" for r in pii_rows]
    check_pii = CheckAuditoriaLgpd(
        codigo="ausencia_colunas_pii",
        titulo="Ausência de colunas pessoais proibidas (CPF, nome, endereço) em dw e quality",
        aprovado=len(colunas_encontradas) == 0,
        detalhe=(
            "Nenhuma coluna sensível encontrada em dw ou quality."
            if not colunas_encontradas
            else f"Colunas proibidas encontradas: {', '.join(colunas_encontradas)}"
        ),
    )

    checks = [check_role, check_staging, check_public, check_ro, check_pii]
    return AuditoriaLgpdBloco(
        usuario_conectado=usuario,
        todas_aprovadas=all(check.aprovado for check in checks),
        checks=checks,
    )


def _coletar_saude_dw(conn: psycopg.Connection[tuple[object, ...]]) -> SaudeDwBloco:
    contagens: list[ContagemTabelaItem] = []
    for schema_nome, tabela in TABELAS_AUDITADAS:
        row = conn.execute(
            sql.SQL("SELECT COUNT(*)::integer FROM {}.{}").format(
                sql.Identifier(schema_nome),
                sql.Identifier(tabela),
            )
        ).fetchone()
        contagens.append(
            ContagemTabelaItem(
                schema_nome=schema_nome,
                tabela=tabela,
                registros=0 if row is None else as_int(row[0]),
            )
        )

    dim_data_row = conn.execute(
        """
        SELECT
            MIN(data),
            MAX(data),
            COUNT(*)::integer,
            COUNT(DISTINCT ano_mes)::integer
        FROM dw.dim_data
        """
    ).fetchone()
    if dim_data_row is None:
        intervalo = IntervaloDimData(data_min=None, data_max=None, total_dias=0, total_meses=0)
    else:
        raw_min, raw_max, total_dias, total_meses = dim_data_row
        intervalo = IntervaloDimData(
            data_min=raw_min if isinstance(raw_min, date) else None,
            data_max=raw_max if isinstance(raw_max, date) else None,
            total_dias=as_int(total_dias),
            total_meses=as_int(total_meses),
        )

    distribuicao_imoveis = [
        DistribuicaoStatusImovel(status=str(status), quantidade=as_int(qtd))
        for status, qtd in conn.execute(
            """
            SELECT status, COUNT(*)::integer
            FROM dw.dim_imovel
            GROUP BY status
            ORDER BY status
            """
        ).fetchall()
    ]

    servicos = [
        ServicoFiltro(
            servico_id=str(servico_id),
            nome=str(nome),
            prazo_horas=as_int(prazo_horas),
        )
        for servico_id, nome, prazo_horas in conn.execute(
            """
            SELECT servico_id, nome, prazo_horas
            FROM dw.dim_servico
            ORDER BY nome
            """
        ).fetchall()
    ]

    configurar_parametros_kpi(conn, {})
    rows_07 = executar_sql_kpi(conn, "07_taxa_rejeicao.sql")
    invariantes = [
        InvarianteFonteItem(
            fonte=str(row[1]),
            recebidos=as_int(row[2]),
            aceitos=as_int(row[3]),
            rejeitados=as_int(row[4]),
            invariante_ok=as_int(row[2]) == as_int(row[3]) + as_int(row[4]),
        )
        for row in rows_07
    ]

    return SaudeDwBloco(
        contagens_tabelas=contagens,
        dim_data=intervalo,
        distribuicao_imoveis=distribuicao_imoveis,
        servicos=servicos,
        invariantes_fontes=invariantes,
        todas_invariantes_ok=len(invariantes) > 0 and all(i.invariante_ok for i in invariantes),
    )


def _coletar_evidencia_faturas(
    conn: psycopg.Connection[tuple[object, ...]],
) -> EvidenciaFaturasBloco:
    resumo_row = conn.execute(
        """
        SELECT
            COUNT(*)::integer,
            MIN(mes_referencia),
            MAX(mes_referencia),
            COUNT(DISTINCT mes_referencia)::integer
        FROM dw.fato_fatura
        """
    ).fetchone()
    if resumo_row is None:
        total_faturas, mes_min, mes_max, meses_cobertos = 0, None, None, 0
    else:
        raw_total, raw_min, raw_max, raw_meses = resumo_row
        total_faturas = as_int(raw_total)
        mes_min = raw_min if isinstance(raw_min, date) else None
        mes_max = raw_max if isinstance(raw_max, date) else None
        meses_cobertos = as_int(raw_meses)

    status_map = {
        str(status): FaturaPorStatusItem(
            status_pagamento=str(status),
            quantidade=as_int(qtd),
            volume_total_m3=as_optional_float(volume) or 0.0,
            valor_total=as_optional_float(valor) or 0.0,
        )
        for status, qtd, volume, valor in conn.execute(
            """
            SELECT
                status_pagamento,
                COUNT(*)::integer,
                COALESCE(SUM(volume_faturado_m3), 0)::numeric(14, 2),
                COALESCE(SUM(valor_fatura), 0)::numeric(14, 2)
            FROM dw.fato_fatura
            GROUP BY status_pagamento
            ORDER BY status_pagamento
            """
        ).fetchall()
    }
    por_status = [
        status_map.get(
            status_key,
            FaturaPorStatusItem(
                status_pagamento=status_key,
                quantidade=0,
                volume_total_m3=0.0,
                valor_total=0.0,
            ),
        )
        for status_key in ("paga", "em_aberto", "vencida")
    ]

    return EvidenciaFaturasBloco(
        fora_dos_kpis_prd=True,
        aviso=AVISO_EVIDENCIA_FATURAS,
        total_faturas=total_faturas,
        mes_min=mes_min,
        mes_max=mes_max,
        meses_cobertos=meses_cobertos,
        por_status_pagamento=por_status,
    )


def _carregar_consultas_oficiais() -> list[ConsultaSqlKpiItem]:
    itens: list[ConsultaSqlKpiItem] = []
    for arquivo in listar_arquivos_sql_kpi():
        conteudo = carregar_sql_kpi(arquivo)
        itens.append(
            ConsultaSqlKpiItem(
                arquivo=arquivo,
                titulo=_extrair_titulo_sql(arquivo, conteudo),
                sql=conteudo,
            )
        )
    return itens


def obter_dados_governanca(settings: WebSettings) -> GovernancaResponse:
    """Executa auditoria LGPD ao vivo, saúde do DW, evidência de Faturas e lista SQL oficial."""
    try:
        with open_reader_connection(settings) as conn, conn.transaction():
            ultima_sucesso = buscar_ultima_carga_sucesso(conn)
            if ultima_sucesso is None:
                return _governanca_indisponivel("sem_carga", MENSAGEM_SEM_CARGA)

            auditoria = _executar_auditoria_lgpd(conn)
            saude_dw = _coletar_saude_dw(conn)
            evidencia_faturas = _coletar_evidencia_faturas(conn)
    except psycopg.Error as exc:
        estado, mensagem = classificar_erro_banco(exc)
        return _governanca_indisponivel(estado, mensagem)

    return GovernancaResponse(
        pronto=True,
        estado="pronto",
        data_referencia_padrao=ultima_sucesso.data_carga,
        mensagem=None,
        comando_sugerido=None,
        auditoria_lgpd=auditoria,
        saude_dw=saude_dw,
        evidencia_faturas=evidencia_faturas,
        consultas_sql=_carregar_consultas_oficiais(),
    )
