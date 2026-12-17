# Quita el programa y sus accesos. Los datos y los respaldos se quedan.
Add-Type -AssemblyName System.Windows.Forms
$destino = Join-Path $env:LOCALAPPDATA 'Programs\Cotizador'
$r = [System.Windows.Forms.MessageBox]::Show("¿Quitar el Cotizador de esta computadora?`n`nTus cotizaciones y respaldos no se borran: si lo vuelves a instalar, ahí siguen.", 'Cotizador', 'YesNo', 'Question')
if ($r -ne 'Yes') { exit }
Set-Location $env:TEMP
Get-Process python, pythonw, node -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.StartsWith("$destino\", 'OrdinalIgnoreCase') } |
    Stop-Process -Force
Start-Sleep -Seconds 1
foreach ($c in 'Desktop', 'Programs', 'Startup') {
    Remove-Item (Join-Path ([Environment]::GetFolderPath($c)) 'Cotizador.lnk') -ErrorAction SilentlyContinue
}
Remove-Item -Recurse -Force $destino -ErrorAction SilentlyContinue
Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Cotizador' -ErrorAction SilentlyContinue
[System.Windows.Forms.MessageBox]::Show('Listo, se quitó el Cotizador.', 'Cotizador') | Out-Null
