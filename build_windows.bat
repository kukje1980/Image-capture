@echo off
rem Build dist\FundusViewer\FundusViewer.exe on Windows 10/11 (Python 3.10+ in PATH).
rem (Messages are in English: cmd.exe shows UTF-8 Korean text garbled.)
setlocal
cd /d "%~dp0"
if not exist .venv (
    python -m venv .venv || goto :error
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt pyinstaller pytest || goto :error
set QT_QPA_PLATFORM=offscreen
python -m pytest -q tests || goto :error
set QT_QPA_PLATFORM=
pyinstaller fundus_viewer.spec --noconfirm || goto :error
echo.
echo Done: dist\FundusViewer\FundusViewer.exe  (try it with: FundusViewer.exe --demo)
rem The download: one installer with its version in its name (Inno Setup 6, when it is installed)
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
    echo Inno Setup 6 is not installed: no installer made. Copy the whole dist\FundusViewer folder instead.
    exit /b 0
)
for /f %%v in ('python -c "import fundusview; print(fundusview.__version__)"') do set FV_VERSION=%%v
"%ISCC%" /DAppVersion=%FV_VERSION% /Q installer\FundusViewer.iss || goto :error
echo Installer: dist\FundusViewer-%FV_VERSION%-Setup.exe
exit /b 0
:error
echo Build failed.
exit /b 1
