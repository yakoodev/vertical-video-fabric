# Starts the VVF host Browser Profiles Daemon if not already listening on 127.0.0.1:8099.
$ErrorActionPreference = 'SilentlyContinue'

$repo = 'C:\Users\Yakoo\source\repos\vertical-video-fabric'
$py = Join-Path $repo '.venv\Scripts\python.exe'
$script = Join-Path $repo 'tools\browser_profiles_daemon.py'
$runtimeDir = 'D:\vvf-data\runtime'
$logOut = Join-Path $runtimeDir 'browser_daemon.log'
$logErr = Join-Path $runtimeDir 'browser_daemon.err.log'

if (-not (Test-Path $runtimeDir)) {
    New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
}

# Skip if port 8099 is already open
try {
    $tcp = New-Object System.Net.Sockets.TcpClient
    $iar = $tcp.BeginConnect('127.0.0.1', 8099, $null, $null)
    if ($iar.AsyncWaitHandle.WaitOne(400, $false) -and $tcp.Connected) {
        $tcp.Close()
        exit 0
    }
    $tcp.Close()
} catch {}

if (-not (Test-Path $py)) { exit 1 }
if (-not (Test-Path $script)) { exit 1 }

Start-Process -FilePath $py `
    -ArgumentList @('-u', $script) `
    -WorkingDirectory $repo `
    -WindowStyle Hidden `
    -RedirectStandardOutput $logOut `
    -RedirectStandardError $logErr
