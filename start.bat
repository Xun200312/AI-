@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 檢查本地 Ollama 服務...
powershell -NoProfile -Command "try { Invoke-WebRequest -Uri 'http://127.0.0.1:11434' -UseBasicParsing -TimeoutSec 2 | Out-Null } catch { $o = \"$env:LOCALAPPDATA\Programs\Ollama\ollama.exe\"; if (Test-Path $o) { Start-Process -FilePath $o -ArgumentList 'serve' -WindowStyle Hidden; Start-Sleep -Seconds 2 } }"
echo 正在啟動 AI 跨平台社群行銷貼文自動生成系統...
echo - 獨立 HTML 介面：http://127.0.0.1:7860/html （或直接雙擊 index.html）
echo - Gradio 介面：   http://127.0.0.1:7860
".venv\Scripts\python.exe" -u app.py
pause
