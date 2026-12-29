#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

append_path_if_missing() {
    local dir="$1"
    if [ -z "${dir}" ] || [ ! -d "${dir}" ]; then
        return 0
    fi
    case ":${PATH:-}:" in
        *":${dir}:"*) ;;
        *)
            if [ -n "${PATH:-}" ]; then
                PATH="${PATH}:${dir}"
            else
                PATH="${dir}"
            fi
            ;;
    esac
}

append_path_if_missing "/usr/local/bin"
append_path_if_missing "/opt/homebrew/bin"
append_path_if_missing "/Applications/Docker.app/Contents/Resources/bin"
if [ -n "${HOME:-}" ]; then
    append_path_if_missing "${HOME}/.local/bin"
    append_path_if_missing "${HOME}/.cargo/bin"
fi
append_path_if_missing "/usr/bin"
append_path_if_missing "/bin"
export PATH

LOG_DIR="${SANEAMENTO_LOG_DIR:-${REPO_ROOT}/logs}"
mkdir -p "${LOG_DIR}"
LOG_FILE="${LOG_DIR}/carga_$(date '+%Y%m%d_%H%M%S')_$$.log"

inicio_ts="$(date '+%Y-%m-%dT%H:%M:%S%z')"
printf '[INICIO] %s repo=%s\n' "${inicio_ts}" "${REPO_ROOT}" >>"${LOG_FILE}"

if ! command -v make >/dev/null 2>&1; then
    fim_ts="$(date '+%Y-%m-%dT%H:%M:%S%z')"
    printf '[ERRO] comando "make" nao encontrado no PATH=%s\n' "${PATH}" >>"${LOG_FILE}"
    printf '[FIM] %s status=falha exit_code=127\n' "${fim_ts}" >>"${LOG_FILE}"
    exit 127
fi

set +e
make run </dev/null >>"${LOG_FILE}" 2>&1
EXIT_CODE=$?
set -e

fim_ts="$(date '+%Y-%m-%dT%H:%M:%S%z')"
if [ "${EXIT_CODE}" -eq 0 ]; then
    status="sucesso"
else
    status="falha"
fi
printf '[FIM] %s status=%s exit_code=%d\n' "${fim_ts}" "${status}" "${EXIT_CODE}" >>"${LOG_FILE}"
exit "${EXIT_CODE}"
