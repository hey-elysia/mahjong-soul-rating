[CmdletBinding()]
param([string]$Python = 'python')

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$tracked = @(git -C $project -c core.quotePath=false ls-files '*.ps1')
if ($LASTEXITCODE -ne 0 -or !$tracked) { throw 'Could not list tracked PowerShell scripts.' }
foreach ($file in $tracked) {
    $tokens = $null
    $parseErrors = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile(
        (Join-Path $project $file), [ref]$tokens, [ref]$parseErrors)
    if ($parseErrors) { throw "Invalid PowerShell in ${file}: $parseErrors" }
}
Write-Host "Parsed $($tracked.Count) PowerShell scripts."
& (Join-Path $project 'tests/Test-Installer.ps1')

$check = Join-Path $PSScriptRoot 'check_repository.py'
& $Python -I -B -X utf8 $check
if ($LASTEXITCODE -ne 0) { throw 'Repository screening failed.' }
& $Python -I -B -X utf8 (Join-Path $project 'tests/run_offline.py')
if ($LASTEXITCODE -ne 0) { throw 'Offline tests failed.' }

$work = Join-Path $project "build/check-$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory -Path $work -Force | Out-Null
$badOnnx = Join-Path $work 'fixture.onnx'
[IO.File]::WriteAllText($badOnnx, 'Synthetic content with an invalid checksum')
try {
    & (Join-Path $PSScriptRoot 'Build.ps1') -OnnxPath $badOnnx
    throw 'Build accepted an invalid ONNX checksum.'
} catch {
    if ($_.Exception.Message -ne 'The local VoidShine DirectML graph does not match the locked artifact.') {
        throw
    }
}
Write-Host 'Build rejected an invalid ONNX checksum.'

$windows = Join-Path $work 'windows.zip'
$skill = Join-Path $work 'skill.zip'
& (Join-Path $PSScriptRoot 'Build.ps1') -Archive $windows -SkillArchive $skill | Out-Null
& $Python -I -B -X utf8 $check $windows $skill
if ($LASTEXITCODE -ne 0) { throw 'ZIP layout verification failed.' }
