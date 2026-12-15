@echo off
chcp 65001 >nul
cd /d "%~dp0.."
if not exist ".venv\Scripts\pythonw.exe" (
    echo 找不到虛擬環境 .venv。
    echo 請在這個資料夾執行：python -m venv .venv
    echo 然後執行：.venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "main.py"
