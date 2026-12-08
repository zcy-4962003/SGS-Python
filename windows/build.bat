@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "VENV=..\.venv"
set "PYTHON=%VENV%\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo [build] 正在项目根目录创建 Python 3.12 虚拟环境...
    where uv >nul 2>&1
    if errorlevel 1 (
        py -3.12 -m venv "%VENV%"
    ) else (
        uv venv --python 3.12 "%VENV%"
    )
    if errorlevel 1 goto :fail
)

"%PYTHON%" -c "import PyInstaller, pyarmor" >nul 2>&1
if errorlevel 1 (
    echo [build] 安装打包依赖...
    where uv >nul 2>&1
    if errorlevel 1 (
        "%PYTHON%" -m pip --version >nul 2>&1
        if errorlevel 1 "%PYTHON%" -m ensurepip
        if errorlevel 1 goto :fail
        "%PYTHON%" -m pip install -r requirements-build.txt
    ) else (
        uv pip install --python "%PYTHON%" -r requirements-build.txt
    )
    if errorlevel 1 goto :fail
)

"%PYTHON%" build.py %*
if errorlevel 1 goto :fail
exit /b 0

:fail
echo [build] 打包失败
exit /b 1
