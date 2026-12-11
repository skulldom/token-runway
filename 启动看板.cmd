@echo off
chcp 65001 >nul
cd /d "%~dp0"
where pythonw >nul 2>nul
if errorlevel 1 (
    echo 没有找到 pythonw，额度看板打不开。
    echo 请先安装 Python 3，安装时勾选 Add python.exe to PATH，再按 README 安装运行需要的组件。
    pause
    exit /b 1
)
start "" pythonw "%~dp0run.pyw"
