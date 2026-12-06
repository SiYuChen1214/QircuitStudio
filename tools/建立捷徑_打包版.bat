@echo off
rem Creates the desktop shortcut "Qircuit Studio (exe)" that points to QircuitStudio.exe.
rem Kept ASCII-only on purpose: cmd can cut non-ASCII lines in half depending on the
rem console code page, which broke an earlier version of this file.
rem
rem Two places this file is used:
rem   1. The project tools\ folder: looks for ..\dist\QircuitStudio\QircuitStudio.exe
rem   2. Copied next to the exe on another PC (as the desktop-shortcut helper): looks for the exe beside it.
rem The name differs from the one made by the other helper ("Qircuit Studio"), so they never overwrite each other.
setlocal
set "EXE="
if exist "%~dp0QircuitStudio.exe" set "EXE=%~dp0QircuitStudio.exe"
if not defined EXE if exist "%~dp0..\dist\QircuitStudio\QircuitStudio.exe" set "EXE=%~dp0..\dist\QircuitStudio\QircuitStudio.exe"
if not defined EXE goto :missing
for %%I in ("%EXE%") do set "EXE=%%~fI"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$exe = $env:EXE; $lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Qircuit Studio (exe).lnk'; $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk); $s.TargetPath = $exe; $s.WorkingDirectory = Split-Path $exe; $s.Description = 'Qircuit Studio'; $s.Save(); Write-Host ('Shortcut created: ' + $lnk)"
if errorlevel 1 goto :failed
timeout /t 3 >nul
exit /b 0

:missing
echo QircuitStudio.exe not found. Run tools\build_exe.py first, or put this file inside the QircuitStudio folder.
pause
exit /b 1

:failed
echo Creating the shortcut failed.
pause
exit /b 1
