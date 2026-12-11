[CmdletBinding()]
param(
    [string]$OnnxPath,
    [string]$Archive,
    [string]$SkillArchive
)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$name = 'mahjong-soul-rating'
$template = Join-Path $project "skill/$name"
$version = (Get-Content -Raw -LiteralPath (Join-Path $project 'VERSION')).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$') { throw 'Invalid project version.' }

$files = [ordered]@{}
foreach ($file in @('SKILL.md','agents/openai.yaml','references/workflow.md','scripts/setup.ps1','scripts/run.ps1',
    'assets/runtime.json','assets/wheels.json','assets/model-config.toml','assets/model-LICENSE.txt')) {
    $files["$name/$file"] = Join-Path $template $file
}
foreach ($file in @('launcher.pyw','mahjong_rating.py','mortal_engine.cmd','mortal_engine.py','mortal_game_fetch.py',
    'rating_catalog.py','rating_chart.py','rating_export.py','rating_local.py','rating_metadata.py',
    'rating_paths.py','rating_report.py','rating_review.py','rating_sources.py','rating_stats.py','rating_workflow.py')) {
    $files["$name/assets/app/$file"] = Join-Path $project "app/$file"
}
$files["$name/assets/VERSION"] = Join-Path $project 'VERSION'
foreach ($file in @('README.md','README.en.md','SECURITY.md','CONTRIBUTING.md','THIRD_PARTY_NOTICES.md','docs/installation.md','docs/usage.md',
    'docs/metrics.md','docs/privacy.md','docs/troubleshooting.md','docs/source-provenance.md',
    'docs/development.md','docs/release.md','docs/images/sample-report.png')) {
    $files["$name/assets/documentation/$file"] = Join-Path $project $file
}

$manifest = Get-Content -Raw -Encoding UTF8 -LiteralPath $files["$name/assets/runtime.json"] | ConvertFrom-Json
if ($OnnxPath) {
    $onnx = (Resolve-Path -LiteralPath $OnnxPath).Path
    if ((Get-FileHash -LiteralPath $onnx -Algorithm SHA256).Hash -ne $manifest.directml_model.sha256) {
        throw 'The local VoidShine DirectML graph does not match the locked artifact.'
    }
    $files["$name/assets/$($manifest.directml_model.file)"] = $onnx
}
$installer = Join-Path $project 'installer/Install.cmd'
foreach ($file in @($files.Values) + $installer) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing build input: $file" }
}

$stage = Join-Path $project "build/$version-$([guid]::NewGuid().ToString('N'))"
foreach ($member in $files.Keys) {
    $destination = Join-Path $stage $member
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
    if ([IO.Path]::GetExtension($destination) -in @('.png', '.onnx')) {
        Copy-Item -LiteralPath $files[$member] -Destination $destination
    } else {
        $text = [IO.File]::ReadAllText($files[$member]).Replace("`r`n", "`n").Replace("`r", "`n")
        if ([IO.Path]::GetExtension($destination) -in @('.ps1', '.cmd', '.bat')) {
            $text = $text.Replace("`n", "`r`n")
        }
        [IO.File]::WriteAllText($destination, $text, [Text.UTF8Encoding]::new($false))
    }
}
$installerText = [IO.File]::ReadAllText($installer).Replace("`r`n", "`n").Replace("`r", "`n").Replace("`n", "`r`n")
[IO.File]::WriteAllText((Join-Path $stage 'Install.cmd'), $installerText, [Text.UTF8Encoding]::new($false))

function Write-Package($Path, $Members) {
    $target = [IO.Path]::GetFullPath($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path))
    if (Test-Path -LiteralPath $target) { throw "Archive already exists: $target" }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
    $temp = "$target.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        $zip = [IO.Compression.ZipFile]::Open($temp, 'Create')
        try {
            foreach ($member in $Members) {
                $entry = $zip.CreateEntry($member, 'Optimal')
                $entry.LastWriteTime = [DateTimeOffset]::new(2000, 1, 1, 0, 0, 0, [TimeSpan]::Zero)
                $inputStream = [IO.File]::OpenRead((Join-Path $stage $member))
                try {
                    $entryStream = $entry.Open()
                    try { $inputStream.CopyTo($entryStream) } finally { $entryStream.Dispose() }
                } finally { $inputStream.Dispose() }
            }
        } finally { $zip.Dispose() }
        [IO.File]::Move($temp, $target)
        Get-Item -LiteralPath $target
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force }
    }
}

if ($Archive -or $SkillArchive) {
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if ($Archive) { Write-Package $Archive (@('Install.cmd') + @($files.Keys)) }
    if ($SkillArchive) { Write-Package $SkillArchive @($files.Keys) }
}
Get-Item -LiteralPath $stage
