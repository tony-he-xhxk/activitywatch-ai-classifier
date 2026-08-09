# ActivityWatch AI 分类器 - 计划任务安装脚本
# 以管理员身份运行此脚本以创建每天 14:00 和 22:00 的定时任务

$TaskName = "ActivityWatch AI Classifier"
$ScriptPath = "C:\Users\16849\WorkBuddy\2026-08-06-20-32-25\activitywatch-ai-classifier\run_classifier.bat"
$WorkDir = "C:\Users\16849\WorkBuddy\2026-08-06-20-32-25\activitywatch-ai-classifier"

Write-Host "=== ActivityWatch AI 分类器 - 计划任务安装 ===" -ForegroundColor Cyan
Write-Host ""

# 检查是否以管理员权限运行
$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole] "Administrator")
if (-not $isAdmin) {
    Write-Host "⚠️  需要管理员权限来创建计划任务。" -ForegroundColor Yellow
    Write-Host "   请以管理员身份重新运行此脚本。" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "按任意键退出..."
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
    exit 1
}

# 检查脚本是否存在
if (-not (Test-Path $ScriptPath)) {
    Write-Host "❌ 找不到分类脚本: $ScriptPath" -ForegroundColor Red
    exit 1
}

# 删除旧任务（如果存在）
$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "🗑️  删除旧任务..." -ForegroundColor Yellow
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

# 创建任务操作
$Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$ScriptPath`"" -WorkingDirectory $WorkDir

# 创建触发器：每天 14:00
$Trigger1 = New-ScheduledTaskTrigger -Daily -At "14:00"

# 创建触发器：每天 22:00
$Trigger2 = New-ScheduledTaskTrigger -Daily -At "22:00"

# 任务设置
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -MultipleInstances IgnoreNew

# 创建任务（以当前用户身份运行，仅在用户登录时运行）
$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger1, $Trigger2 `
    -Settings $Settings `
    -Principal $Principal `
    -Description "每天 14:00 和 22:00 运行 AI 自动分类 ActivityWatch 的窗口活动数据" `
    -Force

Write-Host ""
Write-Host "✅ 计划任务已创建成功！" -ForegroundColor Green
Write-Host ""
Write-Host "📋 任务详情:" -ForegroundColor Cyan
Write-Host "   名称: $TaskName"
Write-Host "   触发时间: 每天 14:00 和 22:00"
Write-Host "   脚本路径: $ScriptPath"
Write-Host "   日志目录: $WorkDir\logs\"
Write-Host ""
Write-Host "💡 提示:" -ForegroundColor Yellow
Write-Host "   1. 请确保 config.json 中已填写正确的 DeepSeek API Key"
Write-Host "   2. 可以用以下命令测试: python ai_classifier.py --dry-run"
Write-Host "   3. 查看任务: taskschd.msc → 搜索 '$TaskName'"
Write-Host ""
Write-Host "按任意键退出..."
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
