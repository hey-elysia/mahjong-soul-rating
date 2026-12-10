[CmdletBinding()]
param(
    [ValidateSet('jade','gold','throne')][string]$Room = 'jade',
    [ValidateRange(1,2147483647)][int]$Games = 50,
    [ValidateRange(1,2147483647)][int]$ExpectUid,
    [string]$ResumeFolder,
    [string[]]$ReplayPath,
    [switch]$AuthorizedBridge,
    [switch]$LaunchOnly,
    [switch]$CpuOnly,
    [string]$StateRoot = (Join-Path $env:LOCALAPPDATA 'MajsoulRatingSkill')
)

$ErrorActionPreference = 'Stop'
if (($ReplayPath -or $AuthorizedBridge) -and !$ResumeFolder) { throw 'Specify -ResumeFolder for offline import or authorized batch fetching.' }
if ($ReplayPath -and $AuthorizedBridge) { throw 'Select either offline import or authorized batch fetching.' }
if ($ResumeFolder) {
    $ResumeFolder = (Resolve-Path -LiteralPath $ResumeFolder).Path
    if (!(Test-Path -LiteralPath (Join-Path $ResumeFolder 'results.json') -PathType Leaf)) { throw 'The resume folder has no results.json.' }
}

$environment = & (Join-Path $PSScriptRoot 'setup.ps1') -RuntimeOnly -StateRoot $StateRoot -CpuOnly:$CpuOnly
$app = Join-Path (Split-Path -Parent $PSScriptRoot) 'assets\app'
$statusFolder = Join-Path $environment.State 'runs'
New-Item -ItemType Directory -Path $statusFolder -Force | Out-Null
$statusFile = Join-Path $statusFolder "$([guid]::NewGuid().ToString('N')).json"
$arguments = @('-I', '-B', '-X', 'utf8', (Join-Path $app 'launcher.pyw'), '--official-status', $statusFile,
               '--room', $Room, '--games', "$Games")
if ($ExpectUid) { $arguments += @('--expect-uid', "$ExpectUid") }
if ($ResumeFolder) { $arguments += @('--resume-folder', $ResumeFolder) }
foreach ($replay in $ReplayPath) {
    $path = (Resolve-Path -LiteralPath $replay).Path
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw 'Each -ReplayPath must be a Tenhou 6 JSON file.' }
    $arguments += @('--replay-path', $path)
}
if ($AuthorizedBridge) { $arguments += '--authorized-bridge' }

# Windows argument quoting. Every value here is an option, a number, or a file path.
$commandLine = ($arguments | ForEach-Object { '"' + ($_ -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"' }) -join ' '
$variables = @{
    MAJSOUL_RATING_RUNTIME = $environment.Runtime
    MAJSOUL_RATING_OUTPUTS = $environment.OutputRoot
    MAJSOUL_RATING_REPORT_PACKAGES = $environment.ReportPackages
    MAJSOUL_RATING_DIRECTML_PACKAGES = $environment.DirectmlPackages
    MAJSOUL_RATING_ONNX = $(if ($environment.Onnx) { $environment.Onnx } else { 'disabled' })
    RATING_MORTAL_DEVICE = $(if ($CpuOnly -or !$environment.Onnx) { 'cpu' } else { $env:RATING_MORTAL_DEVICE })
}
$previous = @{}
try {
    foreach ($name in $variables.Keys) {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $variables[$name], 'Process')
    }
    $gui = Start-Process -FilePath $environment.Pythonw -ArgumentList $commandLine -WorkingDirectory $app -WindowStyle Normal -PassThru
} finally {
    foreach ($name in $previous.Keys) { [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process') }
}

Write-Output "StatusFile=$statusFile"
Write-Output "ProcessId=$($gui.Id)"
if ($LaunchOnly) { return }

$last = $null
do {
    if (Test-Path -LiteralPath $statusFile) {
        try { $snapshot = Get-Content -Raw -Encoding UTF8 -LiteralPath $statusFile | ConvertFrom-Json } catch { $snapshot = $null }
        if ($snapshot -and $snapshot.finished) {
            $snapshot | ConvertTo-Json -Depth 8
            exit $snapshot.exit_code
        }
        if ($snapshot -and $snapshot.stage -ne $last) {
            $last = $snapshot.stage
            Write-Output $last
        }
    }
    $gui.Refresh()
    if ($gui.HasExited) { break }
    Start-Sleep -Seconds 2
} while ($true)
throw "Rating window exited before recording a result. Status path: $statusFile"
