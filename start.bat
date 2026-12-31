@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在启动 Unseen 视频剪辑工作台 (by 未见宇宙之前)...
echo 浏览器打开: http://127.0.0.1:8788
start "" "http://127.0.0.1:8788"
python server.py
pause
