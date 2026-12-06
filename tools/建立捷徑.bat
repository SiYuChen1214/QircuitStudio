@echo off
chcp 65001 >nul
rem 在桌面建立「Qircuit Studio」捷徑：直接用 pythonw 啟動，不會跳出終端機視窗。
rem 捷徑記的是完整路徑；專案資料夾搬家後，再雙擊這個檔案一次就好。
cd /d "%~dp0.."
if not exist ".venv\Scripts\pythonw.exe" (
    echo 找不到虛擬環境 .venv，請先建立虛擬環境再執行。
    pause
    exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d = (Get-Location).Path; $lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Qircuit Studio.lnk'; $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk); $s.TargetPath = Join-Path $d '.venv\Scripts\pythonw.exe'; $s.Arguments = 'main.py'; $s.WorkingDirectory = $d; $s.Description = 'Qircuit Studio'; $s.IconLocation = (Join-Path $d 'qcs\gui\assets\qircuit.ico'); $s.Save(); Write-Host '已建立捷徑：' $lnk"
if errorlevel 1 (
    echo 建立捷徑失敗。
    pause
    exit /b 1
)
timeout /t 3 >nul
