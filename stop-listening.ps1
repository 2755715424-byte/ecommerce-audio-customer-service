$ErrorActionPreference = 'Stop'
$runtimeRoot = Join-Path $PSScriptRoot '.runtime'
if (-not (Test-Path -LiteralPath $runtimeRoot)) { return }
foreach ($file in Get-ChildItem -LiteralPath $runtimeRoot -Filter '*.json') {
    $record = Get-Content -LiteralPath $file.FullName -Raw | ConvertFrom-Json
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($record.pid)" -ErrorAction SilentlyContinue
    if ($process -and $process.ExecutablePath -eq $record.executable -and ($process.CommandLine -like '*atguigu.main*' -or $process.CommandLine -like '*ecommerce_service.main*' -or $process.CommandLine -like '*vite/bin/vite.js*')) {
        Stop-Process -Id $record.pid
        Write-Output "$($record.name) 已停止"
    }
}
