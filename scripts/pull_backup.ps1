<#
Copy the newest daily backup off the server, onto this PC.

The server keeps seven daily snapshots, but they sit on the same disk as the live database,
so a lost server would take them all with it. Run this daily (Task Scheduler) to keep a copy
somewhere else. It only reads from the server and never changes anything there.

  powershell -ExecutionPolicy Bypass -File scripts\pull_backup.ps1
  powershell -ExecutionPolicy Bypass -File scripts\pull_backup.ps1 -Dest D:\eucstats-backups -Keep 14

The copies hold rider data: keep -Dest outside any git repository.
#>
param(
    [string]$Dest = "D:\eucstats-backups",
    [int]$Keep = 14,
    [string]$HostName = $(if ($env:EUCSTATS_HOST) { $env:EUCSTATS_HOST } else { "root@64.227.89.199" }),
    [string]$Key = "$env:USERPROFILE\.ssh\eucstats_droplet"
)
$ErrorActionPreference = "Stop"
$ssh = "$env:WINDIR\System32\OpenSSH\ssh.exe"
$scp = "$env:WINDIR\System32\OpenSSH\scp.exe"
$opts = @("-i", $Key, "-o", "BatchMode=yes", "-o", "ConnectTimeout=20")
$remoteDir = "/opt/eucstats/data/datasets"

New-Item -ItemType Directory -Force $Dest | Out-Null
$log = Join-Path $Dest "pull_backup.log"
function Say($m) { $l = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m; Write-Output $l; Add-Content $log $l }

try {
    # newest scheduled snapshot, with its size, in one round trip
    $line = & $ssh @opts $HostName "cd $remoteDir && ls -t auto-*.sqlite | head -1 | xargs stat -c '%n %s'"
    if (-not $line) { throw "no auto-*.sqlite snapshot on the server" }
    $name, $size = $line.Trim() -split " "
    $target = Join-Path $Dest $name

    if ((Test-Path $target) -and ((Get-Item $target).Length -eq [int64]$size)) {
        Say "already have $name"
    } else {
        & $scp @opts "${HostName}:$remoteDir/$name" "$target.part"
        if ($LASTEXITCODE -ne 0) { throw "scp failed ($LASTEXITCODE)" }
        $got = (Get-Item "$target.part").Length
        if ($got -ne [int64]$size) { Remove-Item "$target.part"; throw "size mismatch: got $got, expected $size" }
        Move-Item -Force "$target.part" $target
        Say ("copied {0} ({1:N1} MB)" -f $name, ($got / 1MB))
    }

    # keep the newest $Keep scheduled copies; hand-made ones (other names) are never touched
    $old = Get-ChildItem $Dest -Filter "auto-*.sqlite" | Sort-Object Name -Descending | Select-Object -Skip $Keep
    foreach ($f in $old) { Remove-Item $f.FullName; Say "removed old $($f.Name)" }
} catch {
    Say "FAILED: $($_.Exception.Message)"
    exit 1
}
