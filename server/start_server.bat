@echo off
title LANBossfight33 Host Server
set "EMBED_PY=%~dp0..\python_runtime\python.exe"
if exist "%EMBED_PY%" (
    "%EMBED_PY%" -B "%~dp0host_server.py" %*
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        python -B "%~dp0host_server.py" %*
    ) else (
        where py >nul 2>nul
        if %errorlevel%==0 (
            py -3 -B "%~dp0host_server.py" %*
        ) else (
            echo [ERROR] Python 3.10+ not found!
            echo Make sure the python_runtime folder is present next to the server folder.
        )
    )
)
pause
