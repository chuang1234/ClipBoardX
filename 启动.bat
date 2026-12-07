@echo off
chcp 65001 >nul
cd /d "%~dp0"
start "" pythonw.exe "app.py"
if errorlevel 1 (
  echo 未找到 pythonw.exe，请先安装 Python 3.10+ 并加入 PATH
  pause
)
