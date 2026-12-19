@echo off
setlocal
cd /d "%~dp0"

set "EXPLORER_PORT=8766"
set "PYTHONIOENCODING=utf-8"

python -c "import socket, sys; s=socket.socket(); s.settimeout(0.4); rc=s.connect_ex(('127.0.0.1', %EXPLORER_PORT%)); s.close(); sys.exit(0 if rc != 0 else 1)"
if errorlevel 1 (
    echo Astakos Memory Explorer is already listening on http://127.0.0.1:%EXPLORER_PORT%.
    echo Stop the existing listener first if you need a fresh session URL/token.
    exit /b 0
)

echo Starting Astakos Memory Explorer on http://127.0.0.1:%EXPLORER_PORT% ...
python "%~dp0server.py" --port %EXPLORER_PORT% --open %*
