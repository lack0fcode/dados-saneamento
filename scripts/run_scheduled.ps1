﻿# Ponto de entrada não-interativo para o Agendador de Tarefas do Windows.
# Reaproveita "make run" quando disponível; caso contrário, executa os mesmos
# passos do Makefile (validar .env, subir PostgreSQL e rodar o pipeline).

$ErrorActionPreference = 'Continue'

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..') -ErrorAction Stop).Path
Set-Location -Path $RepoRoot -ErrorAction Stop

function Add-PathIfMissing {
    param([string]$Dir)
    if ([string]::IsNullOrWhiteSpace($Dir) -or -not (Test-Path -Path $Dir -PathType Container)) {
        return
    }
    $entries = @()
    if (-not [string]::IsNullOrWhiteSpace($env:PATH)) {
        $entries = $env:PATH -split ';'
    }
    if ($entries -notcontains $Dir) {
        if ([string]::IsNullOrWhiteSpace($env:PATH)) {
            $env:PATH = $Dir
        } else {
            $env:PATH = "$($env:PATH);$Dir"
        }
    }
}

if (-not [string]::IsNullOrWhiteSpace($env:USERPROFILE)) {
    Add-PathIfMissing (Join-Path $env:USERPROFILE '.local\bin')
    Add-PathIfMissing (Join-Path $env:USERPROFILE '.cargo\bin')
}
Add-PathIfMissing 'C:\Program Files\Docker\Docker\resources\bin'

$LogDir = if ($env:SANEAMENTO_LOG_DIR) {
    $env:SANEAMENTO_LOG_DIR
} else {
    Join-Path $RepoRoot 'logs'
}
New-Item -ItemType Directory -Force -Path $LogDir -ErrorAction Stop | Out-Null
$LogFile = Join-Path $LogDir ("carga_{0}_{1}.log" -f (Get-Date -Format 'yyyyMMdd_HHmmss'), $PID)

$inicioTs = Get-Date -Format 'o'
Add-Content -Path $LogFile -Value "[INICIO] $inicioTs repo=$RepoRoot" -Encoding utf8

function Invoke-Logged {
    param([scriptblock]$Command)
    # Em Windows PowerShell 5.1, redirecionar stderr de comandos nativos com
    # ErrorActionPreference = 'Stop' gera NativeCommandError mesmo em status normal.
    # Resetamos LASTEXITCODE e validamos $? para nunca reportar sucesso falso.
    $global:LASTEXITCODE = $null
    $output = & $Command *>&1
    $cmdOk = $?
    $exit = $global:LASTEXITCODE
    $lines = foreach ($item in $output) {
        if ($null -ne $item) {
            $item.ToString()
        }
    }
    if ($lines) {
        Add-Content -Path $LogFile -Value $lines -Encoding utf8
    }
    if ($null -ne $exit) {
        return [int]$exit
    }
    if ($cmdOk) {
        return 0
    }
    return 1
}

$exitCode = 0
if (-not (Test-Path -Path '.env' -PathType Leaf)) {
    Add-Content -Path $LogFile -Value '[ERRO] arquivo .env nao encontrado na raiz do repositorio. Copie .env.example para .env e configure HMAC_SECRET_KEY.' -Encoding utf8
    $exitCode = 1
} elseif (Get-Command make -ErrorAction SilentlyContinue) {
    $exitCode = Invoke-Logged { make run }
} else {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Add-Content -Path $LogFile -Value "[ERRO] comando `"docker`" nao encontrado no PATH=$($env:PATH)" -Encoding utf8
        $exitCode = 127
    } elseif (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Add-Content -Path $LogFile -Value "[ERRO] comando `"uv`" nao encontrado no PATH=$($env:PATH)" -Encoding utf8
        $exitCode = 127
    } else {
        $exitCode = Invoke-Logged { docker compose --env-file .env up -d --wait postgres }
        if ($exitCode -eq 0) {
            $exitCode = Invoke-Logged { uv run python -m saneamento }
        }
    }
}

$fimTs = Get-Date -Format 'o'
$status = if ($exitCode -eq 0) { 'sucesso' } else { 'falha' }
Add-Content -Path $LogFile -Value "[FIM] $fimTs status=$status exit_code=$exitCode" -Encoding utf8
exit $exitCode
