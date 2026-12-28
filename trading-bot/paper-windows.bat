@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist .env (
  copy .env.example .env >nul
  echo Fill in your Toss keys, save, close Notepad, then run this file again.
  notepad .env
  goto end
)
py -3 -m bot run --loop
:end
pause
