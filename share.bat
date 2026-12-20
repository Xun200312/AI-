@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo =================================================================
echo   AI 跨平台社群行銷貼文生成系統 - 一鍵開啟公開分享連結
echo   訪客無須下載任何程式、無須填寫 API Key，點網址就能直接用！
echo =================================================================
echo.

echo [1/3] 檢查本地 Ollama 服務...
powershell -NoProfile -Command "try { Invoke-WebRequest -Uri 'http://127.0.0.1:11434' -UseBasicParsing -TimeoutSec 2 | Out-Null } catch { $o = \"$env:LOCALAPPDATA\Programs\Ollama\ollama.exe\"; if (Test-Path $o) { Start-Process -FilePath $o -ArgumentList 'serve' -WindowStyle Hidden; Start-Sleep -Seconds 2 } }"

echo [2/3] 檢查網頁後端服務（Port 7860）...
powershell -NoProfile -Command "try { Invoke-WebRequest -Uri 'http://127.0.0.1:7860/api/v1/health' -UseBasicParsing -TimeoutSec 2 | Out-Null } catch { Start-Process -FilePath '.venv\Scripts\python.exe' -ArgumentList '-u','app.py' -WindowStyle Minimized; Start-Sleep -Seconds 4 }"

echo [3/3] 啟動公開 HTTPS 分享通道...
echo       稍候下方會顯示一組公開 https:// 網址：
echo       - 公開 Gradio 版：   https://你的公開網址
echo       - 公開極簡 HTML 版： https://你的公開網址/html
echo       （關閉此視窗即停止公開分享）
echo.
where cloudflared >nul 2>nul
if %errorlevel%==0 (
    cloudflared tunnel --url http://127.0.0.1:7860
) else (
    ssh -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30 -R 80:127.0.0.1:7860 nokey@localhost.run
)
pause
