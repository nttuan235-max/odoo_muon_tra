param(
    [switch]$Upgrade,
    [switch]$Test,
    [string]$Database = "muon_tra_dev"
)

$ErrorActionPreference = "Stop"
$pythonExe = "C:\Users\Administrator\anaconda3\envs\odoo16\python.exe"
$odooBin = "C:\Users\Administrator\odoo\odoo-bin"
$odooConf = "C:\Users\Administrator\odoo\odoo.conf"
$wkhtmlBin = "C:\Program Files\wkhtmltopdf\bin"
if ((Test-Path $wkhtmlBin) -and ($env:PATH -notlike "*$wkhtmlBin*")) {
    $env:PATH = "$wkhtmlBin;$env:PATH"
}

# Tự động dừng tiến trình Odoo cũ đang giữ port 8069 để luôn nạp code mới nhất
$oldConns = Get-NetTCPConnection -LocalPort 8069 -State Listen -ErrorAction SilentlyContinue
foreach ($conn in $oldConns) {
    if ($conn.OwningProcess -gt 0) {
        Write-Host "Stopping old Odoo server (PID $($conn.OwningProcess)) on port 8069..." -ForegroundColor Yellow
        Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 500
    }
}

$argsList = @($odooBin, "-c", $odooConf, "-d", $Database, "--proxy-mode")

if ($Upgrade -or $Test) {
    $argsList += @("-u", "company_equipment_lending")
}
if ($Test) {
    $argsList += @("--test-enable", "--test-tags", "/company_equipment_lending", "--stop-after-init")
}

Write-Host "Running: $pythonExe $($argsList -join ' ')" -ForegroundColor Cyan
& $pythonExe @argsList
