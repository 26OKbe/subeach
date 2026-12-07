param([ValidateSet('backend','frontend','worker','product-worker','test')][string]$Task = 'backend')
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'local-env.ps1')
$expandedProducts = Join-Path $faqProjectRoot 'data/catalog/expanded-v1/products.demo.jsonl'
$expandedCategories = Join-Path $faqProjectRoot 'data/catalog/expanded-v1/product-categories.json'
$productKnowledge = if ($env:FAQ_PRODUCTS_PATH) {
    $env:FAQ_PRODUCTS_PATH
} elseif ((Test-Path -LiteralPath $expandedProducts) -and (Test-Path -LiteralPath $expandedCategories)) {
    $expandedProducts
} else {
    Join-Path $faqProjectRoot 'data/processed/esci-us-products-v1/products.demo.jsonl'
}
$faqMaven = Join-Path $faqProjectRoot 'work\tools\apache-maven-3.9.11\bin\mvn.cmd'
if ($Task -in @('backend','test') -and -not (Test-Path -LiteralPath $faqMaven)) {
    throw 'Maven 3.9.11 is missing. Install it under work/tools or adapt this local launcher to your Maven executable.'
}
$faqMavenRepository = '-Dmaven.repo.local=' + (Join-Path $faqCacheRoot 'maven')
$faqJavaTemporary = '-Djava.io.tmpdir=' + $faqTempRoot
try {
    if ($Task -eq 'frontend') {
        Push-Location (Join-Path $faqProjectRoot 'frontend')
        if (-not (Test-Path -LiteralPath 'node_modules')) { npm ci; if ($LASTEXITCODE) { throw 'npm ci failed' } }
        npm run dev
    } elseif ($Task -in @('worker','product-worker')) {
        Push-Location $faqProjectRoot
        $faqPython = Join-Path $faqProjectRoot '.venv\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $faqPython)) { throw 'Training environment missing; follow ml/README.md before starting the worker.' }
        if ($Task -eq 'product-worker') {
            & $faqPython -m ml.faq_ml.inference_worker --port 8092 --registry experiments/model-registry-products.json --knowledge $productKnowledge --knowledge-format products-jsonl
        } else {
            $faqRegistry = if (Test-Path -LiteralPath 'experiments/model-registry-faq-expanded.json') { 'experiments/model-registry-faq-expanded.json' } else { 'experiments/model-registry.json' }
            & $faqPython -m ml.faq_ml.inference_worker --port 8091 --registry $faqRegistry
        }
    } else {
        Push-Location (Join-Path $faqProjectRoot 'backend')
        if ($Task -eq 'backend') { $env:FAQ_PRODUCTS_PATH = $productKnowledge }
        if ($Task -eq 'test') { & $faqMaven $faqMavenRepository $faqJavaTemporary verify }
        else { & $faqMaven $faqMavenRepository $faqJavaTemporary spring-boot:run }
    }
    if ($LASTEXITCODE) { throw "Task failed with exit code $LASTEXITCODE" }
} finally { Pop-Location }
