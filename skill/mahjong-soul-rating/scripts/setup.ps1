[CmdletBinding()]
param(
    [switch]$RuntimeOnly,
    [string]$StateRoot = (Join-Path $env:LOCALAPPDATA 'MajsoulRatingSkill'),
    [string]$InstallRoot = (Join-Path ([Environment]::GetFolderPath('UserProfile')) '.agents\skills'),
    [string]$ExistingAppRoot,
    [string]$OutputRoot,
    [switch]$CpuOnly
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($env:OS -ne 'Windows_NT' -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'This package requires an x64 PowerShell process on Windows.'
}

$skillRoot = Split-Path -Parent $PSScriptRoot
$assets = Join-Path $skillRoot 'assets'
$state = [IO.Path]::GetFullPath($StateRoot)
$runtime = Join-Path $state 'runtime'
$downloads = Join-Path $state 'downloads'
$settings = Join-Path $state 'settings.json'
$manifest = Get-Content -Raw -Encoding UTF8 (Join-Path $assets 'runtime.json') | ConvertFrom-Json
$wheels = Get-Content -Raw -Encoding UTF8 (Join-Path $assets 'wheels.json') | ConvertFrom-Json

function Get-Sha256($Path) {
    $file = [IO.File]::OpenRead($Path)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($algorithm.ComputeHash($file))).Replace('-', '') }
    finally { $algorithm.Dispose(); $file.Dispose() }
}

function Test-AssetHash($Path, $Hash) {
    (Test-Path -LiteralPath $Path -PathType Leaf) -and (Get-Sha256 $Path) -eq $Hash
}

function Save-PublicAsset($Url, $Path) {
    for ($attempt = 1; $attempt -le 2; $attempt++) {
        try {
            Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 300 -OutFile $Path
            return
        } catch {
            $response = $_.Exception.PSObject.Properties['Response']
            if ($attempt -eq 2 -or ($response -and $response.Value)) { throw }
            Write-Warning 'The download connection ended early. Retrying once.'
            Start-Sleep -Seconds 2
        }
    }
}

function Get-VerifiedDownload($Item, $LocalPath) {
    $target = Join-Path $downloads $Item.file
    if (Test-AssetHash $target $Item.sha256) { return $target }
    $partial = "$target.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        if ($LocalPath -and (Test-AssetHash $LocalPath $Item.sha256)) {
            Copy-Item -LiteralPath $LocalPath -Destination $partial
        } else {
            Write-Host "Downloading $($Item.file)"
            Save-PublicAsset $Item.url $partial
        }
        if (!(Test-AssetHash $partial $Item.sha256)) { throw "SHA-256 mismatch for $($Item.file)." }
        Move-Item -LiteralPath $partial -Destination $target -Force
        return $target
    } finally {
        if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial -Force }
    }
}

$modelConfig = Join-Path $assets 'model-config.toml'
if (!(Test-AssetHash $modelConfig $manifest.model_config_sha256)) {
    throw 'Model configuration SHA-256 mismatch.'
}

function Test-Portable($Path) {
    foreach ($file in $manifest.components.PSObject.Properties) {
        if (!(Test-AssetHash (Join-Path $Path $file.Name) $file.Value)) { return $false }
    }
    return $true
}

function Expand-VerifiedArchive($Archive, $Destination) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $root = [IO.Path]::GetFullPath($Destination).TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    if ([IO.File]::GetAttributes($Destination) -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Unsafe portable archive destination.'
    }
    $zip = [IO.Compression.ZipFile]::OpenRead($Archive)
    try {
        $seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
        $size = [long]0
        # Validate every member before creating any extracted file. Do not follow ZIP links.
        foreach ($entry in $zip.Entries) {
            $name = $entry.FullName
            if ($name -match '^/|[\\\x00-\x1f<>:"|?*]|//' -or
                ($entry.ExternalAttributes -band 0x400) -or
                (($entry.ExternalAttributes -shr 16) -band 0xF000) -eq 0xA000) {
                throw 'Unsafe portable archive member.'
            }
            if ($name -eq './' -and $entry.Length -eq 0) { continue }
            if ($name.StartsWith('./', [StringComparison]::Ordinal)) { $name = $name.Substring(2) }
            foreach ($part in $name.TrimEnd('/').Split('/')) {
                if (!$part -or $part -match '[. ]$|^(CON|PRN|AUX|NUL|COM[1-9\u00b9\u00b2\u00b3]|LPT[1-9\u00b9\u00b2\u00b3]|CONIN\$|CONOUT\$) *(?:\.|$)') {
                    throw 'Unsafe portable archive member.'
                }
            }
            $size += $entry.Length
            if ($size -gt 2GB) { throw 'Portable archive exceeds the extraction size limit.' }
            $target = [IO.Path]::GetFullPath((Join-Path $root $name.TrimEnd('/')))
            if (!$target.StartsWith($root, [StringComparison]::OrdinalIgnoreCase) -or !$seen.Add($target)) {
                throw 'Unsafe or duplicate portable archive member.'
            }
        }
        foreach ($entry in $zip.Entries) {
            $name = $entry.FullName
            if ($name -eq './') { continue }
            if ($name.StartsWith('./', [StringComparison]::Ordinal)) { $name = $name.Substring(2) }
            $target = Join-Path $root $name
            if ($name.EndsWith('/')) {
                [IO.Directory]::CreateDirectory($target) | Out-Null
            } else {
                [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target)) | Out-Null
                [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target, $false)
            }
        }
    } finally { $zip.Dispose() }
}

function Publish-Directory($Stage, $Destination, $Backup) {
    $destinationRoot = [IO.Path]::GetFullPath($Destination).TrimEnd('\', '/') + '\'
    $outputDirectory = [IO.Path]::GetFullPath($OutputRoot).TrimEnd('\', '/') + '\'
    if ($outputDirectory.StartsWith($destinationRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'The output directory must be outside the directory being replaced.'
    }
    if (Test-Path -LiteralPath $Destination) {
        if ([IO.File]::GetAttributes($Destination) -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Refusing to replace a directory that is a link or junction.'
        }
        if (!$Backup) { $Backup = "$Destination.previous-$([guid]::NewGuid().ToString('N'))" }
        [IO.Directory]::Move($Destination, $Backup)
    }
    try { [IO.Directory]::Move($Stage, $Destination) }
    catch {
        if ($Backup -and (Test-Path -LiteralPath $Backup)) { [IO.Directory]::Move($Backup, $Destination) }
        throw
    }
}

function Initialize-Packages($Set, $Destination) {
    $lockHash = Get-Sha256 (Join-Path $assets 'wheels.json')
    $stamp = Join-Path $Destination '.wheel-lock'
    if ((Test-Path -LiteralPath $stamp) -and (Get-Content -Raw -LiteralPath $stamp).Trim() -eq $lockHash) { return }
    $paths = @(foreach ($item in $Set) { Get-VerifiedDownload $item })
    $staged = "$Destination.stage-$([guid]::NewGuid().ToString('N'))"
    & $python -I -B -m pip --isolated --disable-pip-version-check install --no-index --no-deps --no-compile --target $staged @paths | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'Installing the verified wheel set failed.' }
    Set-Content -LiteralPath (Join-Path $staged '.wheel-lock') -Value $lockHash -Encoding ASCII
    Publish-Directory $staged $Destination
}

New-Item -ItemType Directory -Path $state,$runtime,$downloads -Force | Out-Null
$guard = $null
try {
    try {
        $guard = [IO.File]::Open((Join-Path $state 'setup.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    } catch [IO.IOException] {
        throw 'Another Majsoul Rating installation is running. Wait for it to finish and retry.'
    }

    $saved = $null
    if (Test-Path -LiteralPath $settings) {
        try {
            $settingsText = Get-Content -Raw -Encoding UTF8 -LiteralPath $settings
            if (!$settingsText -or !$settingsText.TrimStart().StartsWith('{')) { throw 'Expected settings object.' }
            $saved = $settingsText | ConvertFrom-Json
            if ($saved -isnot [PSCustomObject]) { throw 'Expected settings object.' }
            foreach ($key in 'existing_app_root','output_root') {
                $value = $saved.$key
                if ($null -ne $value -and ($value -isnot [string] -or
                    ($value -and (![IO.Path]::IsPathRooted($value) -or $value -match '^[A-Za-z]:[^\\/]|^[\\/][^\\/]')))) {
                    throw 'Expected an absolute path.'
                }
            }
        } catch {
            throw 'Invalid settings.json. Expected an object with absolute existing_app_root and output_root paths.'
        }
    }
    if (!$PSBoundParameters.ContainsKey('ExistingAppRoot') -and $saved) { $ExistingAppRoot = $saved.existing_app_root }
    if (!$PSBoundParameters.ContainsKey('OutputRoot') -and $saved) { $OutputRoot = $saved.output_root }
    if ($ExistingAppRoot) { $ExistingAppRoot = [IO.Path]::GetFullPath($ExistingAppRoot) }
    if (!$OutputRoot) {
        $OutputRoot = if ($ExistingAppRoot) { Join-Path $ExistingAppRoot 'rating_out' } else { Join-Path $state 'rating_out' }
    }
    $OutputRoot = [IO.Path]::GetFullPath($OutputRoot)

    $existingRuntime = if ($ExistingAppRoot) { Join-Path $ExistingAppRoot '.local-mortal' }
    $existingPortable = if ($existingRuntime) { Join-Path $existingRuntime 'portable' }
    $existingWeights = if ($existingRuntime) { Join-Path $existingRuntime $manifest.weights.file }
    if ($existingPortable -and (Test-Portable $existingPortable) -and (Test-AssetHash $existingWeights $manifest.weights.sha256) -and
        (Test-AssetHash (Join-Path $existingRuntime 'model-config.toml') $manifest.model_config_sha256)) {
        $runtime = $existingRuntime
        $portable = $existingPortable
        Write-Host 'Reusing the verified existing Mortal runtime.'
    } else {
        $portable = Join-Path $runtime 'portable'
        if (!(Test-Portable $portable)) {
            $archive = Get-VerifiedDownload $manifest.portable $(if ($existingRuntime) { Join-Path $existingRuntime 'portable.zip' })
            $staged = "$portable.stage-$([guid]::NewGuid().ToString('N'))"
            New-Item -ItemType Directory -Path $staged | Out-Null
            Expand-VerifiedArchive $archive $staged
            if (!(Test-Portable $staged)) { throw 'The portable runtime failed extraction or verification.' }
            Publish-Directory $staged $portable
        }
        $weights = Join-Path $runtime $manifest.weights.file
        if (!(Test-AssetHash $weights $manifest.weights.sha256)) {
            $source = Get-VerifiedDownload $manifest.weights $existingWeights
            $staged = "$weights.tmp"
            Copy-Item -LiteralPath $source -Destination $staged -Force
            Move-Item -LiteralPath $staged -Destination $weights -Force
        }
        Copy-Item -LiteralPath $modelConfig -Destination (Join-Path $runtime 'model-config.toml') -Force
    }

    $python = Join-Path $portable 'runtime\python.exe'
    $pythonw = Join-Path $portable 'runtime\pythonw.exe'
    $reportPackages = Join-Path $state 'report-packages'
    Initialize-Packages $wheels.report $reportPackages
    $coreCheck = "import sys; sys.path.insert(0, sys.argv[1]); import tkinter, matplotlib, openpyxl, aiohttp, torch, libriichi; from zoneinfo import ZoneInfo; ZoneInfo('Asia/Shanghai'); assert sys.version_info[:2] == (3, 12)"
    & $python -I -B -X utf8 -c $coreCheck $reportPackages | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'Runtime or report dependency self-check failed.' }

    $directmlPackages = ''
    $onnx = ''
    if (!$CpuOnly) {
        $onnx = Join-Path $runtime $manifest.directml_model.file
        if (!(Test-AssetHash $onnx $manifest.directml_model.sha256)) {
            $onnx = Join-Path $assets $manifest.directml_model.file
        }
        if (Test-AssetHash $onnx $manifest.directml_model.sha256) {
            $probe = 'import sys; sys.path.insert(0, sys.argv[1]) if sys.argv[1] else None; sys.path.insert(0, sys.argv[2]); from mortal_engine import DirectMLEngine; e=DirectMLEngine(sys.argv[3], None); np=e.np; out=e.react_batch([np.zeros((1012, 34), dtype=np.float32)], [np.ones(46, dtype=bool)], None); assert len(out[1][0]) == 46 and np.isfinite(out[1]).all()'
            try {
                if (!$existingPortable -or $portable -ne $existingPortable) {
                    $directmlPackages = Join-Path $state 'directml-packages'
                    Initialize-Packages $wheels.directml $directmlPackages
                }
                # Pass an explicit sentinel so Windows PowerShell also preserves this argument.
                $probePackages = if ($directmlPackages) { $directmlPackages } else { Join-Path $portable 'runtime\Lib\site-packages' }
                $probeLog = Join-Path $state 'directml-check.txt'
                $oldPreference = $ErrorActionPreference
                try {
                    $ErrorActionPreference = 'Continue'
                    & $python -I -B -X utf8 -c $probe $probePackages (Join-Path $assets 'app') $onnx *> $probeLog
                    $probeExit = $LASTEXITCODE
                } finally { $ErrorActionPreference = $oldPreference }
                if ($probeExit -ne 0) { throw 'DirectML inference self-check failed.' }
                Write-Host 'DirectML inference self-check passed.'
            } catch {
                Write-Warning 'DirectML is unavailable on this installation. VoidShine will run on CPU.'
                $directmlPackages = ''
                $onnx = ''
            }
        } else { $onnx = '' }
    }

    if (!$RuntimeOnly) {
        $installDirectory = [IO.Path]::GetFullPath($InstallRoot)
        $backupRoot = Join-Path (Split-Path -Parent $installDirectory) '.skill-backups'
        $destination = Join-Path $installDirectory 'mahjong-soul-rating'
        if ($destination -ne $skillRoot) {
            New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force | Out-Null
            $stageRoot = Join-Path (Split-Path -Parent $installDirectory) '.skill-staging'
            New-Item -ItemType Directory -Path $stageRoot -Force | Out-Null
            $staged = Join-Path $stageRoot "mahjong-soul-rating-$([guid]::NewGuid().ToString('N'))"
            New-Item -ItemType Directory -Path $staged | Out-Null
            foreach ($item in 'SKILL.md','agents','assets','references','scripts') {
                Copy-Item -LiteralPath (Join-Path $skillRoot $item) -Destination $staged -Recurse
            }
            $backup = $null
            if (Test-Path -LiteralPath $destination) {
                New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
                $backup = Join-Path $backupRoot "mahjong-soul-rating-$([guid]::NewGuid().ToString('N'))"
            }
            Publish-Directory $staged $destination $backup
        }
        $legacy = Join-Path $installDirectory 'majsoul-rating'
        $legacyManifest = Join-Path $legacy 'SKILL.md'
        if ($legacy -ne $skillRoot -and (Test-Path -LiteralPath $legacyManifest -PathType Leaf) -and
            ((Get-Content -Raw -Encoding UTF8 -LiteralPath $legacyManifest) -match '(?m)^name: majsoul-rating\s*$')) {
            $legacy = (Resolve-Path -LiteralPath $legacy).Path
            if ((Split-Path -Parent $legacy) -ne (Resolve-Path -LiteralPath $installDirectory).Path) {
                throw 'Unexpected legacy skill location.'
            }
            New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
            [IO.Directory]::Move($legacy, (Join-Path $backupRoot "majsoul-rating-$([guid]::NewGuid().ToString('N'))"))
        }
        Write-Host "Skill installed at $destination"
    }
    $config = [ordered]@{ existing_app_root = $ExistingAppRoot; output_root = $OutputRoot }
    $configStage = "$settings.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        $config | ConvertTo-Json | Set-Content -LiteralPath $configStage -Encoding UTF8
        Move-Item -LiteralPath $configStage -Destination $settings -Force
    } finally {
        if (Test-Path -LiteralPath $configStage) { Remove-Item -LiteralPath $configStage -Force }
    }
    [pscustomobject]@{
        Runtime = $runtime; Python = $python; Pythonw = $pythonw; ReportPackages = $reportPackages
        DirectmlPackages = $directmlPackages; Onnx = $onnx; State = $state; OutputRoot = $OutputRoot
    }
} finally {
    if ($guard) { $guard.Dispose() }
}
