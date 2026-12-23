param(
    [Parameter(Mandatory = $true)]
    [string]$Ec2Host,

    [string]$KeyPath = (Join-Path $env:USERPROFILE ".ssh\id_rsa"),
    [string]$User = "ubuntu",
    [int]$AppPort = 80,
    [string]$RemoteDir = "/opt/prospecta"
)

$ErrorActionPreference = "Stop"

function Require-Command([string]$Name) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "No se encontró el comando '$Name'. Instala OpenSSH Client y asegúrate de tener 'tar' disponible."
    }
}

function Get-EnvValue([hashtable]$Map, [string]$Key, [string]$Default = "") {
    if ($Map.ContainsKey($Key) -and -not [string]::IsNullOrWhiteSpace($Map[$Key])) {
        return $Map[$Key]
    }
    return $Default
}

function New-UrlSafeSecret([int]$Bytes = 24) {
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $buffer = New-Object byte[] $Bytes
        $rng.GetBytes($buffer)
        return [Convert]::ToBase64String($buffer).Replace("+", "-").Replace("/", "_").TrimEnd("=")
    } finally {
        $rng.Dispose()
    }
}

function Write-Utf8NoBom([string]$Path, [string]$Content) {
    $encoding = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $Content.Replace("`r`n", "`n"), $encoding)
}

Require-Command "ssh"
Require-Command "scp"
Require-Command "tar"

if (-not (Test-Path -LiteralPath $KeyPath)) {
    throw "No se encontró la llave SSH en: $KeyPath"
}

$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$TmpDir = Join-Path $env:TEMP ("prospecta-deploy-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $TmpDir | Out-Null

$SshTarget = "$User@$Ec2Host"
$SshBase = @("-i", $KeyPath, "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=20")

try {
    # Leer tokens y configuración desde el .env local (si existe)
    $LocalEnv = @{}
    $LocalEnvPath = Join-Path $ProjectDir ".env"
    if (Test-Path -LiteralPath $LocalEnvPath) {
        foreach ($line in Get-Content -LiteralPath $LocalEnvPath) {
            if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
                $LocalEnv[$matches[1]] = $matches[2].Trim().Trim('"').Trim("'")
            }
        }
    }

    # Reutilizar secretos existentes del servidor si ya fue desplegado antes.
    $RemoteEnv = @{}
    try {
        $remoteEnvLines = & ssh @SshBase $SshTarget "sudo cat '$RemoteDir/.env.docker' 2>/dev/null || true"
        foreach ($line in $remoteEnvLines) {
            if ($line -match '^([A-Za-z_][A-Za-z0-9_]*)=(.+)$') {
                $RemoteEnv[$matches[1]] = $matches[2].Trim()
            }
        }
    } catch {
        # Primer despliegue o servidor aún sin acceso.
    }
    $ExistingPassword = Get-EnvValue $RemoteEnv "POSTGRES_PASSWORD" ""
    if ($ExistingPassword -eq "CAMBIAR_PASSWORD_SEGURA") { $ExistingPassword = "" }
    $DbPassword = if ($ExistingPassword) { $ExistingPassword } else { New-UrlSafeSecret 24 }

    $ApifyToken = Get-EnvValue $LocalEnv "APIFY_API_TOKEN" ""
    $OpenRouterKey = Get-EnvValue $LocalEnv "OPENROUTER_API_KEY" ""
    $OpenRouterModel = Get-EnvValue $LocalEnv "OPENROUTER_MODEL" "deepseek/deepseek-v4.1-flash"
    $AiBatch = Get-EnvValue $LocalEnv "AI_BATCH_SIZE" "5"
    $AiMaxProfiles = Get-EnvValue $LocalEnv "AI_MAX_PROFILES_PER_RUN" "100"
    $AiMaxTokens = Get-EnvValue $LocalEnv "AI_MAX_OUTPUT_TOKENS" "6000"
    $AiMaxChars = Get-EnvValue $LocalEnv "AI_MAX_PROFILE_CHARS" "12000"
    $AiReasoning = Get-EnvValue $LocalEnv "AI_REASONING_ENABLED" "false"
    $ApifyPrice = Get-EnvValue $LocalEnv "APIFY_PROFILE_PRICE_PER_1000" "6.0"
    $DefaultCount = Get-EnvValue $LocalEnv "DEFAULT_REQUESTED_COUNT" "25"
    $MaxRequested = Get-EnvValue $LocalEnv "MAX_REQUESTED_COUNT" "25"
    $LogLevel = Get-EnvValue $LocalEnv "LOG_LEVEL" "INFO"

    $AppUsername = Get-EnvValue $LocalEnv "APP_USERNAME" "admin"
    $AppPassword = Get-EnvValue $LocalEnv "APP_PASSWORD" ""
    if (-not $AppPassword -or $AppPassword -eq "CAMBIAR_PASSWORD_APP") {
        $AppPassword = Get-EnvValue $RemoteEnv "APP_PASSWORD" ""
    }
    if (-not $AppPassword -or $AppPassword -eq "CAMBIAR_PASSWORD_APP") {
        $AppPassword = New-UrlSafeSecret 10
        Write-Host "Se generó una contraseña nueva para el login de la app: $AppPassword"
    }
    $AuthSecret = Get-EnvValue $LocalEnv "AUTH_SECRET" ""
    if (-not $AuthSecret -or $AuthSecret -eq "CAMBIAR_SECRETO_AUTH") {
        $AuthSecret = Get-EnvValue $RemoteEnv "AUTH_SECRET" ""
    }
    if (-not $AuthSecret -or $AuthSecret -eq "CAMBIAR_SECRETO_AUTH") {
        $AuthSecret = New-UrlSafeSecret 32
    }
    $AuthHours = Get-EnvValue $LocalEnv "AUTH_SESSION_HOURS" "24"

    if (-not $ApifyToken) {
        Write-Warning "APIFY_API_TOKEN está vacío en tu .env local; las búsquedas no funcionarán en la EC2 hasta configurarlo."
    }
    if (-not $OpenRouterKey) {
        Write-Warning "OPENROUTER_API_KEY está vacío en tu .env local; el análisis con IA no funcionará en la EC2 hasta configurarlo."
    }

    $EnvLines = @(
        "POSTGRES_USER=prospecta",
        "POSTGRES_PASSWORD=$DbPassword",
        "POSTGRES_DB=prospecta",
        "APP_PORT=$AppPort",
        "APP_USERNAME=$AppUsername",
        "APP_PASSWORD=$AppPassword",
        "AUTH_SECRET=$AuthSecret",
        "AUTH_SESSION_HOURS=$AuthHours",
        "APIFY_API_TOKEN=$ApifyToken",
        "APIFY_PROFILE_PRICE_PER_1000=$ApifyPrice",
        "DEFAULT_REQUESTED_COUNT=$DefaultCount",
        "MAX_REQUESTED_COUNT=$MaxRequested",
        "OPENROUTER_API_KEY=$OpenRouterKey",
        "OPENROUTER_MODEL=$OpenRouterModel",
        "AI_PROMPT_PATH=prompts/evaluation_criteria.md",
        "AI_BATCH_SIZE=$AiBatch",
        "AI_MAX_PROFILES_PER_RUN=$AiMaxProfiles",
        "AI_MAX_OUTPUT_TOKENS=$AiMaxTokens",
        "AI_MAX_PROFILE_CHARS=$AiMaxChars",
        "AI_REASONING_ENABLED=$AiReasoning",
        "LOG_LEVEL=$LogLevel"
    )
    $EnvFile = Join-Path $TmpDir "prospecta.env.docker"
    Write-Utf8NoBom $EnvFile (($EnvLines -join "`n") + "`n")

    $RemoteScript = Join-Path $TmpDir "prospecta.remote.sh"
    $RemoteContent = @"
#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$RemoteDir"
sudo mkdir -p "`$APP_DIR"
sudo chown -R "`$(id -u):`$(id -g)" "`$APP_DIR"
tar -xzf /tmp/prospecta.tar.gz -C "`$APP_DIR" --strip-components=1
cp /tmp/prospecta.env.docker "`$APP_DIR/.env.docker"
chmod 600 "`$APP_DIR/.env.docker"
sudo bash "`$APP_DIR/deploy/ec2-bootstrap.sh"
cd "`$APP_DIR"
sudo bash deploy/up.sh
rm -f /tmp/prospecta.tar.gz /tmp/prospecta.env.docker /tmp/prospecta.remote.sh
"@
    Write-Utf8NoBom $RemoteScript $RemoteContent

    $Bundle = Join-Path $TmpDir "prospecta.tar.gz"
    Push-Location $ProjectDir
    try {
        & tar -czf $Bundle `
            --exclude=.venv `
            --exclude=venv `
            --exclude=.git `
            --exclude=.env `
            --exclude=.env.docker `
            --exclude=logs `
            --exclude=tests `
            --exclude=__pycache__ `
            --exclude=.pytest_cache `
            --exclude="*.pyc" `
            -C $ProjectDir .
        if ($LASTEXITCODE -ne 0) { throw "No se pudo empaquetar el proyecto con tar." }
    } finally {
        Pop-Location
    }

    Write-Host "Subiendo proyecto a $Ec2Host ..."
    & scp @SshBase $Bundle "$($SshTarget):/tmp/prospecta.tar.gz"
    if ($LASTEXITCODE -ne 0) { throw "Falló scp del proyecto." }
    & scp @SshBase $EnvFile "$($SshTarget):/tmp/prospecta.env.docker"
    if ($LASTEXITCODE -ne 0) { throw "Falló scp del archivo de configuración." }
    & scp @SshBase $RemoteScript "$($SshTarget):/tmp/prospecta.remote.sh"
    if ($LASTEXITCODE -ne 0) { throw "Falló scp del script remoto." }

    Write-Host "Instalando Docker, base de datos y aplicación en la EC2 ..."
    & ssh @SshBase $SshTarget "bash /tmp/prospecta.remote.sh"
    if ($LASTEXITCODE -ne 0) { throw "Falló el despliegue remoto." }

    $Url = if ($AppPort -eq 80) { "http://$Ec2Host" } else { "http://${Ec2Host}:${AppPort}" }
    Write-Host ""
    Write-Host "Despliegue completado: $Url"
    Write-Host "Login de la app -> usuario: $AppUsername | contraseña: (la de APP_PASSWORD en tu .env o la generada arriba)"
    Write-Host "Recuerda que el Security Group de la EC2 debe permitir el puerto $AppPort (y 22 para SSH)."
} finally {
    if (Test-Path -LiteralPath $TmpDir) {
        Remove-Item -LiteralPath $TmpDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
