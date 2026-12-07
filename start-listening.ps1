param([switch]$Install)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$runtimeRoot = Join-Path $projectRoot '.runtime'
New-Item -ItemType Directory -Path $runtimeRoot -Force | Out-Null
$nodeExecutable = (Get-Item -LiteralPath (Get-Command node.exe).Source).FullName
$npmExecutable = (Get-Item -LiteralPath (Get-Command npm.cmd).Source).FullName
$services = @(
    @{ Name='business'; Folder='ecommerce-service'; Port=8001; Kind='python'; Args=@('-X','utf8','-m','uvicorn','ecommerce_service.main:app','--host','127.0.0.1','--port','8001') },
    @{ Name='ai'; Folder='ai-service'; Port=8002; Kind='python'; Args=@('-X','utf8','-m','atguigu.main') },
    @{ Name='conversation'; Folder='customer-service'; Port=8000; Kind='python'; Args=@('-X','utf8','-m','atguigu.main') },
    @{ Name='user'; Folder='frontend/user-frontend'; Port=5173; Kind='node'; Args=@('node_modules/vite/bin/vite.js','--host','127.0.0.1') },
    @{ Name='admin'; Folder='frontend/admin-frontend'; Port=5174; Kind='node'; Args=@('node_modules/vite/bin/vite.js','--host','127.0.0.1') }
)
foreach ($service in $services) {
    $serviceRoot = Join-Path $projectRoot $service.Folder
    Push-Location $serviceRoot
    try {
        if ($service.Kind -eq 'python') {
            if ($Install -or -not (Test-Path '.venv/Scripts/python.exe')) {
                if ($service.Name -eq 'ai') { uv sync --extra test } else { uv sync }
                if ($LASTEXITCODE -ne 0) { throw "依赖安装失败：$($service.Name)" }
            }
            $executable = Join-Path $serviceRoot '.venv/Scripts/python.exe'
        } else {
            if ($Install -or -not (Test-Path 'node_modules/vite/bin/vite.js')) {
                & $npmExecutable install --no-audit --no-fund
                if ($LASTEXITCODE -ne 0) { throw "依赖安装失败：$($service.Name)" }
            }
            $executable = $nodeExecutable
        }
        $connection = Get-NetTCPConnection -LocalPort $service.Port -State Listen -ErrorAction SilentlyContinue
        if ($connection) { throw "端口 $($service.Port) 已占用，请先停止旧项目。" }
        $process = Start-Process -FilePath $executable -ArgumentList $service.Args -WorkingDirectory $serviceRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtimeRoot "$($service.Name).out.log") -RedirectStandardError (Join-Path $runtimeRoot "$($service.Name).err.log")
        @{ pid=$process.Id; name=$service.Name; executable=$executable; root=$serviceRoot } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $runtimeRoot "$($service.Name).json") -Encoding utf8
        $ready = $false
        for ($attempt=0; $attempt -lt 45; $attempt++) {
            Start-Sleep -Milliseconds 500
            $process.Refresh()
            if ($process.HasExited) { throw "服务退出：$($service.Name)，请查看 .runtime 日志。" }
            try { $null = Invoke-WebRequest -Uri "http://127.0.0.1:$($service.Port)/$(if ($service.Kind -eq 'python') { 'health' })" -TimeoutSec 2; $ready=$true; break } catch {}
        }
        if (-not $ready) { throw "服务启动超时：$($service.Name)" }
        Write-Output "$($service.Name) 已启动，端口 $($service.Port)"
    } finally { Pop-Location }
}
Push-Location (Join-Path $projectRoot 'ai-service')
try { & '.venv/Scripts/python.exe' -X utf8 seed_listening_knowledge.py } finally { Pop-Location }
Write-Output '用户端 http://127.0.0.1:5173/chat'
Write-Output '人工与管理端 http://127.0.0.1:5174/'
