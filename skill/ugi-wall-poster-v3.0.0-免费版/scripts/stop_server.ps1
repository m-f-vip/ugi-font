param([switch]$Quiet)

$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot

# 端口：优先读 config.json 的 api.port，失败回落到 8766
$port = 8766
try {
    $cfg = Get-Content (Join-Path $root 'config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($cfg.api.port) { $port = [int]$cfg.api.port }
} catch { }

$killed = @()

# 1) 按命令行匹配：python 进程 + ugi 路径 + server.py
Get-CimInstance Win32_Process | Where-Object {
    $_.Name -like 'python*' -and $_.CommandLine -like '*ugi*' -and $_.CommandLine -like '*server.py*'
} | ForEach-Object {
    $procId = $_.ProcessId
    $cmd = $_.CommandLine
    Stop-Process -Id $procId -Force
    $killed += [pscustomobject]@{ Id = $procId; Info = $cmd }
}

Start-Sleep -Milliseconds 500

# 2) 兜底：谁还占着这个端口就结束谁
$lines = netstat -ano | Select-String -Pattern (':' + $port + '\s+\S+\s+LISTENING')
$pids = @()
foreach ($l in $lines) {
    $parts = @(($l.Line -split '\s+') | Where-Object { $_ -ne '' })
    if ($parts.Count -ge 5) { $pids += $parts[-1] }
}
foreach ($p in ($pids | Sort-Object -Unique)) {
    if ($p -and $p -ne '0') {
        Stop-Process -Id ([int]$p) -Force
        $killed += [pscustomobject]@{ Id = [int]$p; Info = ('占用端口 ' + $port) }
    }
}

if (-not $Quiet) {
    if ($killed.Count -eq 0) {
        Write-Host '  没有发现运行中的 UGI-Font 服务'
    } else {
        foreach ($k in $killed) {
            $info = [string]$k.Info
            if ($info.Length -gt 96) { $info = $info.Substring(0, 96) + '...' }
            Write-Host ('  已结束 PID ' + $k.Id + '  ' + $info)
        }
    }
    $still = netstat -ano | Select-String -Pattern (':' + $port + '\s+\S+\s+LISTENING')
    if ($still) {
        Write-Host ('  [警告] 端口 ' + $port + ' 仍被占用，请用任务管理器结束 python.exe')
    } else {
        Write-Host ('  端口 ' + $port + ' 已释放')
    }
}

exit 0
