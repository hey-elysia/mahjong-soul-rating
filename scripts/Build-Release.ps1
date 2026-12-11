[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Destination,
    [string]$OnnxPath
)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$version = (Get-Content -Raw -LiteralPath (Join-Path $project 'VERSION')).Trim()
$target = [IO.Path]::GetFullPath($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination))
if (Test-Path -LiteralPath $target) { throw 'Candidate destination already exists; choose a new directory.' }
[IO.Directory]::CreateDirectory($target) | Out-Null
$windows = Join-Path $target "mahjong-soul-rating-$version-windows-x64.zip"
$skill = Join-Path $target "mahjong-soul-rating-$version-skill.zip"
& (Join-Path $PSScriptRoot 'Build.ps1') -OnnxPath $OnnxPath -Archive $windows -SkillArchive $skill | Out-Null
$artifacts = @(foreach ($file in $windows,$skill) {
    [ordered]@{ file = [IO.Path]::GetFileName($file); bytes = (Get-Item -LiteralPath $file).Length
        sha256 = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() }
})
$checksums = @($artifacts | ForEach-Object { "$($_.sha256)  $($_.file)" }) -join "`n"
[IO.File]::WriteAllText((Join-Path $target 'SHA256SUMS.txt'), $checksums + "`n", [Text.UTF8Encoding]::new($false))
$manifestHashes = @{}
$zip = [IO.Compression.ZipFile]::OpenRead($windows)
try {
    foreach ($name in 'runtime.json','wheels.json') {
        $stream = $zip.GetEntry("mahjong-soul-rating/assets/$name").Open()
        $algorithm = [Security.Cryptography.SHA256]::Create()
        try { $manifestHashes[$name] = ([BitConverter]::ToString($algorithm.ComputeHash($stream))).Replace('-', '').ToLowerInvariant() }
        finally { $algorithm.Dispose(); $stream.Dispose() }
    }
} finally { $zip.Dispose() }
$record = [ordered]@{
    version = $version; status = 'local-candidate-not-approved-for-distribution'
    powershell = $PSVersionTable.PSVersion.ToString(); platform = [Environment]::OSVersion.VersionString
    includes_onnx = [bool]$OnnxPath; artifacts = $artifacts
    runtime_manifest_sha256 = $manifestHashes['runtime.json']
    wheel_manifest_sha256 = $manifestHashes['wheels.json']
}
[IO.File]::WriteAllText((Join-Path $target 'BUILD.json'), ($record | ConvertTo-Json -Depth 5) + "`n", [Text.UTF8Encoding]::new($false))
Write-Output "Local candidate built: $target"
