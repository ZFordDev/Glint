<#
    This is the MSIX build script for Glint.
    Unless you're a maintainer of Glint, you probably don't need to run this script directly.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string] $BundleZip,

    [Parameter(Mandatory)]
    [ValidatePattern('^[1-9][0-9]{0,4}\.(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})$')]
    [string] $Version,

    [string] $OutputDirectory
)

$ErrorActionPreference = 'Stop'

if ($Version.Split('.') | Where-Object { [int] $_ -gt 65535 }) {
    throw 'Each MSIX version component must be at most 65535.'
}

$bundlePath = (Get-Item -LiteralPath $BundleZip).FullName
$makeAppx = (Get-Command makeappx.exe -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1).Source
if (-not $makeAppx) {
    $sdkBin = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
    $makeAppx = (Get-ChildItem -Path "$sdkBin\*\x64\makeappx.exe" -File -ErrorAction SilentlyContinue |
        Sort-Object { [version] $_.Directory.Parent.Name } -Descending |
        Select-Object -First 1).FullName
}
if (-not $makeAppx) {
    throw 'MakeAppx.exe was not found. Install the Windows SDK or add MakeAppx.exe to PATH.'
}

if (-not $OutputDirectory) {
    $OutputDirectory = Join-Path (Split-Path -Parent $PSScriptRoot) 'dist-release\store'
}
$outputRoot = (New-Item -ItemType Directory -Path $OutputDirectory -Force).FullName
$staging = New-Item -ItemType Directory -Path (Join-Path $outputRoot "staging-$([guid]::NewGuid().ToString('N'))")
$stagingPath = (Resolve-Path -LiteralPath $staging.FullName).ProviderPath
if ((Split-Path -Parent $stagingPath) -ne $outputRoot) {
    throw "Unexpected staging directory: $stagingPath"
}

try {
    Expand-Archive -LiteralPath $bundlePath -DestinationPath $stagingPath
    $bundle = Join-Path $stagingPath 'Glint'
    $metadata = Get-ChildItem -Path "$bundle\_internal\glint_monitor.egg-info\PKG-INFO",
        "$bundle\_internal\glint_monitor-*.dist-info\METADATA" -File -ErrorAction SilentlyContinue
    $versionLine = '^Version: ' + [regex]::Escape($Version) + '$'
    if (-not $metadata -or -not (Select-String -LiteralPath $metadata.FullName -Pattern $versionLine -Quiet)) {
        throw "Expected a Glint Windows ZIP with application version $Version."
    }

    $exe = [IO.File]::ReadAllBytes((Join-Path $bundle 'Glint.exe'))
    $peOffset = [BitConverter]::ToInt32($exe, 0x3c)
    if ([BitConverter]::ToUInt32($exe, $peOffset) -ne 0x4550 -or
        [BitConverter]::ToUInt16($exe, $peOffset + 4) -ne 0x8664) {
        throw 'Expected an x64 Glint.exe.'
    }

    $resources = Join-Path $PSScriptRoot 'msix'
    $manifest = [xml](Get-Content -LiteralPath (Join-Path $resources 'AppxManifest.template.xml') -Raw)
    $manifest.Package.Identity.SetAttribute('Version', "$Version.0")
    $manifest.Save((Join-Path $bundle 'AppxManifest.xml'))
    Copy-Item -LiteralPath (Join-Path $resources 'Assets') -Destination $bundle -Recurse

    $fileName = "Glint_${Version}.0_x64.msix"
    $temporaryPackage = Join-Path $stagingPath $fileName
    $makeAppxLog = & $makeAppx pack /d $bundle /p $temporaryPackage /no 2>&1
    if ($LASTEXITCODE -ne 0) {
        $makeAppxLog | Select-Object -Last 25 | Out-Host
        throw "MakeAppx pack failed (exit code $LASTEXITCODE)."
    }

    $outputPath = Join-Path $outputRoot $fileName
    if ([IO.File]::Exists($outputPath)) {
        [IO.File]::Replace($temporaryPackage, $outputPath, [NullString]::Value)
    } else {
        [IO.File]::Move($temporaryPackage, $outputPath)
    }
    Write-Output $outputPath
} finally {
    Remove-Item -LiteralPath $stagingPath -Recurse -Force
}
