@echo off
cd /d "%~dp0"
rem o leitor de texto (OCR) aceita do Python 3.10 ao 3.12
set PY=
for %%v in (3.12 3.11 3.10) do if not defined PY py -%%v -c "" >nul 2>nul && set PY=py -%%v
if not defined PY python -c "import sys; sys.exit(not (3, 10) <= sys.version_info < (3, 13))" >nul 2>nul && set PY=python
if not defined PY goto :erro
%PY% -m venv .venv || goto :erro
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt || goto :erro
if not exist config.yaml copy config.example.yaml config.yaml >nul
python -m hpro.shortcut
echo.
echo Pronto! Procure por hPRO no menu Iniciar (ou use iniciar.bat).
pause
exit /b 0
:erro
echo Falhou. Instale o Python 3.12 (python.org) marcando "Add to PATH" e rode de novo.
pause
exit /b 1
