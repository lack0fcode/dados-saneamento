# Ponto de entrada não-interativo para o Agendador de Tarefas do Windows.
# Reaproveita "make run" quando disponível; caso contrário, executa os mesmos
# passos do Makefile (garantir .env, subir PostgreSQL e rodar o pipeline).

$ErrorActionPreference = 'Continue'

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -Path $RepoRoot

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

$LogDir = if ($env:SANEAMENTO_LOG_DIR) {
    $env:SANEAMENTO_LOG_DIR
} else {
    Join-Path $RepoRoot 'logs'
}
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir ("carga_{0}_{1}.log" -f (Get-Date -Format 'yyyyMMdd_HHmmss'), $PID)

$inicioTs = Get-Date -Format 'o'
Add-Content -Path $LogFile -Value "[INICIO] $inicioTs repo=$RepoRoot" -Encoding utf8

function Invoke-Logged {
    param([scriptblock]$Command)
    # Em Windows PowerShell 5.1, redirecionar stderr de comandos nativos com
    # ErrorActionPreference = 'Stop' gera NativeCommandError mesmo em status normal.
    & $Command *>&1 | ForEach-Object { $_.ToString() } | Add-Content -Path $LogFile -Encoding utf8
    if ($null -eq $LASTEXITCODE) {
        return 0
    }
    return [int]$LASTEXITCODE
}

$exitCode = 0
if (Get-Command make -ErrorAction SilentlyContinue) {
    $exitCode = Invoke-Logged { make run }
} else {
    if (-not (Test-Path -Path '.env')) {
        Copy-Item -Path '.env.example' -Destination '.env'
        Add-Content -Path $LogFile -Value '[INFO] .env criado a partir de .env.example' -Encoding utf8
    }

    $exitCode = Invoke-Logged { docker compose --env-file .env up -d --wait postgres }
    if ($exitCode -eq 0) {
        $exitCode = Invoke-Logged { uv run python -m saneamento }
    }
}

$fimTs = Get-Date -Format 'o'
$status = if ($exitCode -eq 0) { 'sucesso' } else { 'falha' }
Add-Content -Path $LogFile -Value "[FIM] $fimTs status=$status exit_code=$exitCode" -Encoding utf8
exit $exitCode
