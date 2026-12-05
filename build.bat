@echo off
chcp 65001 >nul
setlocal

REM ============================================================
REM  Сборка LiquidWidgets.exe (PyInstaller, один файл)
REM  Требуется Python 3.10+ и доступ в интернет для зависимостей.
REM ============================================================

cd /d "%~dp0"

python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller

REM --noconsole  : без консольного окна
REM --onefile    : один .exe
REM --add-data   : assets попадут в sys._MEIPASS (см. resource_path в main.py)
pyinstaller ^
  --noconfirm ^
  --clean ^
  --noconsole ^
  --onefile ^
  --name="LiquidWidgets" ^
  --icon "assets\app.ico" ^
  --add-data "assets;assets" ^
  --add-data "widgets;widgets" ^
  --hidden-import wmi ^
  --hidden-import pythoncom ^
  --hidden-import win32com.client ^
  --hidden-import win32gui ^
  --hidden-import win32ui ^
  --hidden-import win32process ^
  --hidden-import openpyxl ^
  --hidden-import speech_recognition ^
  --hidden-import sounddevice ^
  --hidden-import numpy ^
  --collect-all sounddevice ^
  main.py

if errorlevel 1 (
  echo.
  echo Сборка не удалась. Проверьте вывод PyInstaller выше.
  exit /b 1
)

echo.
echo Готово: dist\LiquidWidgets.exe
echo Автозапуск: dist\LiquidWidgets.exe --install-autostart
echo Отключить:  dist\LiquidWidgets.exe --remove-autostart
endlocal
