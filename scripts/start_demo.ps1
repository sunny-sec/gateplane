# GatePlane 一键启动脚本（Windows PowerShell）
# 同步拉起 8900 主控服务（含已构建的 React 企业控制台）与 8901 独立协议级仿真上游
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Error "未检测到虚拟环境，请先在项目根目录执行 python -m venv .venv 并安装依赖。"
}

Write-Host "正在启动 GatePlane 主服务 (http://127.0.0.1:8900) 与仿真上游 (http://127.0.0.1:8901)..." -ForegroundColor Cyan
Set-Location $ProjectRoot
& $VenvPython -m gateplane --with-sim
