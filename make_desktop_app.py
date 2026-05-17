# -*- coding: utf-8 -*-
from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image


PROJECT_DIR = Path(__file__).resolve().parent
SOURCE_SHEET = Path(
    r"C:\Users\24159\.codex\generated_images\019e26c3-687c-7ce2-b29c-d7c38246ba82\ig_039ccb43de80e5f2016a072d8fb6788199b71303a8777d9973.png"
)
ICON_PATH = PROJECT_DIR / "wrongbook.ico"
PREVIEW_PATH = PROJECT_DIR / "wrongbook_icon_preview.png"
PYTHONW = Path(r"C:\Users\24159\AppData\Local\Programs\Python\Python314\pythonw.exe")
APP_SCRIPT = PROJECT_DIR / "wrongbook_demo.py"
DESKTOP = Path(r"D:\桌面")
APP_NAME = "Ignitestu"
SHORTCUT = DESKTOP / f"{APP_NAME}.lnk"
OLD_SHORTCUT = DESKTOP / "复习本管理系统.lnk"


def make_icon() -> None:
    sheet = Image.open(SOURCE_SHEET).convert("RGBA")
    width, height = sheet.size

    # D is the bottom-left icon in the generated 3x2 preview sheet.
    left = int(width * 0.095)
    top = int(height * 0.500)
    right = int(width * 0.333)
    bottom = int(height * 0.860)
    icon = sheet.crop((left, top, right, bottom))

    # Trim the label and keep the rounded icon tile centered.
    icon_width, icon_height = icon.size
    side = min(icon_width, icon_height)
    x0 = max(0, (icon_width - side) // 2)
    y0 = 0
    icon = icon.crop((x0, y0, x0 + side, y0 + side)).resize((1024, 1024), Image.Resampling.LANCZOS)
    mask = Image.new("L", icon.size, 0)
    from PIL import ImageDraw

    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, 1024, 1024), radius=285, fill=255)
    icon.putalpha(mask)
    icon.save(PREVIEW_PATH)
    icon.save(ICON_PATH, sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])


def make_shortcut() -> None:
    DESKTOP.mkdir(parents=True, exist_ok=True)
    if OLD_SHORTCUT.exists() and OLD_SHORTCUT != SHORTCUT:
        OLD_SHORTCUT.unlink()
    command = f"""
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut('{SHORTCUT}')
$shortcut.TargetPath = '{PYTHONW}'
$shortcut.Arguments = '"{APP_SCRIPT}" --desktop-auto-login'
$shortcut.WorkingDirectory = '{PROJECT_DIR}'
$shortcut.IconLocation = '{ICON_PATH},0'
$shortcut.Description = '{APP_NAME}'
$shortcut.Save()
"""
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
        check=True,
    )


def main() -> None:
    if not SOURCE_SHEET.exists():
        raise FileNotFoundError(SOURCE_SHEET)
    if not PYTHONW.exists():
        raise FileNotFoundError(PYTHONW)
    make_icon()
    make_shortcut()
    print(f"ICON={ICON_PATH}")
    print(f"PREVIEW={PREVIEW_PATH}")
    print(f"SHORTCUT={SHORTCUT}")


if __name__ == "__main__":
    main()
