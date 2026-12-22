<#
.SYNOPSIS
  Makes the reference DLLs a mod compiles against, from your own copy of the game.

.DESCRIPTION
  1. Takes the game's code (libil2cpp.so + global-metadata.dat) out of your APK.
  2. Cpp2IL turns it into dummy DLLs: every class and method name, without the code.   -> <Out>\dummy
  3. Il2CppInterop turns those into the DLLs a BepInEx plugin compiles against.         -> <Out>\interop
  4. Downloads H3VR2Lib.dll from the mods' public release and checks it.                -> <Out>\mods
  With -Readable it also writes C# files with every class, field and method signature.  -> <Out>\readable-cs

  Everything in <Out> except mods is made from the game: it is for you only. Don't share or commit it.
  The tools are downloaded once from their own releases and checked against the SHA-256 sums below.

.EXAMPLE
  .\scripts\generate-refs.ps1
  Uses the store copy of the game that H3Loader kept when it installed.
.EXAMPLE
  .\scripts\generate-refs.ps1 -Apk C:\games\base.apk -Readable
#>
[CmdletBinding()]
param(
    [string]$Apk = "",
    [string]$Out = "",
    [string]$Tools = "",
    [switch]$Readable
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$Root = Split-Path -Parent $PSScriptRoot
if (-not $Out) { $Out = Join-Path $Root "refs" }
$Out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Out)
if (-not $Tools) { $Tools = Join-Path $Out "tools" }
$Tools = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Tools)
$UnityVersion = (Get-Content (Join-Path $Root "h3loader\games.json") -Raw | ConvertFrom-Json).versions[-1].unity
$UnityShort = $UnityVersion -replace '[abfp]\d+$', ''
$ModRelease = "https://github.com/STALKERLOVESONG/FootlongMods-releases/releases/latest/download"

function Get-Checked($url, $dest, $sha256) {
    if (-not (Test-Path $dest) -or (Get-FileHash $dest -Algorithm SHA256).Hash -ne $sha256) {
        New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
        Write-Host "Downloading $url"
        Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing
        $got = (Get-FileHash $dest -Algorithm SHA256).Hash
        if ($got -ne $sha256) { Remove-Item $dest; throw "$url is not the expected file (SHA-256 $got)." }
    }
}
function New-EmptyDir($path) {
    if (Test-Path $path) { Remove-Item -Recurse -Force $path }
    New-Item -ItemType Directory -Force $path | Out-Null
}
function Invoke-Tool($exe, $toolArgs, $log) {
    # The tools print thousands of lines; they go to a log.
    $p = Start-Process -FilePath $exe -ArgumentList $toolArgs -NoNewWindow -Wait -PassThru `
        -RedirectStandardOutput $log -RedirectStandardError "$log.err"
    if ($p.ExitCode -ne 0) {
        Get-Content $log, "$log.err" -Tail 15 | Write-Host
        throw "$(Split-Path -Leaf $exe) failed with exit code $($p.ExitCode). Full log: $log"
    }
}

if (-not $Apk) {
    $data = if ($env:H3LOADER_DATA) { $env:H3LOADER_DATA } else { Join-Path $env:LOCALAPPDATA "H3Loader" }
    $kept = Get-ChildItem (Join-Path $data "store\*.apk") -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -Last 1
    if (-not $kept) { throw "Pass -Apk <the game's base.apk>. H3Loader keeps one in $data\store after it has installed." }
    $Apk = $kept.FullName
}
$Apk = (Resolve-Path $Apk).ProviderPath

Write-Host "==> The game's code, from $Apk"
$native = Join-Path $Out "native"
New-Item -ItemType Directory -Force $native | Out-Null
$so = Join-Path $native "libil2cpp.so"
$meta = Join-Path $native "global-metadata.dat"
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::OpenRead($Apk)
try {
    foreach ($pair in @(@("lib/arm64-v8a/libil2cpp.so", $so), @("assets/bin/Data/Managed/Metadata/global-metadata.dat", $meta))) {
        $entry = $zip.GetEntry($pair[0])
        if (-not $entry) { throw "$($pair[0]) isn't in $Apk. Is it the game's base.apk?" }
        [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $pair[1], $true)
    }
} finally { $zip.Dispose() }

$cpp2il = Join-Path $Tools "Cpp2IL.exe"
Get-Checked "https://github.com/SamboyCoding/Cpp2IL/releases/download/2022.1.0-pre-release.21/Cpp2IL-2022.1.0-pre-release.21-Windows.exe" `
    $cpp2il "663fb432433b4371fd1ee0ebc321a8fff2a9aac5ac4230c843f9e03ddee4e04c"
$cliZip = Join-Path $Tools "Il2CppInterop.CLI.zip"
Get-Checked "https://github.com/BepInEx/Il2CppInterop/releases/download/v1.5.3/Il2CppInterop.CLI.1.5.3.zip" `
    $cliZip "2600db9d9f14eed2ea389c2ccab1e50bf3be22d11a6f11693aa723ef305a6595"
$unityZip = Join-Path $Tools "unity-$UnityShort.zip"
Get-Checked "https://unity.bepinex.dev/libraries/$UnityShort.zip" `
    $unityZip "36e8a99d22ed2d24661954a987b5bfde27a08614a802e8425d52d38f28f049a4"
$cliDir = Join-Path $Tools "interop-cli"; New-EmptyDir $cliDir; Expand-Archive -Force $cliZip $cliDir
$unityDir = Join-Path $Tools "unity"; New-EmptyDir $unityDir; Expand-Archive -Force $unityZip $unityDir

$common = "--force-binary-path `"$so`" --force-metadata-path `"$meta`" --force-unity-version $UnityVersion"
Write-Host "==> Dummy DLLs (Cpp2IL)"
$dummy = Join-Path $Out "dummy"; New-EmptyDir $dummy
Invoke-Tool $cpp2il "$common --output-as dummydll --use-processor attributeinjector --output-to `"$dummy`"" (Join-Path $Out "cpp2il.log")

Write-Host "==> Reference DLLs (Il2CppInterop)"
$interop = Join-Path $Out "interop"; New-EmptyDir $interop
$cli = Get-ChildItem $cliDir -Recurse -Include "Il2CppInterop.CLI.exe", "Il2CppInterop.CLI.dll" | Sort-Object Extension -Descending | Select-Object -First 1
$genArgs = "generate --input `"$dummy`" --output `"$interop`" --unity `"$unityDir`""
if ($cli.Extension -eq ".exe") { Invoke-Tool $cli.FullName $genArgs (Join-Path $Out "interop.log") }
else { Invoke-Tool "dotnet" "`"$($cli.FullName)`" $genArgs" (Join-Path $Out "interop.log") }
if (-not (Test-Path (Join-Path $interop "Footlong.dll"))) { throw "No Footlong.dll came out. See $Out\interop.log" }

Write-Host "==> H3VR2Lib.dll from the mods' release"
$listing = Join-Path $Out "mods\manifest.json"
New-Item -ItemType Directory -Force (Split-Path $listing) | Out-Null
Invoke-WebRequest -Uri "$ModRelease/manifest.json" -OutFile $listing -UseBasicParsing
$mods = [IO.File]::ReadAllText($listing) | ConvertFrom-Json
$lib = $mods.files | Where-Object { $_.name -eq "H3VR2Lib.dll" }
if (-not $lib) { throw "The mods' release has no H3VR2Lib.dll." }
Get-Checked "$ModRelease/H3VR2Lib.dll" (Join-Path $Out "mods\H3VR2Lib.dll") $lib.sha256

if ($Readable) {
    Write-Host "==> Readable C# signatures (Cpp2IL; 15,000 files, can take several minutes)"
    $cs = Join-Path $Out "readable-cs"; New-EmptyDir $cs
    Invoke-Tool $cpp2il "$common --output-as diffable-cs --output-to `"$cs`"" (Join-Path $Out "readable.log")
}

Write-Host ""
Write-Host "Done: $((Get-ChildItem $interop -Filter *.dll).Count) reference DLLs in $interop, H3VR2Lib $($mods.version) in $Out\mods."
Write-Host "Open $dummy\Footlong.dll in ILSpy to look for classes and methods to change."
Write-Host "Don't share or commit anything in ${Out}: it is made from the game."
