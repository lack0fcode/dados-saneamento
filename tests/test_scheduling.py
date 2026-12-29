import hashlib
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import psycopg

from saneamento.config import Settings
from tests.helpers import falha_injetada_rejeitados

REPO_ROOT = Path(__file__).resolve().parents[1]
RUN_SCHEDULED_SH = REPO_ROOT / "scripts" / "run_scheduled.sh"
RUN_SCHEDULED_PS1 = REPO_ROOT / "scripts" / "run_scheduled.ps1"
CRONTAB_EXAMPLE = REPO_ROOT / "scripts" / "crontab.example"
WINDOWS_TASK_XML = REPO_ROOT / "scripts" / "windows_task_scheduler.xml"
TASK_NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
TABELAS_DW = (
    "dim_data",
    "dim_imovel",
    "dim_servico",
    "fato_fatura",
    "fato_chamado",
    "fato_chuva",
    "fato_ordem_servico",
)


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def test_run_scheduled_sh_executes_make_run_non_interactively_and_logs_output(
    tmp_path: Path,
) -> None:
    assert RUN_SCHEDULED_SH.is_file()
    assert os.access(RUN_SCHEDULED_SH, os.X_OK)

    syntax = subprocess.run(
        ["bash", "-n", str(RUN_SCHEDULED_SH)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert syntax.returncode == 0, syntax.stderr

    bin_dir = tmp_path / "bin"
    log_dir = tmp_path / "logs"
    stub_make = bin_dir / "make"
    _write_executable(
        stub_make,
        """#!/usr/bin/env bash
set -euo pipefail
echo "ARGS=$*"
echo "PWD=$PWD"
echo "PATH=$PATH"
echo "STDERR_LINE=aviso de execucao" >&2
""",
    )

    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "SANEAMENTO_LOG_DIR": str(log_dir),
    }
    proc = subprocess.run(
        [str(RUN_SCHEDULED_SH)],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    logs = sorted(log_dir.glob("carga_*.log"))
    assert len(logs) == 1
    content = logs[0].read_text(encoding="utf-8")
    assert "[INICIO]" in content
    assert f"repo={REPO_ROOT}" in content
    assert "ARGS=run" in content
    assert f"PWD={REPO_ROOT}" in content
    assert "STDERR_LINE=aviso de execucao" in content
    assert "[FIM]" in content
    assert "status=sucesso exit_code=0" in content

    path_line = next(line for line in content.splitlines() if line.startswith("PATH="))
    path_entries = path_line.removeprefix("PATH=").split(":")
    assert all(entry != "" for entry in path_entries)


def test_run_scheduled_sh_propagates_failure_exit_code_and_preserves_logs(
    tmp_path: Path,
) -> None:
    bin_dir = tmp_path / "bin"
    log_dir = tmp_path / "logs"
    state_file = tmp_path / "run_count"
    stub_make = bin_dir / "make"
    _write_executable(
        stub_make,
        f"""#!/usr/bin/env bash
set -euo pipefail
if [ ! -f "{state_file}" ]; then
    echo "1" > "{state_file}"
    echo "erro simulado na primeira execucao" >&2
    exit 2
fi
echo "segunda execucao ok"
""",
    )

    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "SANEAMENTO_LOG_DIR": str(log_dir),
    }

    first = subprocess.run(
        [str(RUN_SCHEDULED_SH)],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    assert first.returncode == 2
    logs_after_first = sorted(log_dir.glob("carga_*.log"))
    assert len(logs_after_first) == 1
    first_log_path = logs_after_first[0]
    first_log_content = first_log_path.read_text(encoding="utf-8")
    assert "erro simulado na primeira execucao" in first_log_content
    assert "status=falha exit_code=2" in first_log_content

    second = subprocess.run(
        [str(RUN_SCHEDULED_SH)],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    assert second.returncode == 0
    logs_after_second = sorted(log_dir.glob("carga_*.log"))
    assert len(logs_after_second) == 2
    second_log_path = next(p for p in logs_after_second if p != first_log_path)
    assert first_log_path.read_text(encoding="utf-8") == first_log_content
    second_log_content = second_log_path.read_text(encoding="utf-8")
    assert "segunda execucao ok" in second_log_content
    assert "status=sucesso exit_code=0" in second_log_content


def _validar_campo_cron(campo: str, minimo: int, maximo: int) -> bool:
    for parte in campo.split(","):
        if "/" in parte:
            base, step_txt = parte.split("/", 1)
            if not step_txt.isdigit() or int(step_txt) <= 0:
                return False
        else:
            base = parte
        if base == "*":
            continue
        if "-" in base:
            ini_txt, fim_txt = base.split("-", 1)
            if not (ini_txt.isdigit() and fim_txt.isdigit()):
                return False
            ini, fim = int(ini_txt), int(fim_txt)
            if not (minimo <= ini <= fim <= maximo):
                return False
        elif base.isdigit():
            if not (minimo <= int(base) <= maximo):
                return False
        else:
            return False
    return True


def test_crontab_example_has_valid_schedule_and_invokes_entrypoint() -> None:
    assert CRONTAB_EXAMPLE.is_file()
    linhas_ativas = [
        linha.strip()
        for linha in CRONTAB_EXAMPLE.read_text(encoding="utf-8").splitlines()
        if linha.strip() and not linha.strip().startswith("#")
    ]

    atribuicoes: dict[str, str] = {}
    entradas: list[str] = []
    for linha in linhas_ativas:
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", linha):
            chave, valor = linha.split("=", 1)
            atribuicoes[chave] = valor
        else:
            entradas.append(linha)

    assert atribuicoes.get("SHELL") == "/bin/bash"
    assert "PATH" in atribuicoes
    assert "/usr/local/bin" in atribuicoes["PATH"]
    assert len(entradas) >= 1

    limites = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
    for entrada in entradas:
        partes = entrada.split(None, 5)
        assert len(partes) == 6, f"Entrada cron inválida: {entrada}"
        for campo, (minimo, maximo) in zip(partes[:5], limites, strict=True):
            assert _validar_campo_cron(campo, minimo, maximo), (
                f"Campo cron fora da faixa ({minimo}-{maximo}): {campo}"
            )
        comando = partes[5]
        assert comando.endswith("scripts/run_scheduled.sh")


def test_run_scheduled_ps1_reuses_make_run_with_fallback_and_logging() -> None:
    assert RUN_SCHEDULED_PS1.is_file()
    content = RUN_SCHEDULED_PS1.read_text(encoding="utf-8")

    assert content.count("{") == content.count("}")
    assert content.count("(") == content.count(")")
    assert "$PSScriptRoot" in content
    assert "SANEAMENTO_LOG_DIR" in content
    assert "make run" in content
    assert "docker compose --env-file .env up -d --wait postgres" in content
    assert "uv run python -m saneamento" in content
    assert "[INICIO]" in content
    assert "[FIM]" in content
    assert "exit $exitCode" in content
    assert "$ErrorActionPreference = 'Stop'" not in content
    assert '$ErrorActionPreference = "Stop"' not in content

    pwsh = shutil.which("pwsh")
    if pwsh is not None:
        parse_cmd = (
            "$tokens = $null; $errors = $null; "
            f"[System.Management.Automation.Language.Parser]::ParseFile("
            f"'{RUN_SCHEDULED_PS1}', [ref]$tokens, [ref]$errors) | Out-Null; "
            "if ($errors.Count -gt 0) { $errors | ForEach-Object { $_.Message }; exit 1 }"
        )
        proc = subprocess.run(
            [pwsh, "-NoProfile", "-NonInteractive", "-Command", parse_cmd],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr or proc.stdout


def test_windows_task_scheduler_xml_is_valid_and_non_interactive() -> None:
    assert WINDOWS_TASK_XML.is_file()
    tree = ET.parse(WINDOWS_TASK_XML)
    root = tree.getroot()
    assert root.tag == "{http://schemas.microsoft.com/windows/2004/02/mit/task}Task"
    assert root.attrib.get("version") == "1.2"

    trigger = root.find("t:Triggers/t:CalendarTrigger", TASK_NS)
    assert trigger is not None
    assert trigger.findtext("t:Enabled", default="", namespaces=TASK_NS) == "true"
    assert trigger.findtext(
        "t:ScheduleByDay/t:DaysInterval", default="", namespaces=TASK_NS
    ) == "1"

    assert (
        root.findtext("t:Settings/t:MultipleInstancesPolicy", default="", namespaces=TASK_NS)
        == "IgnoreNew"
    )
    assert (
        root.findtext("t:Settings/t:StartWhenAvailable", default="", namespaces=TASK_NS)
        == "true"
    )
    assert (
        root.findtext("t:Settings/t:RunOnlyIfNetworkAvailable", default="", namespaces=TASK_NS)
        == "false"
    )

    command = root.findtext("t:Actions/t:Exec/t:Command", default="", namespaces=TASK_NS)
    arguments = root.findtext("t:Actions/t:Exec/t:Arguments", default="", namespaces=TASK_NS)
    workdir = root.findtext("t:Actions/t:Exec/t:WorkingDirectory", default="", namespaces=TASK_NS)
    assert command.lower() == "powershell.exe"
    assert "-NoProfile" in arguments
    assert "-NonInteractive" in arguments
    assert "-ExecutionPolicy Bypass" in arguments
    assert r"scripts\run_scheduled.ps1" in arguments
    assert workdir.strip() != ""


def _snapshot_raw(raw_dir: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    for path in sorted(raw_dir.rglob("*")):
        if path.is_file():
            rel = path.relative_to(raw_dir).as_posix()
            snapshot[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


def _snapshot_dw_e_rejeitados(
    settings: Settings,
) -> tuple[dict[str, list[tuple[object, ...]]], list[tuple[object, ...]]]:
    with psycopg.connect(settings.dsn) as conn:
        dw_snapshot = {
            table: conn.execute(f"SELECT * FROM dw.{table} ORDER BY 1").fetchall()
            for table in TABELAS_DW
        }
        rejeitados = conn.execute(
            """
            SELECT fonte, registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE carga_id = (
                SELECT MAX(carga_id) FROM quality.log_cargas WHERE status = 'sucesso'
            )
            ORDER BY fonte, registro_identificador, motivo, detalhe
            """
        ).fetchall()
    return dw_snapshot, rejeitados


def _listar_status_cargas(settings: Settings) -> list[str]:
    with psycopg.connect(settings.dsn) as conn:
        rows = conn.execute(
            "SELECT status FROM quality.log_cargas ORDER BY carga_id"
        ).fetchall()
    return [str(row[0]) for row in rows]


def test_scheduled_script_recovers_after_failure_without_duplicating_raw_or_dw(
    db_settings: Settings,
    tmp_path: Path,
) -> None:
    real_docker = shutil.which("docker")
    assert real_docker is not None, "docker precisa estar disponível no PATH para este teste"

    # Evita que POSTGRES_DB=saneamento_test no ambiente recrie o container postgres
    # durante "docker compose --env-file .env up -d --wait postgres" do Makefile.
    bin_dir = tmp_path / "bin"
    _write_executable(
        bin_dir / "docker",
        f"""#!/usr/bin/env bash
unset POSTGRES_DB
exec "{real_docker}" "$@"
""",
    )

    log_dir = tmp_path / "logs"
    env: dict[str, str] = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": os.environ.get("HOME", str(tmp_path)),
        "POSTGRES_HOST": db_settings.postgres_host,
        "POSTGRES_PORT": str(db_settings.postgres_port),
        "POSTGRES_DB": db_settings.postgres_db,
        "POSTGRES_USER": db_settings.postgres_user,
        "POSTGRES_PASSWORD": db_settings.postgres_password,
        "PBI_READER_USER": db_settings.pbi_reader_user,
        "PBI_READER_PASSWORD": db_settings.pbi_reader_password,
        "HMAC_SECRET_KEY": db_settings.hmac_secret_key,
        "DATA_INPUT_DIR": str(db_settings.data_input_dir),
        "RAW_DIR": str(db_settings.raw_dir),
        "CHUVA_MODO": "offline",
        "CHUVA_FIXTURE_PATH": str(REPO_ROOT / db_settings.chuva_fixture_path),
        "SANEAMENTO_LOG_DIR": str(log_dir),
    }
    for optional_key in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "USER"):
        if optional_key in os.environ:
            env[optional_key] = os.environ[optional_key]

    run1 = subprocess.run(
        [str(RUN_SCHEDULED_SH)],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run1.returncode == 0, run1.stderr
    logs1 = sorted(log_dir.glob("carga_*.log"))
    assert len(logs1) == 1
    log1_content = logs1[0].read_text(encoding="utf-8")
    assert "status=sucesso exit_code=0" in log1_content

    raw_after_1 = _snapshot_raw(db_settings.raw_dir)
    assert len(raw_after_1) > 0
    dw_after_1, rej_after_1 = _snapshot_dw_e_rejeitados(db_settings)
    assert _listar_status_cargas(db_settings) == ["sucesso"]

    with falha_injetada_rejeitados(db_settings, "chuva", "falha simulada no agendamento"):
        run2 = subprocess.run(
            [str(RUN_SCHEDULED_SH)],
            cwd=tmp_path,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
    assert run2.returncode != 0
    logs2 = sorted(log_dir.glob("carga_*.log"))
    assert len(logs2) == 2
    log2_path = next(p for p in logs2 if p != logs1[0])
    log2_content = log2_path.read_text(encoding="utf-8")
    assert logs1[0].read_text(encoding="utf-8") == log1_content
    assert "falha simulada no agendamento" in log2_content
    assert "status=falha" in log2_content
    assert _snapshot_raw(db_settings.raw_dir) == raw_after_1
    dw_after_2, rej_after_2 = _snapshot_dw_e_rejeitados(db_settings)
    assert dw_after_2 == dw_after_1
    assert rej_after_2 == rej_after_1
    assert _listar_status_cargas(db_settings) == ["sucesso", "falha"]

    run3 = subprocess.run(
        [str(RUN_SCHEDULED_SH)],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run3.returncode == 0, run3.stderr
    logs3 = sorted(log_dir.glob("carga_*.log"))
    assert len(logs3) == 3
    log3_path = next(p for p in logs3 if p not in (logs1[0], log2_path))
    assert logs1[0].read_text(encoding="utf-8") == log1_content
    assert log2_path.read_text(encoding="utf-8") == log2_content
    assert "status=sucesso exit_code=0" in log3_path.read_text(encoding="utf-8")
    assert _snapshot_raw(db_settings.raw_dir) == raw_after_1
    dw_after_3, rej_after_3 = _snapshot_dw_e_rejeitados(db_settings)
    assert dw_after_3 == dw_after_1
    assert rej_after_3 == rej_after_1
    assert _listar_status_cargas(db_settings) == ["sucesso", "falha", "sucesso"]




