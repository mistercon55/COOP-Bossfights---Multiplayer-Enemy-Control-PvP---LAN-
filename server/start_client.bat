@echo off
title LANBossfight33 Player 2 Client
set "EMBED_PY=%~dp0python_runtime\python.exe"
if exist "%EMBED_PY%" (
    "%EMBED_PY%" -B "%~dp0client.py" %*
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        python -B "%~dp0client.py" %*
    ) else (
        where py >nul 2>nul
        if %errorlevel%==0 (
            py -3 -B "%~dp0client.py" %*
        ) else (
            echo [ERROR] python_runtime folder not found and system Python is not installed!
            echo You can also open http://^<HOST_IP^>:8033 in your web browser ^(no Python needed!^).
        )
    )
)
pause
