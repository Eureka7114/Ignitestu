@echo off
chcp 65001 >nul
title Ignitestu

set "PYTHON_EXE=%LocalAppData%\Programs\Python\Python314\python.exe"

if not exist "%PYTHON_EXE%" (
    echo 没找到 Python 3.14。
    echo 请先安装 Python，并勾选 Add python.exe to PATH。
    echo.
    pause
    exit /b 1
)

cd /d "%~dp0"
"%PYTHON_EXE%" "%~dp0wrongbook_demo.py"

if errorlevel 1 (
    echo.
    echo 程序运行时出现错误。
    pause
)
