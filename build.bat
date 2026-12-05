@echo off
chcp 65001 >nul
setlocal

REM ============================================================
REM  Сборка LiquidGlassWidget.exe (PyInstaller, один файл)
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
  --name="LiquidGlassWidget" ^
  --icon "assets\app.ico" ^
  --add-data "assets;assets" ^
  --hidden-import wmi ^
  --hidden-import pythoncom ^
  --hidden-import win32com.client ^
  main.py

if errorlevel 1 (
  echo.
  echo Сборка не удалась. Проверьте вывод PyInstaller выше.
  exit /b 1
)

echo.
echo Готово: dist\LiquidGlassWidget.exe
echo Автозапуск: dist\LiquidGlassWidget.exe --install-autostart
echo Отключить:  dist\LiquidGlassWidget.exe --remove-autostart
endlocal
