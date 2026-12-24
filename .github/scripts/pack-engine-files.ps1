# Puts what a vodka.exe built here must have beside it into engine-out. Run from the repository root after
# the build; every engine job of build-engine.yml uses it.
$ErrorActionPreference = 'Stop'
# The compiled replacement shaders that belong to this source, chosen as scripts/build-release.ps1
# chooses them (the loader reads them from beside vodka.exe, so they must match it). Also the
# licence files the official zip carries.
$retiredText = (Get-Content -Raw crates/larp-gpu/src/retired_shaders.rs) -replace '(?m)//.*$', ''
$retired = [regex]::Matches($retiredText, '"([0-9a-f]{16}\.(?:compute|pixel|vertex|mesh))"') | ForEach-Object { $_.Groups[1].Value }
New-Item -ItemType Directory engine-out/shader-replace/nvidia-od | Out-Null
$names = @{}
foreach ($src in Get-ChildItem shaders/replace -File | Where-Object Extension -In '.hlsl','.views','.interface','.cbvs','.srvs','.tsrvs','.tuavs') {
  $stem = [IO.Path]::GetFileNameWithoutExtension($src.Name).ToLowerInvariant()
  if ($retired -contains $stem) { continue }
  $name = if ($src.Extension -eq '.hlsl') { [IO.Path]::ChangeExtension($src.Name, '.dxil') } else { $src.Name }
  $names[$name] = $true
}
$names["nvidia-od/191ecaed66eea3b1.compute.dxil"] = $true
foreach ($name in $names.Keys) {
  $from = Join-Path "target/shader-replace" $name
  if (-not (Test-Path $from)) { throw "missing compiled shader output $name" }
  Copy-Item $from (Join-Path "engine-out/shader-replace" $name)
}
# The same fingerprint the official launcher pins (name, NUL, file SHA-256, names in ordinal order).
$sorted = [string[]]@($names.Keys); [Array]::Sort($sorted, [StringComparer]::Ordinal)
$hasher = [Security.Cryptography.IncrementalHash]::CreateHash([Security.Cryptography.HashAlgorithmName]::SHA256)
foreach ($name in $sorted) {
  $hasher.AppendData([Text.Encoding]::UTF8.GetBytes($name)); $hasher.AppendData([byte[]]@(0))
  $hasher.AppendData([Security.Cryptography.SHA256]::HashData([IO.File]::ReadAllBytes((Join-Path "engine-out/shader-replace" $name))))
}
$pack = ([BitConverter]::ToString($hasher.GetHashAndReset()) -replace '-', '').ToLowerInvariant()
$pin = [regex]::Match((Get-Content -Raw launcher/src-tauri/src/pcsetup.rs), 'SHADER_PACK_SHA256:\s*&str\s*=\s*"([0-9a-f]{64})"').Groups[1].Value
"shader files: $($names.Count); pack $pack; the official launcher pins $pin; same: $($pack -eq $pin)" | Tee-Object engine-out/SHADERS.txt
New-Item -ItemType Directory engine-out/licenses | Out-Null
Copy-Item crates/larp-overlay/assets/OFL.txt engine-out/licenses/Archivo-OFL.txt
Copy-Item crates/larp-gpu/d3d12ma/LICENSE.txt engine-out/licenses/D3D12MA-LICENSE.txt
Copy-Item crates/larp-gpu/d3d12ma/NOTICES.txt engine-out/licenses/D3D12MA-NOTICES.txt
Copy-Item crates/larp-gpu/src/nis/LICENSE.txt engine-out/licenses/NIS-LICENSE.txt
Copy-Item crates/larp-ultrawide/CREDITS.txt engine-out/licenses/VI-Ultrawide-CREDITS.txt
