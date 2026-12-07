$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$samples = @(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine |
    Where-Object { $_.UtilizationPercentage -gt 0 -and $_.Name -match '^pid_(\d+)_(.+_engtype_3D)$' } |
    ForEach-Object {
        if ($_.Name -match '^pid_(\d+)_(.+_engtype_3D)$') {
            @{ pid = [int]$Matches[1]; engine = $Matches[2]; load = [int]$_.UtilizationPercentage }
        }
    })
$processes = @{}
$conditions = @($samples | ForEach-Object { $_.pid } | Sort-Object -Unique |
    ForEach-Object { "ProcessId=$_" })
if ($conditions.Count -gt 0) {
    foreach ($process in (Get-CimInstance Win32_Process -Filter ($conditions -join ' OR '))) {
        $processes[[int]$process.ProcessId] = $process
    }
}
$rows = @($samples | ForEach-Object {
    $process = $processes[$_.pid]
    if ($process) {
        @{ name = $process.Name; path = $process.ExecutablePath; engine = $_.engine; load = $_.load }
    }
})
ConvertTo-Json -InputObject $rows -Compress
