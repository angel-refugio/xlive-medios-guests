# Enciende la app y la comparte por ngrok con inicio de sesión de Google.
#   .\tunnel\start_tunnel.ps1              enciende todo y abre el túnel (Ctrl+C apaga)
#   .\tunnel\start_tunnel.ps1 -SinTunel    enciende todo sin ngrok, para probar en local
#   .\tunnel\start_tunnel.ps1 -Apagar      apaga backend y frontend si quedaron encendidos
param(
    [switch]$SinTunel,
    [switch]$Apagar
)

$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"
$Policy = Join-Path $PSScriptRoot "policy.yml"
$BackendPort = 8010
$FrontendPort = 5180

function Stop-WithError([string]$Function, [string]$Message) {
    throw "[tunnel.start_tunnel.$Function] $Message"
}

function Get-PortOwner([int]$Port) {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $conn) { return $null }
    return Get-CimInstance Win32_Process -Filter "ProcessId = $($conn.OwningProcess)"
}

# Solo detiene procesos reconocibles de este proyecto; cualquier otro se deja como está.
function Stop-AppProcesses {
    foreach ($item in @(@($BackendPort, "app\.main:app"), @($FrontendPort, "vite"))) {
        $owner = Get-PortOwner $item[0]
        if ($null -eq $owner) { continue }
        if ($owner.CommandLine -match $item[1]) {
            & taskkill.exe /PID $owner.ProcessId /T /F | Out-Null
            Write-Host "Apagado el proceso del puerto $($item[0])."
        } else {
            Write-Warning "El puerto $($item[0]) lo usa otro programa (PID $($owner.ProcessId)); no se detuvo."
        }
    }
}

function Test-Requirements {
    if (-not (Test-Path (Join-Path $Root ".env"))) { Stop-WithError "Test-Requirements" "Falta el archivo .env en la raíz" }
    if (-not (Test-Path $Python)) { Stop-WithError "Test-Requirements" "Falta backend\.venv (ver README)" }
    if (-not (Test-Path (Join-Path $Frontend "node_modules"))) { Stop-WithError "Test-Requirements" "Falta frontend\node_modules (ejecuta npm install)" }
    foreach ($tool in "docker", "npm.cmd") {
        if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { Stop-WithError "Test-Requirements" "No se encontró $tool en el PATH" }
    }
    if (-not $SinTunel) {
        if (-not (Get-Command ngrok -ErrorAction SilentlyContinue)) { Stop-WithError "Test-Requirements" "No se encontró ngrok en el PATH" }
        if (-not (Test-Path $Policy)) { Stop-WithError "Test-Requirements" "Falta tunnel\policy.yml (copia policy.example.yml y pon los correos)" }
        # Sin la regla de Google el sistema quedaría abierto a cualquiera con el enlace.
        $rules = (Get-Content $Policy | Where-Object { $_ -notmatch '^\s*#' }) -join "`n"
        if ($rules -match "CORREO_") { Stop-WithError "Test-Requirements" "tunnel\policy.yml todavía tiene correos de ejemplo (CORREO_...)" }
        if ($rules -notmatch "type:\s*oauth" -or $rules -notmatch "type:\s*deny") { Stop-WithError "Test-Requirements" "tunnel\policy.yml debe conservar las acciones oauth y deny" }
    }
    foreach ($port in $BackendPort, $FrontendPort) {
        if ($null -ne (Get-PortOwner $port)) { Stop-WithError "Test-Requirements" "El puerto $port ya está en uso. Ejecuta: .\tunnel\start_tunnel.ps1 -Apagar" }
    }
}

function Test-Docker {
    & cmd.exe /c "docker info >nul 2>&1"
    return $LASTEXITCODE -eq 0
}

function Start-Database {
    if (-not (Test-Docker)) {
        $desktop = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
        if (-not (Test-Path $desktop)) { Stop-WithError "Start-Database" "Docker no responde; abre Docker Desktop" }
        Write-Host "Abriendo Docker Desktop..."
        Start-Process $desktop
        $limit = (Get-Date).AddMinutes(3)
        while (-not (Test-Docker)) {
            if ((Get-Date) -gt $limit) { Stop-WithError "Start-Database" "Docker no respondió en 3 minutos" }
            Start-Sleep -Seconds 3
        }
    }
    & docker compose --env-file .env up -d --wait db
    if ($LASTEXITCODE -ne 0) { Stop-WithError "Start-Database" "No se pudo encender la base de datos" }
}

function Backup-Database {
    Push-Location $Backend
    try {
        & $Python -c "from scripts.carga import backup_database, DEFAULT_CONTAINER; print(backup_database(DEFAULT_CONTAINER, 'tunel'))"
        if ($LASTEXITCODE -ne 0) { Stop-WithError "Backup-Database" "El respaldo falló; no se abre el túnel sin respaldo" }
    } finally { Pop-Location }
}

function Wait-Url([string]$Url, [string]$Name) {
    $limit = (Get-Date).AddSeconds(60)
    while ((Get-Date) -le $limit) {
        try {
            Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5 | Out-Null
            return
        } catch { Start-Sleep -Seconds 2 }
    }
    Stop-WithError "Wait-Url" "$Name no respondió en 60 s ($Url); revisa su ventana"
}

function Start-App {
    # cmd /k deja la ventana abierta para poder leer el error si algo falla.
    Start-Process cmd.exe -WorkingDirectory $Backend -WindowStyle Minimized -ArgumentList "/k", ".venv\Scripts\python.exe -m uvicorn app.main:app --port $BackendPort"
    Wait-Url "http://127.0.0.1:$BackendPort/health" "El backend"

    Push-Location $Frontend
    try {
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { Stop-WithError "Start-App" "Falló la compilación del frontend" }
    } finally { Pop-Location }

    Start-Process cmd.exe -WorkingDirectory $Frontend -WindowStyle Minimized -ArgumentList "/k", "npm run preview -- --host 127.0.0.1 --port $FrontendPort --strictPort"
    Wait-Url "http://127.0.0.1:$FrontendPort/api/health" "El frontend"
}

# Evita que Windows suspenda la laptop por inactividad mientras el script siga abierto.
# No cambia la configuración de energía y no evita la suspensión al cerrar la tapa.
function Set-KeepAwake([bool]$Enabled) {
    if (-not ("XLive.Power" -as [type])) {
        Add-Type -Namespace XLive -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint flags);'
    }
    $continuous = [uint32]2147483648
    $flags = if ($Enabled) { $continuous -bor [uint32]1 } else { $continuous }
    [XLive.Power]::SetThreadExecutionState($flags) | Out-Null
}

if ($Apagar) {
    Stop-AppProcesses
    return
}

$started = $false
Push-Location $Root
try {
    Test-Requirements
    Write-Host "1/3 Base de datos"
    Start-Database
    Write-Host "2/3 Respaldo"
    Backup-Database
    Write-Host "3/3 Backend y frontend"
    $started = $true
    Start-App
    Set-KeepAwake $true
    if ($SinTunel) {
        Read-Host "Listo en http://localhost:$FrontendPort (sin túnel). Pulsa Enter para apagar"
    } else {
        Write-Host "Abriendo el túnel. El enlace aparece en 'Forwarding'. Ctrl+C para apagar."
        & ngrok http "http://127.0.0.1:$FrontendPort" --traffic-policy-file $Policy
        if ($LASTEXITCODE -ne 0) { Write-Warning "[tunnel.start_tunnel] ngrok terminó con código $LASTEXITCODE" }
    }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    if ($started) {
        Set-KeepAwake $false
        Stop-AppProcesses
        Write-Host "Aplicación apagada. La base de datos sigue en Docker (para apagarla: docker compose stop db)."
    }
    Pop-Location
}
