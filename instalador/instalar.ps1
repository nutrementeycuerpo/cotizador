# Instala el Cotizador solo para este usuario (no pide permisos de administrador).
# Con COTIZADOR_PRUEBA=<carpeta> instala ahi adentro, sin tocar el escritorio ni el inicio de Windows.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.IO.Compression.FileSystem
$aqui = Split-Path -Parent $MyInvocation.MyCommand.Path
$prueba = $env:COTIZADOR_PRUEBA
if ($prueba) {
    $destino = Join-Path $prueba 'Programs\Cotizador'
    $escritorio = $menu = $inicio = Join-Path $prueba 'accesos'
    New-Item -ItemType Directory -Force $escritorio | Out-Null
} else {
    $destino = Join-Path $env:LOCALAPPDATA 'Programs\Cotizador'
    $escritorio = [Environment]::GetFolderPath('Desktop')
    $menu = [Environment]::GetFolderPath('Programs')
    $inicio = [Environment]::GetFolderPath('Startup')
}

$v = New-Object System.Windows.Forms.Form -Property @{
    Text = 'Cotizador'; Width = 400; Height = 130; StartPosition = 'CenterScreen'
    FormBorderStyle = 'FixedDialog'; ControlBox = $false; TopMost = $true }
$v.Controls.Add((New-Object System.Windows.Forms.Label -Property @{
    Text = "Instalando el Cotizador...`nTarda alrededor de un minuto. Se abre solo al terminar."
    Dock = 'Fill'; TextAlign = 'MiddleCenter' }))

function Show-Aviso($texto, $icono) {
    if ($prueba) { Add-Content (Join-Path $prueba 'avisos.txt') $texto -Encoding utf8; return }
    [System.Windows.Forms.MessageBox]::Show($texto, 'Cotizador', 'OK', $icono) | Out-Null
}

# Lo que le falta a esta compu para poder instalar (vacio = todo bien).
function Get-Faltante {
    if (-not [Environment]::Is64BitOperatingSystem) { return 'Esta computadora tiene Windows de 32 bits. Se necesita Windows 10 u 11 de 64 bits.' }
    if ([Environment]::OSVersion.Version.Major -lt 10) { return 'Esta computadora tiene un Windows anterior. Se necesita Windows 10 u 11 de 64 bits.' }
    $libre = (New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($destino))).AvailableFreeSpace
    if ($libre -lt 1GB) { return "Hay muy poco espacio en el disco ($([math]::Round($libre / 1MB)) MB libres). Libera al menos 1 GB y vuelve a intentar." }
}

function Test-Navegador {
    foreach ($base in $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA) {
        foreach ($exe in 'Google\Chrome\Application\chrome.exe', 'Microsoft\Edge\Application\msedge.exe') {
            if ($base -and (Test-Path (Join-Path $base $exe))) { return $true }
        }
    }
    return $false
}

# Espera a que el programa conteste (la primera vez tarda mas, sobre todo con antivirus o disco lento).
function Wait-Programa {
    $limite = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $limite) {
        try {
            if ((Invoke-RestMethod 'http://127.0.0.1:8765/api/salud' -TimeoutSec 3).app -eq 'cotizador') { return $true }
        } catch { }
        Start-Sleep -Seconds 1
    }
    return $false
}

function New-Acceso($carpeta, $nombre, $argumentos) {
    $a = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $carpeta "$nombre.lnk"))
    $a.TargetPath = "$destino\python\pythonw.exe"
    $a.Arguments = "`"$destino\lanzador.py`"$argumentos"
    $a.WorkingDirectory = $destino
    $a.IconLocation = "$destino\cotizador.ico"
    $a.Save()
}

$falta = Get-Faltante
if ($falta) {
    Show-Aviso "No se puede instalar el Cotizador.`n`n$falta" 'Error'
    exit 1
}

try {
    $v.Show(); $v.Refresh()
    # Se descomprime aparte: si algo falla, la version anterior queda intacta.
    $nuevo = "$destino.nuevo"
    if (Test-Path $nuevo) { Remove-Item -Recurse -Force $nuevo }
    [IO.Compression.ZipFile]::ExtractToDirectory("$aqui\programa.zip", $nuevo)

    Get-Process python, pythonw, node -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith("$destino\", 'OrdinalIgnoreCase') } |
        Stop-Process -Force
    Start-Sleep -Seconds 1
    if (Test-Path $destino) { Remove-Item -Recurse -Force $destino }
    Move-Item $nuevo $destino

    New-Acceso $escritorio 'Cotizador' ''
    if (-not $prueba) { New-Acceso $menu 'Cotizador' '' }
    New-Acceso $inicio $(if ($prueba) { 'Cotizador inicio' } else { 'Cotizador' }) ' --segundo-plano'

    if (-not $prueba) {
        $reg = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Cotizador'
        New-Item -Force $reg | Out-Null
        Set-ItemProperty $reg DisplayName 'Cotizador de remodelaciones'
        Set-ItemProperty $reg DisplayVersion (Get-Content "$aqui\version.txt")
        Set-ItemProperty $reg DisplayIcon "$destino\cotizador.ico"
        Set-ItemProperty $reg InstallLocation $destino
        Set-ItemProperty $reg UninstallString "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$destino\desinstalar.ps1`""
        Set-ItemProperty $reg NoModify 1 -Type DWord
        Set-ItemProperty $reg NoRepair 1 -Type DWord
    }
    Start-Process "$destino\python\pythonw.exe" "`"$destino\lanzador.py`"" -WorkingDirectory $destino
    $listo = Wait-Programa
    $v.Close()
    if (-not $listo) {
        Show-Aviso "El Cotizador se instaló, pero no abrió.`n`nReinicia la computadora y ábrelo desde el escritorio. Si sigue igual, manda este archivo:`n$env:LOCALAPPDATA\Cotizador\registro.txt" 'Warning'
    } elseif (-not (Test-Navegador)) {
        Show-Aviso 'El Cotizador quedó instalado, pero esta computadora no tiene Chrome ni Edge. Instala uno de los dos: sin él no se pueden buscar precios en Comex ni en Costco.' 'Warning'
    }
} catch {
    $v.Close()
    if ($prueba) { $_ | Out-String | Set-Content (Join-Path $prueba 'error.txt') -Encoding utf8; exit 1 }
    [System.Windows.Forms.MessageBox]::Show("No se pudo instalar el Cotizador:`n$($_.Exception.Message)`n`nCierra el programa si está abierto y vuelve a intentar.", 'Cotizador', 'OK', 'Error') | Out-Null
    exit 1
}
