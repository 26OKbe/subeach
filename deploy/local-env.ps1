# Dot-source this file before local installs, builds, or training.
$faqProjectRoot = Split-Path -Parent $PSScriptRoot
$faqCacheRoot = Join-Path $faqProjectRoot 'work\cache'
$faqTempRoot = Join-Path $faqProjectRoot 'work\tmp'
New-Item -ItemType Directory -Force -Path $faqCacheRoot,$faqTempRoot | Out-Null
$env:HF_HOME = Join-Path $faqCacheRoot 'huggingface'
$env:TORCH_HOME = Join-Path $faqCacheRoot 'torch'
$env:PIP_CACHE_DIR = Join-Path $faqCacheRoot 'pip'
$env:npm_config_cache = Join-Path $faqCacheRoot 'npm'
$env:TEMP = $faqTempRoot
$env:TMP = $faqTempRoot
$env:MAVEN_OPTS = '-Xmx768m -Dmaven.repo.local="' + (Join-Path $faqCacheRoot 'maven') + '" -Djava.io.tmpdir="' + $faqTempRoot + '"'
