[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$setup = Join-Path (Split-Path -Parent $PSScriptRoot) 'skill/mahjong-soul-rating/scripts/setup.ps1'
$tokens = $null
$errors = $null
$tree = [Management.Automation.Language.Parser]::ParseFile($setup, [ref]$tokens, [ref]$errors)
if ($errors) { throw 'Invalid installer syntax.' }
$function = $tree.Find({ param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Expand-VerifiedArchive'
}, $true)
if (!$function) { throw 'Archive validation function missing.' }
# Load only this pure helper, without running installer initialization or downloading assets.
. ([scriptblock]::Create($function.Extent.Text))
$work = Join-Path ([IO.Path]::GetTempPath()) "rating-archive-test-$([guid]::NewGuid().ToString('N'))"
[IO.Directory]::CreateDirectory($work) | Out-Null
$cases = @(
    @{ Names = @('../escape.txt'); Reject = $true },
    @{ Names = @('/absolute.txt'); Reject = $true },
    @{ Names = @('C:/absolute.txt'); Reject = $true },
    @{ Names = @('file:stream'); Reject = $true },
    @{ Names = @('folder/../../escape.txt'); Reject = $true },
    @{ Names = @('same.txt','SAME.txt'); Reject = $true },
    @{ Names = @('link'); Reject = $true; Link = $true },
    @{ Names = @('nested space/ok.txt'); Reject = $false },
    @{ Names = @('./nested portable/ok.txt'); Reject = $false }
)
foreach ($index in 0..($cases.Count - 1)) {
    $case = $cases[$index]
    $archive = Join-Path $work "$index.zip"
    $destination = Join-Path $work "out-$index"
    [IO.Directory]::CreateDirectory($destination) | Out-Null
    $zip = [IO.Compression.ZipFile]::Open($archive, 'Create')
    try {
        foreach ($name in $case.Names) {
            $entry = $zip.CreateEntry($name)
            if ($case.Link) { $entry.ExternalAttributes = -1577058304 }
            $stream = [IO.StreamWriter]::new($entry.Open())
            try { $stream.Write('fixture') } finally { $stream.Dispose() }
        }
    } finally { $zip.Dispose() }
    $rejected = $false
    try { Expand-VerifiedArchive $archive $destination }
    catch {
        if ($_.Exception.Message -notlike 'Unsafe*portable archive member.') { throw }
        $rejected = $true
    }
    if ($rejected -ne $case.Reject) { throw "Unexpected extraction result for case $index" }
    if ($rejected -and @(Get-ChildItem -LiteralPath $destination -Recurse -File).Count) {
        throw 'Validation failed after extracting a file.'
    }
    if (!$rejected -and [IO.File]::ReadAllText((Join-Path $destination $case.Names[0])) -ne 'fixture') {
        throw 'Valid ZIP did not extract correctly.'
    }
}
if (Test-Path -LiteralPath (Join-Path $work 'escape.txt')) { throw 'Archive escaped its destination.' }
Write-Host "Installer archive boundary tests passed: $($cases.Count)."
