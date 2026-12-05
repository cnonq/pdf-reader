$ErrorActionPreference = "Stop"

$base = "J:\备份\文档\AI\项目7"
$ico  = Join-Path $base "pdfviewer\app.ico"
$bat  = Join-Path $base "启动阅读器.bat"
$progId = "CuckooPDF.Document"

if (-not (Test-Path $ico)) { Write-Output "图标不存在: $ico"; exit 1 }
if (-not (Test-Path $bat)) { Write-Output "启动器不存在: $bat"; exit 1 }

# 1) 注册正式 ProgID（图标 + 打开命令 + 友好名）
New-Item -Path "HKCU:\Software\Classes\$progId" -Force | Out-Null
Set-ItemProperty -Path "HKCU:\Software\Classes\$progId" -Name "(default)" -Value "PDF 文档"

New-Item -Path "HKCU:\Software\Classes\$progId\DefaultIcon" -Force | Out-Null
Set-ItemProperty -Path "HKCU:\Software\Classes\$progId\DefaultIcon" -Name "(default)" -Value ("{0},0" -f $ico)

New-Item -Path "HKCU:\Software\Classes\$progId\shell\open\command" -Force | Out-Null
Set-ItemProperty -Path "HKCU:\Software\Classes\$progId\shell\open\command" -Name "(default)" -Value ('"{0}" "%1"' -f $bat)

New-Item -Path "HKCU:\Software\Classes\$progId\FriendlyTypeName" -Force | Out-Null
Set-ItemProperty -Path "HKCU:\Software\Classes\$progId" -Name "FriendlyTypeName" -Value "PDF 文档"

# 2) 让 .pdf 指向该 ProgID
New-Item -Path "HKCU:\Software\Classes\.pdf" -Force | Out-Null
Set-ItemProperty -Path "HKCU:\Software\Classes\.pdf" -Name "(default)" -Value $progId

# 3) 给旧的 Applications ProgID 也补上图标（“打开方式”列表里显示）
$appKey = "HKCU:\Software\Classes\Applications\启动阅读器.bat"
New-Item -Path "$appKey\DefaultIcon" -Force | Out-Null
Set-ItemProperty -Path "$appKey\DefaultIcon" -Name "(default)" -Value ("{0},0" -f $ico)
New-Item -Path "$appKey\shell\open\command" -Force | Out-Null
Set-ItemProperty -Path "$appKey\shell\open\command" -Name "(default)" -Value ('"{0}" "%1"' -f $bat)

# 4) 删除 UserChoice，使上面的 .pdf 默认值生效
$uc = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice"
if (Test-Path $uc) {
    Remove-Item -Path $uc -Force -Recurse -ErrorAction SilentlyContinue
    Write-Output "已清除 UserChoice"
}

# 5) 注册到默认程序列表（可选，便于“打开方式”显示）
New-Item -Path "HKCU:\Software\RegisteredApplications" -Force | Out-Null
New-Item -Path "HKCU:\Software\CuckooPDF\Capabilities" -Force | Out-Null
Set-ItemProperty -Path "HKCU:\Software\CuckooPDF\Capabilities" -Name "ApplicationName" -Value "PDF 阅读器"
Set-ItemProperty -Path "HKCU:\Software\CuckooPDF\Capabilities" -Name "ApplicationDescription" -Value "轻量 PDF 阅读器"
New-Item -Path "HKCU:\Software\CuckooPDF\Capabilities\FileAssociations" -Force | Out-Null
Set-ItemProperty -Path "HKCU:\Software\CuckooPDF\Capabilities\FileAssociations" -Name ".pdf" -Value $progId
Set-ItemProperty -Path "HKCU:\Software\RegisteredApplications" -Name "CuckooPDF" -Value "Software\CuckooPDF\Capabilities"

Write-Output "注册完成"
