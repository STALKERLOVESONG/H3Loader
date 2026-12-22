<#
.SYNOPSIS
  Builds H3Loader's two native libraries (libmain.so, libfusion.so) and puts the finished loader in <Out>\loader.
.DESCRIPTION
  <Out>\loader\lib\*.so             goes into the patched APK
  <Out>\loader\BepInEx-arm64.zip    unpacked on the headset
  <Out>\loader\dotnet-arm64.zip     unpacked on the headset
  Needs the Android NDK r27 or newer and CMake 3.22 or newer. The NDK is found through -Ndk, then
  ANDROID_NDK_HOME, then the newest one under %LOCALAPPDATA%\Android\Sdk\ndk.
.EXAMPLE
  .\scripts\build-loader.ps1
  .\scripts\build-loader.ps1 -Out D:\h3loader-out -Ndk D:\android-ndk-r27c
#>
param(
    [string]$Ndk = "",
    [string]$Out = "",
    [switch]$Clean
)
# Windows PowerShell 5.1 turns a native tool's stderr (cmake warnings) into errors under "Stop",
# so native steps are checked through $LASTEXITCODE instead.
$ErrorActionPreference = "Continue"
$PSDefaultParameterValues['*:ErrorAction'] = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $Out) { $Out = Join-Path $root "out" }
New-Item -ItemType Directory -Force $Out | Out-Null
$Out = (Resolve-Path $Out).Path

if (-not $Ndk) { $Ndk = $env:ANDROID_NDK_HOME }
if (-not $Ndk) {
    $ndkRoot = Join-Path $env:LOCALAPPDATA "Android\Sdk\ndk"
    if (Test-Path $ndkRoot) {
        $Ndk = Get-ChildItem $ndkRoot -Directory | Sort-Object Name | Select-Object -Last 1 -ExpandProperty FullName
    }
}
if (-not $Ndk -or -not (Test-Path "$Ndk\build\cmake\android.toolchain.cmake")) {
    throw "Android NDK not found. Get r27c from https://developer.android.com/ndk/downloads and pass -Ndk <folder>."
}
$make = Join-Path $Ndk "prebuilt\windows-x86_64\bin\make.exe"
$native = Join-Path $root "native"
$build = Join-Path $Out "native-build"
if ($Clean -and (Test-Path $build)) { Remove-Item -Recurse -Force $build }

cmake -S $native -B $build -G "Unix Makefiles" `
    "-DCMAKE_MAKE_PROGRAM=$make" `
    "-DCMAKE_TOOLCHAIN_FILE=$Ndk\build\cmake\android.toolchain.cmake" `
    -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-29 -DANDROID_STL=c++_static `
    -DCMAKE_BUILD_TYPE=Release
if ($LASTEXITCODE -ne 0) { throw "cmake configure failed" }
cmake --build $build -j 8
if ($LASTEXITCODE -ne 0) { throw "native build failed" }

$loader = Join-Path $Out "loader"
$lib = Join-Path $loader "lib"
if (Test-Path $loader) { Remove-Item -Recurse -Force $loader }
New-Item -ItemType Directory -Force $lib | Out-Null
Copy-Item "$native\prebuilt\arm64-v8a\*.so" $lib
Copy-Item "$build\main\libmain.so", "$build\fusion\libfusion.so" $lib
Copy-Item "$root\payload\*.zip" $loader

# A release build must not carry the builder's folder names (they show up in debug info and __FILE__).
foreach ($name in "libmain.so", "libfusion.so") {
    $text = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes("$lib\$name"))
    if ($text -match "[A-Za-z]:[\\/]Users[\\/]") { throw "$name contains a path from this PC" }
}
Write-Host "`nLoader ready: $loader" -ForegroundColor Green
Get-ChildItem $lib | ForEach-Object { "  {0,-52} {1,10:N0} bytes" -f $_.Name, $_.Length }
