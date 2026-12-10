# DocBrain 端到端接口冒烟（本机 SQLite + inline 任务模式）
# 用法：在 backend 目录执行
#   pwsh -File scripts/api_smoke.ps1
# 前置：uv run alembic upgrade head（脚本会自动执行）

param(
    [string]$BaseUrl = "http://127.0.0.1:8011"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root

$env:DATABASE_URL = "sqlite+aiosqlite:///./tmp_smoke_$($PID).db"
$env:TASK_MODE = "inline"
$env:OCR_ENGINE = "paddle"
$env:LOCAL_STORAGE_DIR = "./tmp_smoke_storage_$($PID)"
$env:S3_ENDPOINT = ""
$env:ENCRYPT_FILES = "true"
$env:API_RATE_LIMIT_PER_MINUTE = "10000"

uv run python scripts/make_samples.py | Out-Null
uv run alembic upgrade head | Out-Null

$proc = Start-Process -FilePath ".venv\Scripts\python.exe" `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--port", "8011" `
    -PassThru -WindowStyle Hidden

function Wait-Api {
    for ($i = 0; $i -lt 60; $i++) {
        try { Invoke-RestMethod "$BaseUrl/health" | Out-Null; return } catch { Start-Sleep -Milliseconds 500 }
    }
    throw "API 未在预期时间内启动"
}

function New-User {
    $email = "smoke_$([guid]::NewGuid().ToString('N').Substring(0,8))@example.com"
    $body = @{ email = $email; password = "SmokeTest123"; nickname = "冒烟测试" } | ConvertTo-Json
    Invoke-RestMethod "$BaseUrl/api/v1/auth/register" -Method Post -ContentType "application/json" -Body $body
}

function AuthHeaders($token) { @{ Authorization = "Bearer $token" } }

function Wait-Doc($id, $headers) {
    for ($i = 0; $i -lt 120; $i++) {
        $doc = Invoke-RestMethod "$BaseUrl/api/v1/documents/$id" -Headers $headers
        if ($doc.status -in @("done", "failed")) { return $doc }
        Start-Sleep -Milliseconds 700
    }
    throw "文档处理超时"
}

try {
    Wait-Api
    $session = New-User
    $headers = AuthHeaders $session.access_token
    Write-Host "1) 注册成功：" $session.user.email "role=" $session.user.role

    # 2. 上传合同 Word
    $docx = Get-Item "samples/contract_template.docx"
    $form = @{ files = $docx; auto_process = "true"; priority = "5" }
    $upload = Invoke-RestMethod "$BaseUrl/api/v1/documents/upload-batch" -Method Post -Headers $headers -Form $form
    $doc = Wait-Doc $upload.items[0].document_id $headers
    Write-Host "2) 合同解析：status=$($doc.status) pages=$($doc.page_count) class=$($doc.doc_class) entities=$($doc.entities.Count) cost=$($doc.meta.cost.total_cost)"
    Write-Host "   摘要：" $doc.meta.summary

    # 3. 上传扫描件（触发真实 OCR）
    $png = Get-Item "samples/scan_invoice.png"
    $upload2 = Invoke-RestMethod "$BaseUrl/api/v1/documents/upload-batch" -Method Post -Headers $headers -Form @{ files = $png; auto_process = "true" }
    $scan = Wait-Doc $upload2.items[0].document_id $headers
    Write-Host "3) 扫描件 OCR：engine=$($scan.meta.ocr_engine) conf=$($scan.meta.ocr_confidence) text_len=$($scan.ocr_text.Length)"

    # 4. 模板预览
    $tform = @{ name = "冒烟合同模板"; type = "word"; description = "端到端验证"; file = Get-Item "samples/contract_template.docx" }
    $tpl = Invoke-RestMethod "$BaseUrl/api/v1/templates" -Method Post -Headers $headers -Form $tform
    Write-Host "4) 模板创建：$($tpl.name) 变量=$($tpl.variables.name -join ',')"
    $preview = Invoke-WebRequest "$BaseUrl/api/v1/templates/$($tpl.id)/preview" -Method Post -Headers $headers
    Write-Host "   Word 预览渲染字节数：" $preview.RawContentLength

    # 5. 基于模板生成
    $genBody = @{ data = @{ company = "重庆某某集团有限公司"; date = "2026-11-28" }; document_id = $doc.id } | ConvertTo-Json
    $gen = Invoke-RestMethod "$BaseUrl/api/v1/templates/$($tpl.id)/generate" -Method Post -Headers $headers -ContentType "application/json" -Body $genBody
    for ($i = 0; $i -lt 60; $i++) {
        $task = Invoke-RestMethod "$BaseUrl/api/v1/tasks/$($gen.task_id)" -Headers $headers
        if ($task.status -in @("success", "failed")) { break }
        Start-Sleep -Milliseconds 500
    }
    Write-Host "5) 生成任务：status=$($task.status) result=$($task.result_file_path)"

    # 6. 工作流运行
    $wfBody = @{ name = "冒烟工作流"; description = "解析→抽取"; steps = @(
        @{ id = "s1"; type = "parse"; name = "解析"; config = @{} },
        @{ id = "s2"; type = "extract"; name = "抽取"; config = @{} }
    ) } | ConvertTo-Json -Depth 5
    $wf = Invoke-RestMethod "$BaseUrl/api/v1/workflows" -Method Post -Headers $headers -ContentType "application/json" -Body $wfBody
    $run = Invoke-RestMethod "$BaseUrl/api/v1/workflows/$($wf.id)/run" -Method Post -Headers $headers -ContentType "application/json" -Body (@{ document_id = $scan.id; priority = 5 } | ConvertTo-Json)
    for ($i = 0; $i -lt 60; $i++) {
        $detail = Invoke-RestMethod "$BaseUrl/api/v1/workflows/runs/$($run.run_id)" -Headers $headers
        if ($detail.status -in @("success", "failed")) { break }
        Start-Sleep -Milliseconds 500
    }
    Write-Host "6) 工作流运行：status=$($detail.status) steps=$($detail.steps_state.status -join ',')"

    # 7. 用量与后台统计
    $usage = Invoke-RestMethod "$BaseUrl/api/v1/usage/me" -Headers $headers
    $stats = Invoke-RestMethod "$BaseUrl/api/v1/admin/stats" -Headers $headers
    Write-Host "7) 用量：pages=$($usage.page_count) cost=$($usage.cost) quota=$($usage.quota_pages)；平台：docs=$($stats.documents) tasks=$($stats.tasks) ocr=$($stats.ocr_engine)"

    Write-Host "SMOKE OK"
}
finally {
    if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
}
