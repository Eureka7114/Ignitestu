@echo off
chcp 65001 >nul
title Install OCR dependencies

echo.
echo ==========================================
echo  复习本 OCR 依赖安装助手
echo ==========================================
echo.
echo 这个脚本会尝试安装 Python 依赖：
echo   - Pillow
echo   - pytesseract
echo   - openai
echo.
echo 如果你的 Python 来自 Microsoft Store 且无法安装，请安装 python.org 官方 Python 后重试。
echo.

set "PYTHON_EXE=%LocalAppData%\Programs\Python\Python314\python.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=py"
)

"%PYTHON_EXE%" -c "import sys; print('Python:', sys.executable); print(sys.version)" 2>nul
if errorlevel 1 (
    echo.
    echo [失败] 当前 py 启动器无法运行 Python。
    echo 请安装 python.org 官方 Python，并在安装时勾选 Add python.exe to PATH。
    start "" "https://www.python.org/downloads/windows/"
    echo.
    pause
    exit /b 1
)

echo.
echo 正在安装 Pillow、pytesseract 和 openai ...
"%PYTHON_EXE%" -m pip install --user --upgrade pip
"%PYTHON_EXE%" -m pip install --user Pillow pytesseract openai
if errorlevel 1 (
    echo.
    echo [失败] Python 依赖安装没有成功。
    echo 请确认 Python 和 pip 可以正常使用。
    echo.
    pause
    exit /b 1
)

echo.
echo 正在检查 Tesseract OCR 主程序 ...
where tesseract >nul 2>nul
if errorlevel 1 (
    echo.
    echo [还差一步] 没找到 Tesseract OCR 主程序。
    echo 浏览器将打开 Windows 版 Tesseract 下载页。
    echo 请下载安装包，安装时建议勾选 Chinese simplified / chi_sim 语言包。
    start "" "https://github.com/UB-Mannheim/tesseract/wiki"
    echo.
    pause
    exit /b 0
)

echo.
echo [完成] Python 依赖和 Tesseract OCR 都已可用。
echo 现在可以重新打开 wrongbook_demo.py 使用图片识别。
echo.
pause
