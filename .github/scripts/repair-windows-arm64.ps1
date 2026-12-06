param(
    [Parameter(Mandatory)][string]$Wheel,
    [Parameter(Mandatory)][string]$Destination
)

$ErrorActionPreference = 'Stop'
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$vcomp = & $vswhere -products '*' -find 'VC\Redist\MSVC\*\arm64\Microsoft.VC*.OpenMP\vcomp140.dll' |
    ForEach-Object { Get-Item -LiteralPath $_ } |
    Sort-Object { $_.VersionInfo.FileVersionRaw } -Descending |
    Select-Object -First 1
if (-not $vcomp) {
    throw 'ARM64 vcomp140.dll was not found in the Visual Studio redistributables.'
}

Write-Host "Using ARM64 OpenMP runtime: $($vcomp.FullName)"
delvewheel repair --add-path $vcomp.DirectoryName -w $Destination -v $Wheel
exit $LASTEXITCODE
