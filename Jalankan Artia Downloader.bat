@echo off
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 artia.pyw & exit /b)
where pythonw >nul 2>nul && (start "" pythonw artia.pyw & exit /b)
echo Python belum terpasang. Unduh dari https://www.python.org/downloads/
echo Saat memasang, centang "Add python.exe to PATH".
pause
