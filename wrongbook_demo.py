# -*- coding: utf-8 -*-
"""
Ignitestu 学生复习本

本程序是一个本地桌面版复习本原型：
- tkinter 负责界面
- sqlite3 负责本地数据保存
- Pillow 负责图片预览
- pytesseract 负责可选 OCR 识别
"""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import sys
import threading
import uuid
import ctypes
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

try:
    from PIL import Image, ImageOps, ImageTk
except Exception:
    Image = None
    ImageOps = None
    ImageTk = None

try:
    import pytesseract
except Exception:
    pytesseract = None

try:
    from openai import OpenAI
except Exception:
    OpenAI = None


APP_DIR = Path(__file__).resolve().parent
DB_NAME = APP_DIR / "wrongbook.db"
APP_ICON = APP_DIR / "wrongbook.ico"
APP_NAME = "Ignitestu"
UPLOAD_DIR = APP_DIR / "uploads"
LOCAL_TESSDATA_DIR = APP_DIR / "tessdata"
USER_TESSDATA_DIR = Path.home() / ".wrongbook_tessdata"
WINDOWS_TESSERACT_EXE = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
DEFAULT_USERNAME = "default_user"
UNCATEGORIZED_NAME = "未分类"
LEVELS = ("不会", "一般", "熟练")


@dataclass
class AIProviderConfig:
    provider: str
    base_url: str
    model: str
    api_key: str
    supports_images: bool
    send_images: bool
    env_key: str


AI_PROVIDER_PRESETS = {
    "OpenAI": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-5.4-mini",
        "env_key": "OPENAI_API_KEY",
        "supports_images": True,
    },
    "DeepSeek": {
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat",
        "env_key": "DEEPSEEK_API_KEY",
        "supports_images": False,
    },
    "Gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "model": "gemini-2.5-flash",
        "env_key": "GEMINI_API_KEY",
        "supports_images": True,
    },
    "豆包": {
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "doubao-seed-1-6-251015",
        "env_key": "ARK_API_KEY",
        "supports_images": True,
    },
    "自定义": {
        "base_url": "",
        "model": "",
        "env_key": "WRONGBOOK_AI_API_KEY",
        "supports_images": True,
    },
}

BG = "#f6f8fa"
SURFACE = "#ffffff"
SURFACE_MUTED = "#f0f3f6"
BORDER = "#d0d7de"
TEXT = "#24292f"
MUTED = "#57606a"
ACCENT = "#0969da"
ACCENT_HOVER = "#0757b8"
SUCCESS = "#1a7f37"

if pytesseract is not None and WINDOWS_TESSERACT_EXE.exists():
    pytesseract.pytesseract.tesseract_cmd = str(WINDOWS_TESSERACT_EXE)


def enable_high_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def configure_root_window(root: tk.Tk) -> None:
    if APP_ICON.exists():
        try:
            root.iconbitmap(default=str(APP_ICON))
        except Exception:
            pass
    if os.name == "nt":
        try:
            scaling = max(1.0, root.winfo_fpixels("1i") / 72.0)
            root.tk.call("tk", "scaling", scaling)
        except Exception:
            pass


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def hash_password(password: str, salt: bytes | None = None) -> str:
    if salt is None:
        salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120000)
    return f"{base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_text, digest_text = stored.split("$", 1)
        salt = base64.b64decode(salt_text.encode())
        expected = hash_password(password, salt).split("$", 1)[1]
        return hmac.compare_digest(expected, digest_text)
    except Exception:
        return False


def calculate_next_review(level: str) -> str:
    today = date.today()
    if level == "不会":
        next_day = today + timedelta(days=1)
    elif level == "一般":
        next_day = today + timedelta(days=3)
    else:
        next_day = today + timedelta(days=7)
    return next_day.isoformat()


def split_keywords(keywords: str) -> list[str]:
    text = keywords.replace("，", ",").replace("；", ",").replace(";", ",").replace("\n", ",")
    return [item.strip().lower() for item in text.split(",") if item.strip()]


def first_nonempty_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def safe_json_loads(text: str | None, default=None):
    if default is None:
        default = {}
    if not text:
        return default
    try:
        return json.loads(text)
    except Exception:
        return default


def normalize_ai_content(content) -> str:
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                if "text" in item:
                    parts.append(str(item.get("text") or ""))
                elif item.get("type") == "text":
                    parts.append(str(item.get("text") or ""))
                else:
                    parts.append(str(item))
            else:
                parts.append(str(item))
        return "\n".join(part for part in parts if part).strip()
    return str(content or "").strip()


def normalize_blank_text(text: str) -> str:
    if not text:
        return ""
    normalized = text
    normalized = re.sub(r"请\s*输\s*入", "______", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"输\s*入\s*框", "______", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"_{2,}", "______", normalized)
    normalized = re.sub(r"[□▢▯▭]{1,}", "______", normalized)
    normalized = re.sub(r"[（(]\s*[）)]", "______", normalized)
    normalized = re.sub(r"\[\s*\]", "______", normalized)
    normalized = re.sub(r"\s{5,}", " ______ ", normalized)
    normalized = re.sub(r"(?:______\s*){2,}", "______", normalized)
    return normalized.strip()


def looks_like_fill_blank(text: str, qtype: str = "") -> bool:
    source = f"{qtype}\n{text}".lower()
    return any(token in source for token in ["填空", "请输入", "____", "______", "（ ）", "()", "□"])


def looks_like_code_question(text: str, qtype: str = "") -> bool:
    source = f"{qtype}\n{text}".lower()
    code_markers = ["代码", "python", "import ", "print(", "input(", "def ", "for ", "while ", "np.", "numpy"]
    return any(marker in source for marker in code_markers)


def text_looks_suspicious_for_math_ocr(text: str) -> bool:
    if not text.strip():
        return True
    suspicious_tokens = ["�", "□", "▯", "┴", "⊥", "EC", "FARE", "Mnxn", "Mixn", "P-L", "LBP"]
    if any(token in text for token in suspicious_tokens):
        return True
    math_hint = re.search(r"矩阵|证明|高代|线性代数|可逆|特征值|行列式|空间|映射|函数|极限|积分|导数|数列", text)
    ascii_runs = re.findall(r"[A-Za-z]{4,}", text)
    symbol_count = len(re.findall(r"[=+\-*/^_(){}\[\]<>|]", text))
    chinese_count = len(re.findall(r"[\u4e00-\u9fff]", text))
    if math_hint and (len(ascii_runs) >= 2 or symbol_count >= 8):
        return True
    if chinese_count and len(ascii_runs) >= 5:
        return True
    return False


def get_tesseract_config() -> str:
    if USER_TESSDATA_DIR.exists():
        return f"--tessdata-dir {USER_TESSDATA_DIR}"
    if LOCAL_TESSDATA_DIR.exists():
        return f"--tessdata-dir {LOCAL_TESSDATA_DIR}"
    return ""


def create_default_ai_config() -> AIProviderConfig:
    provider = os.getenv("WRONGBOOK_AI_PROVIDER", "OpenAI")
    if provider not in AI_PROVIDER_PRESETS:
        provider = "自定义"
    preset = AI_PROVIDER_PRESETS[provider]
    base_url = os.getenv("WRONGBOOK_AI_BASE_URL", preset["base_url"])
    model = os.getenv("WRONGBOOK_AI_MODEL", preset["model"])
    api_key = os.getenv(preset["env_key"], os.getenv("WRONGBOOK_AI_API_KEY", ""))
    supports_images = bool(preset["supports_images"])
    send_images = os.getenv("WRONGBOOK_AI_SEND_IMAGES", "1").strip().lower() not in {"0", "false", "no"}
    return AIProviderConfig(
        provider=provider,
        base_url=base_url,
        model=model,
        api_key=api_key,
        supports_images=supports_images,
        send_images=send_images and supports_images,
        env_key=preset["env_key"],
    )


def copy_ai_config(config: AIProviderConfig) -> AIProviderConfig:
    return AIProviderConfig(
        provider=config.provider,
        base_url=config.base_url,
        model=config.model,
        api_key=config.api_key,
        supports_images=config.supports_images,
        send_images=config.send_images,
        env_key=config.env_key,
    )


def normalize_ai_base_url(config: AIProviderConfig) -> str:
    base_url = (config.base_url or "").strip().rstrip("/")
    if config.provider == "DeepSeek" and base_url.endswith("/v1"):
        return base_url[:-3].rstrip("/")
    return base_url


def parse_json_object(text: str) -> dict:
    cleaned = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.IGNORECASE | re.DOTALL)
    if fenced:
        cleaned = fenced.group(1).strip()
    elif cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned.replace("json\n", "", 1).replace("JSON\n", "", 1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def init_database() -> None:
    UPLOAD_DIR.mkdir(exist_ok=True)
    conn = get_connection()
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS wrong_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            qtype TEXT,
            title TEXT NOT NULL,
            mistake_reason TEXT,
            correct_answer TEXT,
            solution TEXT,
            level TEXT,
            created_at TEXT,
            next_review TEXT
        )
        """
    )

    cur.execute("PRAGMA table_info(wrong_questions)")
    existing_columns = {row["name"] for row in cur.fetchall()}
    extra_columns = {
        "user_id": "INTEGER",
        "image_path": "TEXT",
        "answer_image_path": "TEXT",
        "ocr_text": "TEXT",
        "answer_ocr_text": "TEXT",
        "knowledge_point_id": "INTEGER",
        "card_front": "TEXT",
        "card_back": "TEXT",
        "ai_analysis": "TEXT",
        "structured_meta": "TEXT",
    }
    for column, column_type in extra_columns.items():
        if column not in existing_columns:
            cur.execute(f"ALTER TABLE wrong_questions ADD COLUMN {column} {column_type}")

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_points (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            keywords TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(user_id, name)
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS review_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            question_id INTEGER NOT NULL,
            reviewed_at TEXT NOT NULL,
            result_level TEXT NOT NULL,
            next_review TEXT NOT NULL
        )
        """
    )

    cur.execute("SELECT id FROM users WHERE username = ?", (DEFAULT_USERNAME,))
    row = cur.fetchone()
    if row is None:
        cur.execute(
            "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
            (DEFAULT_USERNAME, hash_password("123456"), datetime.now().isoformat(timespec="seconds")),
        )
        default_user_id = cur.lastrowid
    else:
        default_user_id = row["id"]

    cur.execute("UPDATE wrong_questions SET user_id = ? WHERE user_id IS NULL", (default_user_id,))
    cur.execute(
        """
        INSERT OR IGNORE INTO knowledge_points (user_id, name, keywords, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (default_user_id, UNCATEGORIZED_NAME, "", datetime.now().isoformat(timespec="seconds")),
    )

    conn.commit()
    conn.close()


class WrongBookApp:
    def __init__(self, root: tk.Tk, auto_login_username: str | None = None):
        self.root = root
        self.root.title(APP_NAME)
        self.root.geometry("1120x760")
        self.root.minsize(980, 660)

        self.current_user: sqlite3.Row | None = None
        self.selected_image_path = ""
        self.selected_answer_image_path = ""
        self.ai_config = create_default_ai_config()
        self.ai_card_front = ""
        self.ai_card_back = ""
        self.ai_analysis_text = ""
        self.structured_meta_cache: dict = {}
        self.preview_photo = None
        self.answer_preview_photo = None
        self.detail_photo = None
        self.flash_photo = None
        self.flash_cards: list[sqlite3.Row] = []
        self.flash_mode = "due"
        self.flash_index = 0
        self.flash_showing_answer = False
        self.flash_current_recorded = False
        self.flash_choice_var = tk.StringVar()
        self.flash_current_choices: list[tuple[str, str]] = []

        self.configure_style()
        if auto_login_username and self.try_auto_login(auto_login_username):
            return
        self.show_login_page()

    def configure_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        self.root.configure(bg=BG)
        style.configure(".", font=("Microsoft YaHei UI", 10), background=BG, foreground=TEXT)
        style.configure("TFrame", background=BG)
        style.configure("Surface.TFrame", background=SURFACE)
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 22, "bold"), foreground=TEXT, background=BG)
        style.configure("AppTitle.TLabel", font=("Microsoft YaHei UI", 18, "bold"), foreground=TEXT, background=SURFACE)
        style.configure("Subtitle.TLabel", font=("Microsoft YaHei UI", 10), foreground=MUTED, background=BG)
        style.configure("Card.TFrame", background=SURFACE, relief="flat")
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Surface.TLabel", background=SURFACE, foreground=TEXT)
        style.configure("Muted.TLabel", background=BG, foreground=MUTED)
        style.configure("SurfaceMuted.TLabel", background=SURFACE, foreground=MUTED)
        style.configure("Pill.TLabel", background=SURFACE_MUTED, foreground=MUTED, padding=(10, 4), font=("Microsoft YaHei UI", 9))
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", padding=(18, 10), font=("Microsoft YaHei UI", 10, "bold"), background=SURFACE_MUTED, foreground=MUTED)
        style.map("TNotebook.Tab", background=[("selected", SURFACE)], foreground=[("selected", TEXT)])
        style.configure("TButton", padding=(12, 7), borderwidth=1, focusthickness=0)
        style.configure("Accent.TButton", padding=(14, 8), font=("Microsoft YaHei UI", 10, "bold"), foreground="#ffffff", background=ACCENT)
        style.map("Accent.TButton", background=[("active", ACCENT_HOVER), ("pressed", ACCENT_HOVER)])
        style.configure("Ghost.TButton", padding=(12, 7), background=SURFACE, foreground=TEXT)
        style.configure("Treeview", rowheight=30, font=("Microsoft YaHei UI", 9), background=SURFACE, fieldbackground=SURFACE, foreground=TEXT, borderwidth=0)
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"), background=SURFACE_MUTED, foreground=TEXT)
        style.configure("TLabelframe", background=SURFACE, bordercolor=BORDER, relief="solid")
        style.configure("TLabelframe.Label", font=("Microsoft YaHei UI", 10, "bold"), background=SURFACE, foreground=TEXT)

    def clear_root(self) -> None:
        for widget in self.root.winfo_children():
            widget.destroy()

    def try_auto_login(self, username: str) -> bool:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE username = ?", (username,))
        user = cur.fetchone()
        conn.close()
        if user is None:
            return False
        self.current_user = user
        self.ensure_uncategorized()
        self.show_main_page()
        return True

    def show_login_page(self) -> None:
        self.current_user = None
        self.clear_root()

        wrapper = ttk.Frame(self.root, padding=28)
        wrapper.pack(fill="both", expand=True)

        header = ttk.Frame(wrapper)
        header.pack(fill="x", pady=(20, 24))
        ttk.Label(header, text=APP_NAME, style="Title.TLabel").pack()
        ttk.Label(header, text="整理错题、归类知识点，并用闪卡安排复习", style="Subtitle.TLabel").pack(pady=(8, 0))

        card = ttk.LabelFrame(wrapper, text="登录 / 注册", padding=24)
        card.pack(anchor="center")

        ttk.Label(card, text="用户名").grid(row=0, column=0, sticky="w", pady=8)
        ttk.Label(card, text="密码").grid(row=1, column=0, sticky="w", pady=8)

        self.login_username_var = tk.StringVar()
        self.login_password_var = tk.StringVar()
        username_entry = ttk.Entry(card, textvariable=self.login_username_var, width=34)
        password_entry = ttk.Entry(card, textvariable=self.login_password_var, width=34, show="*")
        username_entry.grid(row=0, column=1, padx=(12, 0), pady=8)
        password_entry.grid(row=1, column=1, padx=(12, 0), pady=8)
        username_entry.focus_set()

        actions = ttk.Frame(card)
        actions.grid(row=2, column=1, sticky="w", pady=(18, 0), padx=(12, 0))
        ttk.Button(actions, text="登录", style="Accent.TButton", command=self.login).pack(side="left", padx=(0, 10))
        ttk.Button(actions, text="注册", command=self.register).pack(side="left")

        tip = "旧版数据已自动归到 default_user，默认密码是 123456。"
        ttk.Label(card, text=tip, foreground="#667085").grid(row=3, column=0, columnspan=2, sticky="w", pady=(18, 0))

        self.root.bind("<Return>", lambda _event: self.login())

    def login(self) -> None:
        username = self.login_username_var.get().strip()
        password = self.login_password_var.get()
        if not username or not password:
            messagebox.showwarning("提示", "请输入用户名和密码。")
            return

        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE username = ?", (username,))
        user = cur.fetchone()
        conn.close()

        if user is None or not verify_password(password, user["password_hash"]):
            messagebox.showerror("登录失败", "用户名或密码不正确。")
            return

        self.current_user = user
        self.ensure_uncategorized()
        self.show_main_page()

    def register(self) -> None:
        username = self.login_username_var.get().strip()
        password = self.login_password_var.get()
        if len(username) < 2:
            messagebox.showwarning("提示", "用户名至少需要 2 个字符。")
            return
        if len(password) < 4:
            messagebox.showwarning("提示", "密码至少需要 4 个字符。")
            return

        conn = get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                (username, hash_password(password), datetime.now().isoformat(timespec="seconds")),
            )
            user_id = cur.lastrowid
            cur.execute(
                "INSERT INTO knowledge_points (user_id, name, keywords, created_at) VALUES (?, ?, ?, ?)",
                (user_id, UNCATEGORIZED_NAME, "", datetime.now().isoformat(timespec="seconds")),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            messagebox.showerror("注册失败", "这个用户名已经存在。")
            return
        finally:
            conn.close()

        messagebox.showinfo("注册成功", "账号已创建，可以直接登录。")

    @property
    def user_id(self) -> int:
        if self.current_user is None:
            raise RuntimeError("用户未登录")
        return int(self.current_user["id"])

    def show_main_page(self) -> None:
        self.clear_root()
        self.root.bind("<Return>", lambda _event: None)

        outer = ttk.Frame(self.root, padding=(18, 16))
        outer.pack(fill="both", expand=True)

        top = ttk.Frame(outer, style="Surface.TFrame", padding=(18, 12))
        top.pack(fill="x", pady=(0, 12))
        ttk.Label(top, text=APP_NAME, style="AppTitle.TLabel").pack(side="left")
        user_text = f"当前用户：{self.current_user['username']}"
        ttk.Label(top, text=user_text, style="Pill.TLabel").pack(side="left", padx=18)
        ttk.Label(top, text="OCR + Flashcard + AI", style="SurfaceMuted.TLabel").pack(side="left")
        ttk.Button(top, text="退出登录", style="Ghost.TButton", command=self.show_login_page).pack(side="right")

        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill="both", expand=True)

        self.add_frame = ttk.Frame(self.notebook, padding=12)
        self.list_frame = ttk.Frame(self.notebook, padding=12)
        self.review_frame = ttk.Frame(self.notebook, padding=12)
        self.flash_frame = ttk.Frame(self.notebook, padding=12)
        self.knowledge_frame = ttk.Frame(self.notebook, padding=12)
        self.stats_frame = ttk.Frame(self.notebook, padding=12)

        self.notebook.add(self.add_frame, text="添加错题")
        self.notebook.add(self.list_frame, text="错题列表")
        self.notebook.add(self.review_frame, text="今日复习")
        self.notebook.add(self.flash_frame, text="闪卡复习")
        self.notebook.add(self.knowledge_frame, text="知识点管理")
        self.notebook.add(self.stats_frame, text="数据统计")

        self.create_add_page()
        self.create_list_page()
        self.create_review_page()
        self.create_flash_page()
        self.create_knowledge_page()
        self.create_stats_page()
        self.refresh_all()

    def create_add_page(self) -> None:
        self.add_frame.columnconfigure(0, weight=1)
        self.add_frame.columnconfigure(1, weight=0, minsize=360)
        self.add_frame.rowconfigure(0, weight=1)

        form_box = ttk.LabelFrame(self.add_frame, text="错题信息", padding=0)
        form_box.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        form_box.rowconfigure(0, weight=1)
        form_box.columnconfigure(0, weight=1)
        form_content = self.create_scrollable_panel(form_box)
        form = ttk.Frame(form_content, style="Surface.TFrame", padding=14)
        form.pack(fill="both", expand=True)
        form.columnconfigure(1, weight=1)

        self.subject_var = tk.StringVar()
        self.qtype_var = tk.StringVar()
        self.title_var = tk.StringVar()
        self.level_var = tk.StringVar(value="一般")
        self.knowledge_var = tk.StringVar()
        self.image_path_var = tk.StringVar(value="未选择图片")
        self.answer_image_path_var = tk.StringVar(value="未选择答案图片")
        self.ai_status_var = tk.StringVar(value="AI 可辅助识别知识点并生成解析")

        knowledge_row = ttk.Frame(form, style="Surface.TFrame")
        self.knowledge_box = ttk.Combobox(knowledge_row, textvariable=self.knowledge_var, state="readonly", width=24)
        self.knowledge_box.pack(side="left", fill="x", expand=True)
        ttk.Button(knowledge_row, text="自动归类", command=self.auto_classify_current_form).pack(side="left", padx=(8, 0))
        self.ai_button = ttk.Button(knowledge_row, text="AI 解析/归类", style="Accent.TButton", command=self.run_ai_analysis_async)
        self.ai_button.pack(side="left", padx=(8, 0))
        ttk.Button(knowledge_row, text="AI 设置", command=self.show_ai_settings).pack(side="left", padx=(8, 0))

        fields = [
            ("科目", ttk.Entry(form, textvariable=self.subject_var, width=32)),
            ("题型", ttk.Entry(form, textvariable=self.qtype_var, width=32)),
            ("题目标题", ttk.Entry(form, textvariable=self.title_var, width=52)),
            ("掌握程度", ttk.Combobox(form, textvariable=self.level_var, values=LEVELS, state="readonly", width=14)),
            ("知识点", knowledge_row),
        ]
        for row, (label, widget) in enumerate(fields):
            ttk.Label(form, text=label).grid(row=row, column=0, sticky="nw", padx=(0, 12), pady=7)
            widget.grid(row=row, column=1, sticky="ew", pady=7)

        ttk.Label(form, text="错误原因").grid(row=5, column=0, sticky="nw", padx=(0, 12), pady=7)
        self.reason_text = tk.Text(form, width=58, height=4, wrap="word")
        self.reason_text.grid(row=5, column=1, sticky="we", pady=7)
        self.style_text_widget(self.reason_text)

        ttk.Label(form, text="正确答案").grid(row=6, column=0, sticky="nw", padx=(0, 12), pady=7)
        self.answer_text = tk.Text(form, width=58, height=4, wrap="word")
        self.answer_text.grid(row=6, column=1, sticky="we", pady=7)
        self.style_text_widget(self.answer_text)

        ttk.Label(form, text="解题思路").grid(row=7, column=0, sticky="nw", padx=(0, 12), pady=7)
        self.solution_text = tk.Text(form, width=58, height=5, wrap="word")
        self.solution_text.grid(row=7, column=1, sticky="we", pady=7)
        self.style_text_widget(self.solution_text)

        ttk.Label(form, text="OCR 文字").grid(row=8, column=0, sticky="nw", padx=(0, 12), pady=7)
        self.ocr_text = tk.Text(form, width=58, height=5, wrap="word")
        self.ocr_text.grid(row=8, column=1, sticky="we", pady=7)
        self.style_text_widget(self.ocr_text)

        buttons = ttk.Frame(form)
        buttons.grid(row=9, column=1, sticky="w", pady=(12, 0))
        ttk.Button(buttons, text="保存错题", style="Accent.TButton", command=self.add_question).pack(side="left", padx=(0, 10))
        ttk.Button(buttons, text="清空输入", command=self.clear_form).pack(side="left")
        ttk.Label(form, textvariable=self.ai_status_var, style="SurfaceMuted.TLabel").grid(row=10, column=1, sticky="w", pady=(10, 0))

        image_box = ttk.LabelFrame(self.add_frame, text="图片识别", padding=14)
        image_box.grid(row=0, column=1, sticky="nsew")
        image_box.configure(width=360)
        image_box.grid_propagate(False)
        image_box.rowconfigure(0, weight=1)
        image_box.columnconfigure(0, weight=1)
        image_content = self.create_scrollable_panel(image_box)

        ttk.Label(image_content, text="题干图片", style="Surface.TLabel").pack(anchor="w")
        ttk.Label(image_content, textvariable=self.image_path_var, wraplength=300, foreground=MUTED, background=SURFACE).pack(anchor="w", pady=(2, 8))
        ttk.Button(image_content, text="上传题干图片", command=self.upload_image).pack(fill="x", pady=3)
        self.batch_upload_button = ttk.Button(image_content, text="批量导入题干图片", command=self.batch_upload_question_images)
        self.batch_upload_button.pack(fill="x", pady=3)
        ttk.Button(image_content, text="智能识别题干", command=self.run_ocr_for_selected_image).pack(fill="x", pady=3)
        self.preview_canvas = self.create_scrollable_image_viewer(image_content, "暂无题干图片")
        self.preview_canvas.master.pack(fill="both", expand=True, pady=(10, 14))

        ttk.Separator(image_content).pack(fill="x", pady=10)
        ttk.Label(image_content, text="答案图片", style="Surface.TLabel").pack(anchor="w")
        ttk.Label(image_content, textvariable=self.answer_image_path_var, wraplength=300, foreground=MUTED, background=SURFACE).pack(anchor="w", pady=(2, 8))
        ttk.Button(image_content, text="上传答案图片", command=self.upload_answer_image).pack(fill="x", pady=3)
        ttk.Button(image_content, text="识别答案文字", command=self.run_ocr_for_answer_image).pack(fill="x", pady=3)
        self.answer_preview_canvas = self.create_scrollable_image_viewer(image_content, "暂无答案图片")
        self.answer_preview_canvas.master.pack(fill="both", expand=True, pady=(10, 0))

    def create_scrollable_panel(self, parent: ttk.Frame) -> ttk.Frame:
        canvas = tk.Canvas(parent, bg=SURFACE, highlightthickness=0, bd=0)
        canvas.grid(row=0, column=0, sticky="nsew")

        content = ttk.Frame(canvas, style="Surface.TFrame")
        content_id = canvas.create_window((0, 0), window=content, anchor="nw")

        def update_scroll_region(_event=None) -> None:
            content_width = max(content.winfo_reqwidth(), canvas.winfo_width(), 1)
            canvas.itemconfigure(content_id, width=content_width)
            canvas.configure(scrollregion=canvas.bbox("all"))

        def resize_content(event) -> None:
            content_width = max(content.winfo_reqwidth(), event.width)
            canvas.itemconfigure(content_id, width=content_width)
            update_scroll_region()

        content.bind("<Configure>", update_scroll_region)
        canvas.bind("<Configure>", resize_content)
        self.bind_canvas_navigation(canvas)
        return content

    def create_scrollable_image_viewer(self, parent: ttk.Frame, empty_text: str) -> tk.Canvas:
        viewer = ttk.Frame(parent, style="Surface.TFrame")
        viewer.columnconfigure(0, weight=1)
        viewer.rowconfigure(0, weight=1)

        canvas = tk.Canvas(
            viewer,
            width=310,
            height=210,
            bg=SURFACE_MUTED,
            highlightthickness=1,
            highlightbackground=BORDER,
            bd=0,
        )
        canvas.grid(row=0, column=0, sticky="nsew")

        self.bind_canvas_navigation(canvas)
        self.clear_image_canvas(canvas, empty_text)
        return canvas

    def bind_canvas_navigation(self, canvas: tk.Canvas) -> None:
        def scroll_vertical(event) -> str:
            units = -1 if event.delta > 0 else 1
            canvas.yview_scroll(units, "units")
            return "break"

        def scroll_horizontal(event) -> str:
            units = -1 if event.delta > 0 else 1
            canvas.xview_scroll(units, "units")
            return "break"

        canvas.bind("<Enter>", lambda _event: canvas.focus_set())
        canvas.bind("<MouseWheel>", scroll_vertical)
        canvas.bind("<Shift-MouseWheel>", scroll_horizontal)
        canvas.bind("<ButtonPress-1>", lambda event: canvas.scan_mark(event.x, event.y))
        canvas.bind("<B1-Motion>", lambda event: canvas.scan_dragto(event.x, event.y, gain=1))

    def clear_image_canvas(self, canvas: tk.Canvas, empty_text: str) -> None:
        canvas.delete("all")
        width = max(int(canvas.cget("width")), canvas.winfo_width(), 300)
        height = max(int(canvas.cget("height")), canvas.winfo_height(), 200)
        canvas.create_text(width // 2, height // 2, text=empty_text, fill=MUTED, anchor="center")
        canvas.configure(scrollregion=(0, 0, width, height))
        canvas.xview_moveto(0)
        canvas.yview_moveto(0)

    def show_image_on_canvas(self, path: str | Path, canvas: tk.Canvas, attr_name: str, empty_text: str) -> None:
        path = Path(path)
        if not path.exists():
            self.clear_image_canvas(canvas, "图片不存在")
            setattr(self, attr_name, None)
            return
        if Image is None or ImageTk is None:
            self.clear_image_canvas(canvas, f"已选择图片：{path.name}")
            setattr(self, attr_name, None)
            return

        try:
            image = Image.open(path)
            image.thumbnail((1600, 1600))
            photo = ImageTk.PhotoImage(image)
            canvas.delete("all")
            canvas.create_image(0, 0, image=photo, anchor="nw")
            canvas.configure(scrollregion=(0, 0, max(photo.width(), 1), max(photo.height(), 1)))
            canvas.xview_moveto(0)
            canvas.yview_moveto(0)
            setattr(self, attr_name, photo)
        except Exception:
            self.clear_image_canvas(canvas, f"无法预览：{path.name}")
            setattr(self, attr_name, None)

    def style_text_widget(self, widget: tk.Text) -> None:
        widget.configure(
            bg=SURFACE,
            fg=TEXT,
            insertbackground=TEXT,
            selectbackground="#ddf4ff",
            selectforeground=TEXT,
            relief="solid",
            borderwidth=1,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            padx=10,
            pady=8,
        )

    def create_knowledge_combobox(self, parent: tk.Widget) -> ttk.Combobox:
        self.knowledge_box = ttk.Combobox(parent, textvariable=self.knowledge_var, state="readonly", width=30)
        return self.knowledge_box

    def create_list_page(self) -> None:
        top = ttk.Frame(self.list_frame)
        top.pack(fill="x", pady=(0, 10))

        ttk.Label(top, text="关键词").pack(side="left")
        self.search_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.search_var, width=35).pack(side="left", padx=8)
        ttk.Button(top, text="搜索", command=self.search_questions).pack(side="left", padx=4)
        ttk.Button(top, text="显示全部", command=self.refresh_table).pack(side="left", padx=4)
        ttk.Button(top, text="删除选中", command=self.delete_selected).pack(side="left", padx=4)
        ttk.Button(top, text="导出 CSV", command=self.export_csv).pack(side="left", padx=4)
        ttk.Button(top, text="导出 Word", command=self.export_word).pack(side="left", padx=4)

        columns = ("id", "subject", "qtype", "knowledge", "title", "level", "created_at", "next_review")
        self.tree = ttk.Treeview(self.list_frame, columns=columns, show="headings", height=13)
        headings = {
            "id": "编号",
            "subject": "科目",
            "qtype": "题型",
            "knowledge": "知识点",
            "title": "题目标题",
            "level": "掌握",
            "created_at": "添加日期",
            "next_review": "下次复习",
        }
        widths = {
            "id": 60,
            "subject": 90,
            "qtype": 100,
            "knowledge": 120,
            "title": 300,
            "level": 70,
            "created_at": 105,
            "next_review": 105,
        }
        for col in columns:
            self.tree.heading(col, text=headings[col])
            self.tree.column(col, width=widths[col], anchor="center")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.show_detail)

        bottom = ttk.Frame(self.list_frame)
        bottom.pack(fill="both", expand=True, pady=(10, 0))
        detail_frame = ttk.LabelFrame(bottom, text="错题详情", padding=8)
        detail_frame.pack(side="left", fill="both", expand=True, padx=(0, 10))
        self.detail_text = tk.Text(detail_frame, height=9, wrap="word")
        self.detail_text.pack(fill="both", expand=True)
        self.style_text_widget(self.detail_text)

        image_frame = ttk.LabelFrame(bottom, text="图片预览", padding=8)
        image_frame.pack(side="right", fill="y")
        self.detail_image_label = ttk.Label(image_frame, text="暂无图片", anchor="center")
        self.detail_image_label.pack(fill="both", expand=True)

    def create_review_page(self) -> None:
        top = ttk.Frame(self.review_frame)
        top.pack(fill="x", pady=(0, 10))
        ttk.Label(top, text="下次复习日期小于或等于今天的错题会显示在这里。").pack(side="left")
        ttk.Button(top, text="刷新今日复习", command=self.refresh_review_table).pack(side="right")

        columns = ("id", "subject", "knowledge", "title", "level", "next_review")
        self.review_tree = ttk.Treeview(self.review_frame, columns=columns, show="headings", height=20)
        headings = {
            "id": "编号",
            "subject": "科目",
            "knowledge": "知识点",
            "title": "题目标题",
            "level": "掌握",
            "next_review": "复习日期",
        }
        widths = {
            "id": 70,
            "subject": 110,
            "knowledge": 140,
            "title": 460,
            "level": 90,
            "next_review": 120,
        }
        for col in columns:
            self.review_tree.heading(col, text=headings[col])
            self.review_tree.column(col, width=widths[col], anchor="center")
        self.review_tree.pack(fill="both", expand=True)

    def create_flash_page(self) -> None:
        top = ttk.Frame(self.flash_frame)
        top.pack(fill="x", pady=(0, 10))
        self.flash_status_var = tk.StringVar(value="暂无待复习卡片")
        ttk.Label(top, textvariable=self.flash_status_var, font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")
        ttk.Button(top, text="刷新卡片", command=self.load_flash_cards).pack(side="right")

        body = ttk.Frame(self.flash_frame)
        body.pack(fill="both", expand=True)

        card = ttk.LabelFrame(body, text="交互式复习", padding=14)
        card.pack(side="left", fill="both", expand=True, padx=(0, 12))
        self.flash_text = tk.Text(card, height=20, wrap="word", font=("Microsoft YaHei UI", 12), padx=12, pady=12)
        self.flash_text.pack(fill="both", expand=True)
        self.style_text_widget(self.flash_text)

        self.flash_options_frame = ttk.LabelFrame(card, text="选择答案", padding=8)
        self.flash_options_frame.pack(fill="x", pady=(12, 0))

        answer_box = ttk.LabelFrame(card, text="你的答案", padding=8)
        self.flash_answer_box = answer_box
        answer_box.pack(fill="x", pady=(12, 0))
        self.flash_answer_input = tk.Text(answer_box, height=4, wrap="word", font=("Microsoft YaHei UI", 11), padx=8, pady=8)
        self.flash_answer_input.pack(fill="x", expand=False)
        self.style_text_widget(self.flash_answer_input)
        self.flash_answer_input.bind("<Control-Return>", lambda _event: self.submit_flash_answer())

        self.flash_code_box = ttk.LabelFrame(card, text="Python 代码运行", padding=8)
        self.flash_code_input = tk.Text(self.flash_code_box, height=9, wrap="none", font=("Consolas", 10), padx=8, pady=8)
        self.flash_code_input.pack(fill="both", expand=False)
        self.style_text_widget(self.flash_code_input)
        ttk.Label(self.flash_code_box, text="输入数据 stdin", style="Surface.TLabel").pack(anchor="w", pady=(8, 2))
        self.flash_stdin_input = tk.Text(self.flash_code_box, height=3, wrap="word", font=("Consolas", 10), padx=8, pady=8)
        self.flash_stdin_input.pack(fill="x")
        self.style_text_widget(self.flash_stdin_input)
        ttk.Button(self.flash_code_box, text="运行代码", command=self.run_flash_code).pack(anchor="e", pady=(8, 4))
        self.flash_run_output = tk.Text(self.flash_code_box, height=5, wrap="word", font=("Consolas", 10), padx=8, pady=8)
        self.flash_run_output.pack(fill="x")
        self.style_text_widget(self.flash_run_output)

        self.flash_feedback_var = tk.StringVar(value="输入答案后提交；客观题会自动判断，主观题可手动标记。")
        self.flash_feedback_label = ttk.Label(card, textvariable=self.flash_feedback_var, foreground=MUTED, wraplength=780)
        self.flash_feedback_label.pack(fill="x", pady=(8, 0))

        side = ttk.LabelFrame(body, text="操作", padding=14)
        side.pack(side="right", fill="y")
        self.flash_image_label = ttk.Label(side, text="暂无图片", anchor="center")
        self.flash_image_label.pack(fill="both", expand=True, pady=(0, 12))
        ttk.Button(side, text="提交答案", style="Accent.TButton", command=self.submit_flash_answer).pack(fill="x", pady=4)
        ttk.Button(side, text="看解析 / 记为不会", command=self.reveal_flash_answer).pack(fill="x", pady=4)
        ttk.Button(side, text="下一题", command=self.advance_flash_card).pack(fill="x", pady=4)
        ttk.Button(side, text="记为一般", command=lambda: self.review_current_card("一般")).pack(fill="x", pady=(14, 4))
        ttk.Button(side, text="记为熟练", command=lambda: self.review_current_card("熟练")).pack(fill="x", pady=4)

    def create_knowledge_page(self) -> None:
        editor = ttk.LabelFrame(self.knowledge_frame, text="添加 / 更新知识点", padding=14)
        editor.pack(fill="x", pady=(0, 12))

        self.kp_name_var = tk.StringVar()
        self.kp_keywords_var = tk.StringVar()
        ttk.Label(editor, text="知识点名称").grid(row=0, column=0, sticky="w", padx=(0, 10), pady=6)
        ttk.Entry(editor, textvariable=self.kp_name_var, width=28).grid(row=0, column=1, sticky="w", pady=6)
        ttk.Label(editor, text="关键词").grid(row=0, column=2, sticky="w", padx=(18, 10), pady=6)
        ttk.Entry(editor, textvariable=self.kp_keywords_var, width=58).grid(row=0, column=3, sticky="w", pady=6)
        ttk.Button(editor, text="保存知识点", style="Accent.TButton", command=self.save_knowledge_point).grid(row=0, column=4, padx=(12, 0), pady=6)
        ttk.Button(editor, text="删除选中", command=self.delete_knowledge_point).grid(row=0, column=5, padx=(8, 0), pady=6)
        ttk.Label(editor, text="多个关键词可用逗号分隔，例如：列表, append, 索引", foreground="#667085").grid(row=1, column=1, columnspan=4, sticky="w")

        columns = ("id", "name", "keywords")
        self.kp_tree = ttk.Treeview(self.knowledge_frame, columns=columns, show="headings", height=18)
        self.kp_tree.heading("id", text="编号")
        self.kp_tree.heading("name", text="知识点")
        self.kp_tree.heading("keywords", text="关键词")
        self.kp_tree.column("id", width=70, anchor="center")
        self.kp_tree.column("name", width=180, anchor="center")
        self.kp_tree.column("keywords", width=720, anchor="w")
        self.kp_tree.pack(fill="both", expand=True)
        self.kp_tree.bind("<<TreeviewSelect>>", self.fill_knowledge_form)

    def create_stats_page(self) -> None:
        box = ttk.LabelFrame(self.stats_frame, text="统计概览", padding=14)
        box.pack(fill="both", expand=True)
        self.stats_text = tk.Text(box, height=26, font=("Consolas", 11), wrap="word")
        self.stats_text.pack(fill="both", expand=True)
        self.style_text_widget(self.stats_text)
        ttk.Button(self.stats_frame, text="刷新统计", command=self.refresh_stats).pack(anchor="e", pady=(10, 0))

    def refresh_all(self) -> None:
        self.refresh_knowledge_points()
        self.refresh_knowledge_combobox()
        self.refresh_table()
        self.refresh_review_table()
        self.load_flash_cards()
        self.refresh_stats()

    def ensure_uncategorized(self) -> None:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "INSERT OR IGNORE INTO knowledge_points (user_id, name, keywords, created_at) VALUES (?, ?, ?, ?)",
            (self.user_id, UNCATEGORIZED_NAME, "", datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
        conn.close()

    def get_knowledge_points(self) -> list[sqlite3.Row]:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM knowledge_points WHERE user_id = ? ORDER BY CASE WHEN name = ? THEN 0 ELSE 1 END, name ASC",
            (self.user_id, UNCATEGORIZED_NAME),
        )
        rows = cur.fetchall()
        conn.close()
        return rows

    def knowledge_name_to_id(self, name: str) -> int | None:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT id FROM knowledge_points WHERE user_id = ? AND name = ?", (self.user_id, name))
        row = cur.fetchone()
        conn.close()
        return int(row["id"]) if row else None

    def get_uncategorized_id(self) -> int:
        self.ensure_uncategorized()
        kp_id = self.knowledge_name_to_id(UNCATEGORIZED_NAME)
        if kp_id is None:
            raise RuntimeError("未分类知识点创建失败")
        return kp_id

    def refresh_knowledge_combobox(self) -> None:
        if not hasattr(self, "knowledge_var"):
            return
        names = [row["name"] for row in self.get_knowledge_points()]
        if hasattr(self, "knowledge_box"):
            self.knowledge_box.configure(values=names)
        if self.knowledge_var.get() not in names:
            self.knowledge_var.set(names[0] if names else UNCATEGORIZED_NAME)

    def save_knowledge_point(self) -> None:
        name = self.kp_name_var.get().strip()
        keywords = self.kp_keywords_var.get().strip()
        if not name:
            messagebox.showwarning("提示", "请输入知识点名称。")
            return

        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO knowledge_points (user_id, name, keywords, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, name) DO UPDATE SET keywords = excluded.keywords
            """,
            (self.user_id, name, keywords, datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
        conn.close()
        self.kp_name_var.set("")
        self.kp_keywords_var.set("")
        self.refresh_knowledge_points()
        self.refresh_knowledge_combobox()
        self.refresh_table()
        self.refresh_stats()

    def fill_knowledge_form(self, _event=None) -> None:
        selected = self.kp_tree.selection()
        if not selected:
            return
        values = self.kp_tree.item(selected[0], "values")
        self.kp_name_var.set(values[1])
        self.kp_keywords_var.set(values[2])

    def delete_knowledge_point(self) -> None:
        selected = self.kp_tree.selection()
        if not selected:
            messagebox.showwarning("提示", "请先选择一个知识点。")
            return
        values = self.kp_tree.item(selected[0], "values")
        kp_id, name = int(values[0]), values[1]
        if name == UNCATEGORIZED_NAME:
            messagebox.showwarning("提示", "未分类不能删除。")
            return
        if not messagebox.askyesno("确认删除", f"确定删除知识点“{name}”吗？相关错题会归入未分类。"):
            return

        uncategorized_id = self.get_uncategorized_id()
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "UPDATE wrong_questions SET knowledge_point_id = ? WHERE user_id = ? AND knowledge_point_id = ?",
            (uncategorized_id, self.user_id, kp_id),
        )
        cur.execute("DELETE FROM knowledge_points WHERE user_id = ? AND id = ?", (self.user_id, kp_id))
        conn.commit()
        conn.close()
        self.refresh_all()

    def refresh_knowledge_points(self) -> None:
        if not hasattr(self, "kp_tree"):
            return
        for item in self.kp_tree.get_children():
            self.kp_tree.delete(item)
        for row in self.get_knowledge_points():
            self.kp_tree.insert("", tk.END, values=(row["id"], row["name"], row["keywords"] or ""))

    def upload_image(self) -> None:
        file_path = filedialog.askopenfilename(
            title="选择题目图片",
            filetypes=[
                ("图片文件", "*.png;*.jpg;*.jpeg;*.bmp;*.gif"),
                ("所有文件", "*.*"),
            ],
        )
        if not file_path:
            return

        target = self.copy_uploaded_image(file_path, "question")
        self.selected_image_path = str(target)
        self.image_path_var.set(target.name)
        self.show_image_on_canvas(target, self.preview_canvas, "preview_photo", "暂无题干图片")

    def batch_upload_question_images(self) -> None:
        subject = self.subject_var.get().strip()
        if not subject:
            messagebox.showwarning("提示", "批量导入前请先填写科目。")
            return

        file_paths = filedialog.askopenfilenames(
            title="批量选择题干图片",
            filetypes=[
                ("图片文件", "*.png;*.jpg;*.jpeg;*.bmp;*.gif"),
                ("所有文件", "*.*"),
            ],
        )
        if not file_paths:
            return

        selected_knowledge = self.knowledge_var.get().strip()
        selected_kp_id = None
        if selected_knowledge and selected_knowledge != UNCATEGORIZED_NAME:
            selected_kp_id = self.knowledge_name_to_id(selected_knowledge)
        options = self.ask_batch_import_options(len(file_paths), subject, selected_knowledge)
        if options is None:
            return

        defaults = {
            "subject": subject,
            "qtype": options["qtype"],
            "level": self.level_var.get().strip() or "一般",
            "selected_kp_id": selected_kp_id,
            "classification_mode": options["classification_mode"],
        }
        self.batch_upload_button.configure(state="disabled")
        mode_label = {"auto": "OCR 自动归类", "current": "使用当前知识点", "uncategorized": "先放入未分类"}[options["classification_mode"]]
        self.ai_status_var.set(f"正在批量导入 {len(file_paths)} 张图片：{mode_label}，OCR 可能需要一点时间...")
        worker = threading.Thread(
            target=self.batch_upload_worker,
            args=(list(file_paths), defaults),
            daemon=True,
        )
        worker.start()

    def ask_batch_import_options(self, image_count: int, subject: str, selected_knowledge: str) -> dict | None:
        window = tk.Toplevel(self.root)
        window.title("批量导入设置")
        window.geometry("560x360")
        window.minsize(520, 320)
        window.transient(self.root)
        window.grab_set()
        window.configure(bg=BG)
        window.columnconfigure(0, weight=1)
        window.rowconfigure(0, weight=1)

        result: dict | None = None
        box = ttk.LabelFrame(window, text="这些图片将如何进入错题本", padding=16)
        box.grid(row=0, column=0, sticky="nsew", padx=18, pady=(18, 10))
        box.columnconfigure(0, weight=1)

        intro = (
            f"已选择 {image_count} 张题干图片。当前版本会把每张图片保存为一道独立错题。\n"
            "导入后会自动 OCR、生成闪卡；答案和解析可之后用 AI 或手动补充。"
        )
        ttk.Label(box, text=intro, style="Surface.TLabel", wraplength=500).grid(row=0, column=0, sticky="we", pady=(0, 12))

        mode_var = tk.StringVar(value="auto")
        ttk.Radiobutton(
            box,
            text="OCR 自动归类；关键词命中知识点，未命中放入未分类",
            variable=mode_var,
            value="auto",
        ).grid(row=1, column=0, sticky="w", pady=5)
        ttk.Radiobutton(
            box,
            text=f"全部使用当前知识点：{selected_knowledge or UNCATEGORIZED_NAME}",
            variable=mode_var,
            value="current",
        ).grid(row=2, column=0, sticky="w", pady=5)
        ttk.Radiobutton(
            box,
            text="先全部放入未分类，导入后手动整理",
            variable=mode_var,
            value="uncategorized",
        ).grid(row=3, column=0, sticky="w", pady=5)

        qtype_var = tk.StringVar(value=self.qtype_var.get().strip() or "图片导入")
        qtype_row = ttk.Frame(box, style="Surface.TFrame")
        qtype_row.grid(row=4, column=0, sticky="we", pady=(16, 6))
        qtype_row.columnconfigure(1, weight=1)
        ttk.Label(qtype_row, text="统一题型", style="Surface.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 10))
        ttk.Entry(qtype_row, textvariable=qtype_var).grid(row=0, column=1, sticky="we")

        note = f"科目会统一保存为：{subject}。如果一张图里包含多道题，建议先裁成单题图片再导入。"
        ttk.Label(box, text=note, style="SurfaceMuted.TLabel", wraplength=500).grid(row=5, column=0, sticky="we", pady=(12, 0))

        def confirm() -> None:
            nonlocal result
            result = {
                "classification_mode": mode_var.get(),
                "qtype": qtype_var.get().strip() or "图片导入",
            }
            window.destroy()

        actions = ttk.Frame(window, padding=(18, 0, 18, 18))
        actions.grid(row=1, column=0, sticky="ew")
        ttk.Button(actions, text="取消", command=window.destroy).pack(side="right")
        ttk.Button(actions, text="开始导入", style="Accent.TButton", command=confirm).pack(side="right", padx=(0, 10))
        window.bind("<Return>", lambda _event: confirm())
        window.bind("<Escape>", lambda _event: window.destroy())
        window.wait_window()
        return result

    def batch_upload_worker(self, file_paths: list[str], defaults: dict) -> None:
        success_count = 0
        failed: list[tuple[str, str]] = []
        ocr_failed: list[str] = []
        unclassified: list[str] = []
        uncategorized_id = self.get_uncategorized_id()

        for file_path in file_paths:
            source = Path(file_path)
            try:
                target = self.copy_uploaded_image(file_path, "batch_question")
                ocr = ""
                try:
                    ocr = self.ocr_image_to_text(str(target))
                except Exception:
                    ocr_failed.append(source.name)

                title = source.stem.strip() or target.stem
                classify_source = "\n".join([defaults["subject"], defaults["qtype"], title, ocr])
                if defaults["classification_mode"] == "current" and defaults["selected_kp_id"] is not None:
                    kp_id = int(defaults["selected_kp_id"])
                elif defaults["classification_mode"] == "uncategorized":
                    kp_id = uncategorized_id
                else:
                    kp_id = self.classify_text(classify_source)
                    if kp_id == uncategorized_id:
                        unclassified.append(source.name)

                card_front, card_back = self.build_card_text(title, ocr, "", "", "")
                structured_meta = {
                    "recognition_source": "batch_local_ocr",
                    "normalized_question": normalize_blank_text(ocr or title),
                    "subject": defaults["subject"],
                    "qtype": defaults["qtype"],
                    "title": title,
                }
                self.insert_wrong_question_record(
                    subject=defaults["subject"],
                    qtype=defaults["qtype"],
                    title=title,
                    reason="",
                    answer="",
                    solution="",
                    level=defaults["level"],
                    image_path=str(target),
                    answer_image_path="",
                    ocr=ocr,
                    answer_ocr="",
                    kp_id=kp_id,
                    card_front=card_front,
                    card_back=card_back,
                    ai_analysis="",
                    structured_meta=json.dumps(structured_meta, ensure_ascii=False),
                )
                success_count += 1
            except Exception as exc:
                failed.append((source.name, str(exc)))

        self.root.after(0, lambda: self.finish_batch_upload(success_count, failed, ocr_failed, unclassified, defaults["classification_mode"]))

    def finish_batch_upload(
        self,
        success_count: int,
        failed: list[tuple[str, str]],
        ocr_failed: list[str],
        unclassified: list[str],
        classification_mode: str,
    ) -> None:
        self.batch_upload_button.configure(state="normal")
        self.refresh_all()
        self.ai_status_var.set(f"批量导入完成：成功 {success_count} 张，失败 {len(failed)} 张。")

        lines = [f"成功导入 {success_count} 张图片，并已生成对应闪卡。"]
        mode_label = {"auto": "OCR 自动归类", "current": "使用当前知识点", "uncategorized": "先放入未分类"}.get(classification_mode, classification_mode)
        lines.append(f"处理方式：{mode_label}。每张图片作为一道独立错题保存。")
        if unclassified:
            sample = "、".join(unclassified[:6])
            lines.append(f"未匹配到关键词的图片有 {len(unclassified)} 张，已放入“未分类”：{sample}")
        if ocr_failed:
            lines.append(f"OCR 未成功 {len(ocr_failed)} 张，但图片和错题仍已保存，可之后手动补文字。")
        if failed:
            sample = "\n".join([f"- {name}: {error}" for name, error in failed[:5]])
            lines.append(f"导入失败 {len(failed)} 张：\n{sample}")
        messagebox.showinfo("批量导入完成", "\n\n".join(lines))

    def upload_answer_image(self) -> None:
        file_path = filedialog.askopenfilename(
            title="选择答案图片",
            filetypes=[
                ("图片文件", "*.png;*.jpg;*.jpeg;*.bmp;*.gif"),
                ("所有文件", "*.*"),
            ],
        )
        if not file_path:
            return

        target = self.copy_uploaded_image(file_path, "answer")
        self.selected_answer_image_path = str(target)
        self.answer_image_path_var.set(target.name)
        self.show_image_on_canvas(target, self.answer_preview_canvas, "answer_preview_photo", "暂无答案图片")

    def copy_uploaded_image(self, file_path: str, prefix: str) -> Path:
        source = Path(file_path)
        suffix = source.suffix.lower() or ".png"
        target_name = f"user{self.user_id}_{prefix}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}{suffix}"
        target = UPLOAD_DIR / target_name
        shutil.copy2(source, target)
        return target

    def ocr_image_to_text(self, image_path: str) -> str:
        if Image is None or pytesseract is None:
            raise RuntimeError("请先安装 Pillow、pytesseract 和 Tesseract OCR。")
        image = Image.open(image_path)
        candidates = []
        base_config = get_tesseract_config()

        def run_ocr(candidate_image, extra_config: str = "") -> None:
            config = " ".join([base_config, extra_config]).strip()
            text = pytesseract.image_to_string(candidate_image, lang="chi_sim+eng", config=config).strip()
            if text:
                candidates.append(text)

        run_ocr(image)
        if ImageOps is not None:
            processed = ImageOps.grayscale(image)
            processed = ImageOps.autocontrast(processed)
            max_side = max(processed.size)
            if max_side < 1800:
                scale = 1800 / max_side
                processed = processed.resize((int(processed.width * scale), int(processed.height * scale)))
            run_ocr(processed, "--psm 6")
            thresholded = processed.point(lambda pixel: 255 if pixel > 165 else 0)
            run_ocr(thresholded, "--psm 6")
        if not candidates:
            return ""
        return max(candidates, key=len).strip()

    def run_ocr_for_selected_image(self) -> None:
        if not self.selected_image_path:
            messagebox.showwarning("提示", "请先上传图片。")
            return
        self.ai_status_var.set("正在智能识别题干：先使用本地 OCR...")
        worker = threading.Thread(target=self.smart_ocr_question_worker, daemon=True)
        worker.start()

    def smart_ocr_question_worker(self) -> None:
        try:
            text = self.ocr_image_to_text(self.selected_image_path)
        except Exception as exc:
            error_text = str(exc)
            self.root.after(0, lambda: messagebox.showwarning("识别失败", f"OCR 识别没有成功，可以手动填写文字。\n\n{error_text}"))
            self.root.after(0, lambda: self.ai_status_var.set("OCR 识别失败，可手动填写或换更清晰图片。"))
            return

        meta = {
            "recognition_source": "local_ocr",
            "normalized_question": normalize_blank_text(text),
            "choices": [],
            "blanks": [],
            "code_template": "",
        }
        needs_visual = text_looks_suspicious_for_math_ocr(text)
        config = copy_ai_config(self.ai_config)
        if needs_visual and config.api_key and config.supports_images and config.send_images:
            try:
                visual_meta = self.call_visual_question_recognition(config, text, self.selected_image_path)
                meta.update({key: value for key, value in visual_meta.items() if value not in ("", None, [], {})})
                meta["recognition_source"] = f"vision_ai:{config.provider}"
                text = meta.get("normalized_question") or text
            except Exception as exc:
                meta["vision_error"] = str(exc)
        elif needs_visual and config.provider == "DeepSeek":
            meta["recognition_warning"] = "当前 DeepSeek 按文本模型处理，无法直接看图；数学符号建议切换支持图片的模型做智能识别。"

        self.root.after(0, lambda: self.apply_smart_ocr_result(text, meta, needs_visual))

    def call_visual_question_recognition(self, config: AIProviderConfig, local_ocr: str, image_path: str) -> dict:
        image_payload = self.image_to_data_url(image_path)
        if not image_payload:
            return {}
        client = OpenAI(api_key=config.api_key, base_url=normalize_ai_base_url(config), timeout=60.0)
        prompt = {
            "task": "识别一张学科题目图片，尤其注意数学、线性代数、矩阵、上下标、希腊字母、集合符号、填空框和代码。",
            "local_ocr": local_ocr,
            "requirements": {
                "subject": "科目，例如 高等代数、数学、Python；不确定则为空",
                "qtype": "题型，例如 证明题、填空题、选择题、判断题、代码题",
                "title": "简短题目标题",
                "normalized_question": "尽量修正 OCR 乱码后的完整题干；填空位用 ______ 表示",
                "answer": "若图片中包含答案则填写，否则空",
                "analysis": "若可直接解析则给出简洁解析，否则空",
                "knowledge_point": "短知识点名称",
                "choices": "选择题选项数组，例如 [{'label':'A','text':'...'}]；非选择题为空数组",
                "blanks": "填空位数组；非填空题为空数组",
                "code_template": "代码题初始代码；非代码题为空字符串",
            },
            "output": "只返回合法 JSON object，不要 Markdown。",
        }
        request_kwargs = {
            "model": config.model,
            "temperature": 0.1,
            "max_tokens": 1800,
            "messages": [
                {"role": "system", "content": "你是严谨的题目 OCR 和结构化识别助手，只输出 JSON。"},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": json.dumps(prompt, ensure_ascii=False)},
                        {"type": "image_url", "image_url": {"url": image_payload}},
                    ],
                },
            ],
        }
        try:
            response = client.chat.completions.create(**request_kwargs)
        except Exception as exc:
            error_text = str(exc).lower()
            if "max_tokens" in error_text or "temperature" in error_text:
                request_kwargs.pop("max_tokens", None)
                request_kwargs.pop("temperature", None)
                response = client.chat.completions.create(**request_kwargs)
            else:
                raise
        output = normalize_ai_content(response.choices[0].message.content)
        try:
            return parse_json_object(output)
        except Exception:
            request_kwargs.pop("max_tokens", None)
            request_kwargs.pop("temperature", None)
            request_kwargs["messages"] = request_kwargs["messages"] + [
                {"role": "assistant", "content": output[:4000]},
                {
                    "role": "user",
                    "content": "Please convert the previous result into one strict JSON object only, with no markdown.",
                },
            ]
            response = client.chat.completions.create(**request_kwargs)
            return parse_json_object(normalize_ai_content(response.choices[0].message.content))

    def apply_smart_ocr_result(self, text: str, meta: dict, needs_visual: bool) -> None:
        normalized = normalize_blank_text(str(meta.get("normalized_question") or text))
        self.ocr_text.delete("1.0", tk.END)
        self.ocr_text.insert(tk.END, normalized.strip())
        if meta.get("subject") and not self.subject_var.get().strip():
            self.subject_var.set(str(meta["subject"]).strip())
        if meta.get("qtype") and not self.qtype_var.get().strip():
            self.qtype_var.set(str(meta["qtype"]).strip())
        if meta.get("title") and not self.title_var.get().strip():
            self.title_var.set(str(meta["title"]).strip()[:100])
        elif normalized.strip() and not self.title_var.get().strip():
            self.title_var.set(first_nonempty_line(normalized)[:100])
        if meta.get("answer") and not self.answer_text.get("1.0", tk.END).strip():
            self.answer_text.insert(tk.END, str(meta["answer"]).strip())
        if meta.get("analysis") and not self.solution_text.get("1.0", tk.END).strip():
            self.solution_text.insert(tk.END, str(meta["analysis"]).strip())
        if meta.get("knowledge_point"):
            self.save_knowledge_point_from_ai(str(meta["knowledge_point"]).strip(), "")
            self.refresh_knowledge_points()
            self.refresh_knowledge_combobox()
            self.knowledge_var.set(str(meta["knowledge_point"]).strip())
        self.structured_meta_cache.update(meta)
        self.structured_meta_cache["normalized_question"] = normalized
        self.structured_meta_cache["needs_visual_ocr"] = needs_visual
        warning = meta.get("recognition_warning")
        if warning:
            self.ai_status_var.set(str(warning))
        else:
            source = "视觉模型辅助识别" if str(meta.get("recognition_source", "")).startswith("vision_ai") else "本地 OCR"
            self.ai_status_var.set(f"题干智能识别完成：{source}。")
        self.auto_classify_current_form()

    def run_ocr_for_answer_image(self) -> None:
        if not self.selected_answer_image_path:
            messagebox.showwarning("提示", "请先上传答案图片。")
            return

        try:
            text = self.ocr_image_to_text(self.selected_answer_image_path)
        except Exception as exc:
            messagebox.showwarning("识别失败", f"答案 OCR 识别没有成功，可以手动填写答案。\n\n{exc}")
            return

        self.answer_text.delete("1.0", tk.END)
        self.answer_text.insert(tk.END, text.strip())

    def show_ai_settings(self) -> None:
        window = tk.Toplevel(self.root)
        window.title("AI 设置")
        window.geometry("660x460")
        window.minsize(620, 430)
        window.transient(self.root)
        window.grab_set()
        window.configure(bg=BG)
        window.columnconfigure(0, weight=1)
        window.rowconfigure(0, weight=1)

        form = ttk.LabelFrame(window, text="多模型配置", padding=18)
        form.grid(row=0, column=0, sticky="nsew", padx=18, pady=(18, 10))
        form.columnconfigure(1, weight=1)

        provider_var = tk.StringVar(value=self.ai_config.provider)
        api_key_var = tk.StringVar(value=self.ai_config.api_key)
        base_url_var = tk.StringVar(value=self.ai_config.base_url)
        model_var = tk.StringVar(value=self.ai_config.model)
        send_images_var = tk.BooleanVar(value=self.ai_config.send_images)
        saved_var = tk.StringVar(value="")

        ttk.Label(form, text="提供商").grid(row=0, column=0, sticky="w", pady=8, padx=(0, 12))
        provider_box = ttk.Combobox(
            form,
            textvariable=provider_var,
            values=list(AI_PROVIDER_PRESETS.keys()),
            state="readonly",
            width=28,
        )
        provider_box.grid(row=0, column=1, sticky="we", pady=8)

        ttk.Label(form, text="API Key").grid(row=1, column=0, sticky="w", pady=8, padx=(0, 12))
        key_row = ttk.Frame(form, style="Surface.TFrame")
        key_row.grid(row=1, column=1, sticky="we", pady=8)
        key_row.columnconfigure(0, weight=1)
        api_key_entry = ttk.Entry(key_row, textvariable=api_key_var, show="*")
        api_key_entry.grid(row=0, column=0, sticky="we")

        def toggle_key_visibility() -> None:
            api_key_entry.configure(show="" if api_key_entry.cget("show") else "*")

        ttk.Button(key_row, text="显示/隐藏", command=toggle_key_visibility).grid(row=0, column=1, padx=(8, 0))

        ttk.Label(form, text="Base URL").grid(row=2, column=0, sticky="w", pady=8, padx=(0, 12))
        ttk.Entry(form, textvariable=base_url_var).grid(row=2, column=1, sticky="we", pady=8)

        ttk.Label(form, text="模型名").grid(row=3, column=0, sticky="w", pady=8, padx=(0, 12))
        ttk.Entry(form, textvariable=model_var).grid(row=3, column=1, sticky="we", pady=8)

        image_check = ttk.Checkbutton(form, text="把题干图和答案图发送给模型", variable=send_images_var)
        image_check.grid(row=4, column=1, sticky="w", pady=8)

        hint_var = tk.StringVar()
        ttk.Label(form, textvariable=hint_var, style="SurfaceMuted.TLabel", wraplength=500).grid(row=5, column=1, sticky="we", pady=(4, 12))
        ttk.Label(form, textvariable=saved_var, style="SurfaceMuted.TLabel").grid(row=6, column=1, sticky="w", pady=(4, 0))

        def load_provider_defaults(_event=None) -> None:
            provider = provider_var.get()
            preset = AI_PROVIDER_PRESETS[provider]
            supports_images = bool(preset["supports_images"])
            if _event is not None:
                base_url_var.set(os.getenv("WRONGBOOK_AI_BASE_URL", preset["base_url"]))
                model_var.set(os.getenv("WRONGBOOK_AI_MODEL", preset["model"]))
                api_key_var.set(os.getenv(preset["env_key"], os.getenv("WRONGBOOK_AI_API_KEY", "")))
                send_images_var.set(supports_images)
            image_check.configure(state="normal" if supports_images else "disabled")
            if provider == "DeepSeek":
                hint_var.set("DeepSeek 默认按文本模型处理：程序会优先使用 OCR 文本，不发送图片；数学/公式题建议切换支持图片的模型做智能识别。")
            elif provider == "豆包":
                hint_var.set("豆包/火山方舟请按控制台实际 Base URL 和模型名填写；视觉模型可勾选发送图片。")
            elif provider == "自定义":
                hint_var.set("自定义适用于任意 OpenAI-compatible Chat Completions 接口。")
            else:
                hint_var.set("Key 只保存在本次程序运行内存里，不会写入数据库。")

        def save_settings() -> None:
            provider = provider_var.get()
            preset = AI_PROVIDER_PRESETS[provider]
            supports_images = bool(preset["supports_images"])
            base_url = base_url_var.get().strip()
            model = model_var.get().strip()
            api_key = api_key_var.get().strip()
            if not base_url:
                messagebox.showwarning("AI 设置不完整", "请填写 Base URL。", parent=window)
                return
            if not model:
                messagebox.showwarning("AI 设置不完整", "请填写模型名。", parent=window)
                return
            self.ai_config = AIProviderConfig(
                provider=provider,
                base_url=base_url,
                model=model,
                api_key=api_key,
                supports_images=supports_images,
                send_images=send_images_var.get() and supports_images,
                env_key=preset["env_key"],
            )
            self.ai_status_var.set(f"AI 提供商：{self.ai_config.provider} · 模型：{self.ai_config.model or '未设置'}")
            saved_var.set("已保存到本次运行。关闭程序后 Key 不会写入数据库。")
            messagebox.showinfo("保存成功", "AI 设置已保存，可以返回添加错题页面使用“AI 解析/归类”。", parent=window)
            window.destroy()

        provider_box.bind("<<ComboboxSelected>>", load_provider_defaults)
        load_provider_defaults()

        actions = ttk.Frame(window, padding=(18, 0, 18, 18))
        actions.grid(row=1, column=0, sticky="ew")
        ttk.Label(actions, text="保存后立即生效；API Key 只保存在本次运行内存中。", style="Muted.TLabel").pack(side="left")
        ttk.Button(actions, text="取消", command=window.destroy).pack(side="right")
        save_button = ttk.Button(actions, text="保存设置", style="Accent.TButton", command=save_settings)
        save_button.pack(side="right", padx=(0, 10))
        window.bind("<Return>", lambda _event: save_settings())
        window.bind("<Escape>", lambda _event: window.destroy())
        provider_box.focus_set()

    def image_to_data_url(self, image_path: str) -> str | None:
        if not image_path:
            return None
        path = Path(image_path)
        if not path.exists():
            return None
        if Image is not None:
            try:
                image = Image.open(path).convert("RGB")
                image.thumbnail((1400, 1400))
                buffer = BytesIO()
                image.save(buffer, format="JPEG", quality=72, optimize=True)
                data = base64.b64encode(buffer.getvalue()).decode("ascii")
                return f"data:image/jpeg;base64,{data}"
            except Exception:
                pass
        mime_type = mimetypes.guess_type(path.name)[0] or "image/png"
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:{mime_type};base64,{data}"

    def collect_question_context(self) -> dict[str, str]:
        return {
            "subject": self.subject_var.get().strip(),
            "qtype": self.qtype_var.get().strip(),
            "title": self.title_var.get().strip(),
            "question_ocr": self.ocr_text.get("1.0", tk.END).strip(),
            "answer_text": self.answer_text.get("1.0", tk.END).strip(),
            "mistake_reason": self.reason_text.get("1.0", tk.END).strip(),
            "solution": self.solution_text.get("1.0", tk.END).strip(),
            "existing_knowledge_points": ", ".join([row["name"] for row in self.get_knowledge_points()]),
        }

    def run_ai_analysis_async(self) -> None:
        if OpenAI is None:
            messagebox.showwarning("AI 不可用", "请先安装 openai 依赖：python -m pip install openai")
            return
        config = copy_ai_config(self.ai_config)
        if not config.api_key:
            messagebox.showwarning("缺少 API Key", "请先打开“AI 设置”，选择提供商并填写 API Key。OCR 和手动管理仍可正常使用。")
            self.show_ai_settings()
            return
        if not config.base_url or not config.model:
            messagebox.showwarning("AI 设置不完整", "请先在“AI 设置”里填写 Base URL 和模型名。")
            self.show_ai_settings()
            return

        self.prepare_text_for_ai(config)
        context = self.collect_question_context()
        can_send_images = config.supports_images and config.send_images
        question_image = self.image_to_data_url(self.selected_image_path) if can_send_images else None
        answer_image = self.image_to_data_url(self.selected_answer_image_path) if can_send_images else None
        context["has_question_image"] = "是" if question_image else "否"
        context["has_answer_image"] = "是" if answer_image else "否"
        if config.provider == "DeepSeek":
            context["provider_note"] = "DeepSeek 在本程序中按文本模型处理，不发送图片；请优先依据题目标题、OCR文字和答案文字解析。"
        has_question_material = bool(context["title"] or context["question_ocr"] or question_image)
        if not has_question_material:
            should_continue = messagebox.askyesno(
                "题目信息不足",
                "当前没有题目标题、OCR 文字或可发送的题干图片。\n\n"
                "AI 可以继续做大致归类，但通常无法给出具体答案。\n"
                "建议先上传题干图片并识别文字，或手动填写题目标题/OCR 文字。\n\n"
                "仍然继续解析吗？",
            )
            if not should_continue:
                return

        self.ai_button.configure(state="disabled")
        self.ai_status_var.set(f"{config.provider} 正在分析题目、答案和图片...")

        worker = threading.Thread(
            target=self.run_ai_analysis_worker,
            args=(config, context, question_image, answer_image),
            daemon=True,
        )
        worker.start()

    def prepare_text_for_ai(self, config: AIProviderConfig) -> None:
        should_ocr_images = not (config.supports_images and config.send_images)
        if should_ocr_images and self.selected_image_path and not self.ocr_text.get("1.0", tk.END).strip():
            try:
                recognized = normalize_blank_text(self.ocr_image_to_text(self.selected_image_path))
                self.ocr_text.insert(tk.END, recognized)
                if recognized and not self.title_var.get().strip():
                    self.title_var.set(first_nonempty_line(recognized)[:100])
            except Exception:
                pass
        if should_ocr_images and self.selected_answer_image_path and not self.answer_text.get("1.0", tk.END).strip():
            try:
                self.answer_text.insert(tk.END, normalize_blank_text(self.ocr_image_to_text(self.selected_answer_image_path)))
            except Exception:
                pass

    def run_ai_analysis_worker(self, config: AIProviderConfig, context: dict[str, str], question_image: str | None, answer_image: str | None) -> None:
        try:
            result = self.call_ai_provider(config, context, question_image, answer_image)
        except Exception as exc:
            self.root.after(0, lambda error=exc: self.finish_ai_analysis(None, error))
            return
        self.root.after(0, lambda: self.finish_ai_analysis(result, None))

    def call_ai_provider(self, config: AIProviderConfig, context: dict[str, str], question_image: str | None, answer_image: str | None) -> dict[str, str]:
        client = OpenAI(api_key=config.api_key, base_url=normalize_ai_base_url(config), timeout=45.0)
        developer_prompt = (
            "你是一个面向学生错题本的学习助手。请根据题干、OCR文字、答案和图片识别知识点，"
            "生成简洁解析，并指出错误原因。只输出合法 json 对象，不要使用 Markdown。"
            "answer 字段必须尽力给出可复习的最终答案、结论、修正代码或解题要点；"
            "如果缺少具体题干导致无法判断，也不要留空，而要写明“无法判断：缺少……”。"
        )
        user_prompt = {
            "task": "分析错题并返回可直接写入错题本的数据",
            "output_format": "只返回一个 json object，不要解释，不要代码块。",
            "json_schema_example": {
                "subject": "Python",
                "qtype": "选择题",
                "title": "判断 np.sin(np.pi / 2) 的返回值是否严格等于 1.0",
                "normalized_question": "np.sin(np.pi / 2) 的返回值严格等于 1.0。（ ）",
                "knowledge_point": "数组索引",
                "keywords": "数组,索引,越界,numpy",
                "choices": [{"label": "正确", "text": "正确"}, {"label": "错误", "text": "错误"}],
                "blanks": [],
                "code_template": "",
                "analysis": "先识别题目条件，再判断每个选项或步骤是否符合要求。",
                "mistake_reason": "容易把下标范围或维度关系看错。",
                "answer": "A",
                "card_front": "题干核心内容",
                "card_back": "正确答案、解析和易错点",
            },
            "requirements": {
                "subject": "根据题干推断科目，例如 Python、数学、英语；无法判断时复用 question.subject 或写空字符串",
                "qtype": "判断题、单选题、多选题、填空题、代码题、简答题等；无法判断时复用 question.qtype 或写空字符串",
                "title": "提炼简短题目标题；优先从题干/OCR 中提取，不要只写文件名",
                "normalized_question": "修正乱码后的完整题干；填空位统一写 ______；代码题保留代码缩进",
                "knowledge_point": "一个短知识点名称，优先复用 existing_knowledge_points 中已有名称；没有合适项再创建新名称",
                "keywords": "3 到 8 个逗号分隔关键词，用于以后自动归类",
                "choices": "仅选择题/判断题填写数组，每项包含 label 和 text；填空题、代码题、证明题必须为空数组",
                "blanks": "填空题的空位数组；非填空题为空数组",
                "code_template": "代码题的初始代码；非代码题为空字符串",
                "analysis": "分步骤解析，语言简洁，适合学生复习；如果题干不足，请先指出缺少哪些信息",
                "mistake_reason": "推测这题容易错在哪里",
                "answer": "必须填写。能判断时给出最终答案/结论/修正代码；不能判断时写“无法判断：原因”，不要返回空字符串",
                "card_front": "闪卡正面，保留核心题干",
                "card_back": "闪卡背面，包含答案、解析和易错点",
            },
            "question": context,
            "provider": config.provider,
            "model": config.model,
        }
        text_payload = json.dumps(user_prompt, ensure_ascii=False)
        if question_image or answer_image:
            content = [{"type": "text", "text": text_payload}]
            if question_image:
                content.append({"type": "image_url", "image_url": {"url": question_image}})
            if answer_image:
                content.append({"type": "image_url", "image_url": {"url": answer_image}})
        else:
            content = text_payload

        messages = [
            {"role": "system", "content": developer_prompt},
            {"role": "user", "content": content},
        ]
        request_kwargs = {
            "model": config.model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 1800,
        }
        if config.provider == "DeepSeek":
            request_kwargs.update(
                {
                    "max_tokens": 2400,
                    "response_format": {"type": "json_object"},
                }
            )

        try:
            response = client.chat.completions.create(**request_kwargs)
        except Exception as exc:
            error_text = str(exc).lower()
            if config.provider == "DeepSeek" and "response_format" in error_text:
                request_kwargs.pop("response_format", None)
                response = client.chat.completions.create(**request_kwargs)
            elif "max_tokens" in error_text or "temperature" in error_text:
                request_kwargs.pop("max_tokens", None)
                request_kwargs.pop("temperature", None)
                response = client.chat.completions.create(**request_kwargs)
            else:
                raise
        output = normalize_ai_content(response.choices[0].message.content)
        if not output and config.provider == "DeepSeek":
            request_kwargs.pop("response_format", None)
            retry_messages = messages + [
                {
                    "role": "user",
                    "content": "上一次没有返回内容。请严格返回一个 json object，字段必须包含 subject、qtype、title、normalized_question、knowledge_point、keywords、choices、blanks、code_template、analysis、mistake_reason、answer、card_front、card_back。",
                }
            ]
            request_kwargs["messages"] = retry_messages
            response = client.chat.completions.create(**request_kwargs)
            output = normalize_ai_content(response.choices[0].message.content)
        try:
            data = parse_json_object(output)
        except Exception:
            request_kwargs.pop("response_format", None)
            request_kwargs["messages"] = messages + [
                {"role": "assistant", "content": output[:4000]},
                {
                    "role": "user",
                    "content": "请把上一条内容整理为严格合法的 json object，只保留这些字段：subject、qtype、title、normalized_question、knowledge_point、keywords、choices、blanks、code_template、analysis、mistake_reason、answer、card_front、card_back。",
                },
            ]
            response = client.chat.completions.create(**request_kwargs)
            data = parse_json_object(normalize_ai_content(response.choices[0].message.content))
        return {
            "subject": str(data.get("subject", "")).strip(),
            "qtype": str(data.get("qtype", "")).strip(),
            "title": str(data.get("title", "")).strip(),
            "normalized_question": str(data.get("normalized_question", "")).strip(),
            "knowledge_point": str(data.get("knowledge_point", "")).strip(),
            "keywords": str(data.get("keywords", "")).strip(),
            "choices": data.get("choices") if isinstance(data.get("choices"), list) else [],
            "blanks": data.get("blanks") if isinstance(data.get("blanks"), list) else [],
            "code_template": str(data.get("code_template", "")).strip(),
            "analysis": str(data.get("analysis", "")).strip(),
            "mistake_reason": str(data.get("mistake_reason", "")).strip(),
            "answer": str(data.get("answer", "")).strip(),
            "card_front": str(data.get("card_front", "")).strip(),
            "card_back": str(data.get("card_back", "")).strip(),
        }

    def finish_ai_analysis(self, result: dict[str, str] | None, error: Exception | None) -> None:
        self.ai_button.configure(state="normal")
        if error is not None:
            self.ai_status_var.set("AI 解析失败，可以继续使用 OCR 或手动填写。")
            messagebox.showwarning("AI 解析失败", str(error))
            return
        if result is None:
            self.ai_status_var.set("AI 没有返回结果。")
            return
        self.apply_ai_result(result)
        self.ai_status_var.set("AI 已完成知识点识别和解析。")

    def apply_ai_result(self, result: dict[str, str]) -> None:
        knowledge_point = result.get("knowledge_point") or UNCATEGORIZED_NAME
        keywords = result.get("keywords", "")
        self.save_knowledge_point_from_ai(knowledge_point, keywords)
        self.refresh_knowledge_points()
        self.refresh_knowledge_combobox()
        self.knowledge_var.set(knowledge_point)

        if result.get("subject") and not self.subject_var.get().strip():
            self.subject_var.set(result["subject"])
        if result.get("qtype") and not self.qtype_var.get().strip():
            self.qtype_var.set(result["qtype"])
        if result.get("title") and not self.title_var.get().strip():
            self.title_var.set(result["title"])
        if result.get("normalized_question"):
            normalized_question = normalize_blank_text(str(result["normalized_question"]))
            self.ocr_text.delete("1.0", tk.END)
            self.ocr_text.insert(tk.END, normalized_question)

        answer = result.get("answer", "").strip()
        if not answer:
            answer = "无法判断：AI 没有拿到足够的具体题干、题干图片、答案图片或 OCR 文字。请补充题目信息后重新解析。"
        existing_answer = self.answer_text.get("1.0", tk.END).strip()
        if not existing_answer or self.selected_answer_image_path or existing_answer.startswith("无法判断"):
            self.answer_text.delete("1.0", tk.END)
            self.answer_text.insert(tk.END, answer)
        if result.get("mistake_reason") and not self.reason_text.get("1.0", tk.END).strip():
            self.reason_text.insert(tk.END, result["mistake_reason"])
        if result.get("analysis"):
            self.solution_text.delete("1.0", tk.END)
            self.solution_text.insert(tk.END, result["analysis"])

        self.ai_card_front = result.get("card_front", "")
        self.ai_card_back = result.get("card_back", "") or "\n\n".join(
            [
                "正确答案：\n" + answer,
                "解题思路：\n" + result.get("analysis", "").strip(),
                "错误原因：\n" + result.get("mistake_reason", "").strip(),
            ]
        ).strip()
        self.ai_analysis_text = result.get("analysis", "")
        meta = {
            "recognition_source": "ai_analysis",
            "normalized_question": normalize_blank_text(result.get("normalized_question", "")),
            "choices": result.get("choices", []),
            "blanks": result.get("blanks", []),
            "code_template": result.get("code_template", ""),
            "subject": result.get("subject", ""),
            "qtype": result.get("qtype", ""),
            "title": result.get("title", ""),
        }
        self.structured_meta_cache.update({key: value for key, value in meta.items() if value not in ("", None, [], {})})

    def save_knowledge_point_from_ai(self, name: str, keywords: str) -> None:
        if not name:
            return
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO knowledge_points (user_id, name, keywords, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, name) DO UPDATE SET
                keywords = CASE
                    WHEN excluded.keywords = '' THEN knowledge_points.keywords
                    ELSE excluded.keywords
                END
            """,
            (self.user_id, name, keywords, datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
        conn.close()

    def show_image_preview(self, path: str | Path, label: ttk.Label, attr_name: str, max_size=(260, 220)) -> None:
        path = Path(path)
        if not path.exists():
            setattr(self, attr_name, None)
            label.configure(text="图片不存在", image="")
            return

        if Image is None or ImageTk is None:
            label.configure(text=f"已选择图片：{path.name}", image="")
            return

        try:
            image = Image.open(path)
            image.thumbnail(max_size)
            photo = ImageTk.PhotoImage(image)
            setattr(self, attr_name, photo)
            label.configure(image=photo, text="")
        except Exception:
            setattr(self, attr_name, None)
            label.configure(text=f"无法预览：{path.name}", image="")

    def classify_text(self, text: str) -> int:
        normalized = text.lower()
        for row in self.get_knowledge_points():
            if row["name"] == UNCATEGORIZED_NAME:
                continue
            keywords = split_keywords(row["keywords"] or "")
            if any(keyword and keyword in normalized for keyword in keywords):
                return int(row["id"])
        return self.get_uncategorized_id()

    def auto_classify_current_form(self) -> None:
        text = "\n".join(
            [
                self.subject_var.get(),
                self.qtype_var.get(),
                self.title_var.get(),
                self.reason_text.get("1.0", tk.END),
                self.answer_text.get("1.0", tk.END),
                self.solution_text.get("1.0", tk.END),
                self.ocr_text.get("1.0", tk.END),
            ]
        )
        kp_id = self.classify_text(text)
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT name FROM knowledge_points WHERE user_id = ? AND id = ?", (self.user_id, kp_id))
        row = cur.fetchone()
        conn.close()
        if row:
            self.knowledge_var.set(row["name"])

    def build_card_text(self, title: str, ocr: str, answer: str, solution: str, reason: str) -> tuple[str, str]:
        normalized_ocr = normalize_blank_text(ocr)
        front_parts = [title.strip()]
        if normalized_ocr.strip():
            front_parts.append("图片识别文字：\n" + normalized_ocr.strip())
        back_parts = []
        if answer.strip():
            back_parts.append("正确答案：\n" + answer.strip())
        if solution.strip():
            back_parts.append("解题思路：\n" + solution.strip())
        if reason.strip():
            back_parts.append("错误原因：\n" + reason.strip())
        return "\n\n".join(front_parts), "\n\n".join(back_parts) or "暂无答案或解析"

    def build_structured_meta(
        self,
        *,
        subject: str,
        qtype: str,
        title: str,
        ocr: str,
        answer: str,
        solution: str,
    ) -> dict:
        meta = dict(self.structured_meta_cache or {})
        normalized_question = normalize_blank_text(str(meta.get("normalized_question") or ocr or title))
        meta["normalized_question"] = normalized_question
        meta.setdefault("subject", subject)
        meta.setdefault("qtype", qtype)
        meta.setdefault("title", title)
        if "填空" in qtype or looks_like_fill_blank(normalized_question, qtype):
            meta["qtype"] = qtype or "填空题"
            meta["blanks"] = meta.get("blanks") or ["______"]
            meta["choices"] = []
        elif "代码" in qtype or looks_like_code_question("\n".join([title, ocr, answer, solution]), qtype):
            meta["qtype"] = qtype or "代码题"
            meta["code_template"] = meta.get("code_template") or self.extract_code_template("\n".join([ocr, title]))
            meta["choices"] = []
        elif "选择" not in qtype and "判断" not in qtype:
            meta["choices"] = meta.get("choices") or []
        meta["answer"] = answer
        meta["analysis"] = solution
        return meta

    def extract_code_template(self, text: str) -> str:
        lines = text.splitlines()
        code_lines = []
        capture = False
        markers = ("import ", "from ", "def ", "for ", "while ", "if ", "print(", "input(", "np.", "return ")
        for line in lines:
            stripped = line.strip()
            if any(stripped.startswith(marker) or marker in stripped for marker in markers):
                capture = True
            if capture:
                code_lines.append(line)
        return "\n".join(code_lines).strip()

    def insert_wrong_question_record(
        self,
        *,
        subject: str,
        qtype: str,
        title: str,
        reason: str,
        answer: str,
        solution: str,
        level: str,
        image_path: str,
        answer_image_path: str,
        ocr: str,
        answer_ocr: str,
        kp_id: int,
        card_front: str,
        card_back: str,
        ai_analysis: str,
        structured_meta: str,
    ) -> int:
        created_at = date.today().isoformat()
        next_review = calculate_next_review(level)
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO wrong_questions
            (user_id, subject, qtype, title, mistake_reason, correct_answer, solution, level,
             created_at, next_review, image_path, answer_image_path, ocr_text, answer_ocr_text,
             knowledge_point_id, card_front, card_back, ai_analysis, structured_meta)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                self.user_id,
                subject,
                qtype,
                title,
                reason,
                answer,
                solution,
                level,
                created_at,
                next_review,
                image_path,
                answer_image_path,
                ocr,
                answer_ocr,
                kp_id,
                card_front,
                card_back,
                ai_analysis,
                structured_meta,
            ),
        )
        question_id = int(cur.lastrowid)
        conn.commit()
        conn.close()
        return question_id

    def add_question(self) -> None:
        subject = self.subject_var.get().strip()
        qtype = self.qtype_var.get().strip()
        title = self.title_var.get().strip()
        reason = self.reason_text.get("1.0", tk.END).strip()
        answer = self.answer_text.get("1.0", tk.END).strip()
        solution = self.solution_text.get("1.0", tk.END).strip()
        ocr = self.ocr_text.get("1.0", tk.END).strip()
        answer_ocr = answer if self.selected_answer_image_path else ""
        level = self.level_var.get().strip() or "一般"

        if not subject or not title:
            messagebox.showwarning("提示", "科目和题目标题不能为空。")
            return

        if self.knowledge_var.get().strip() in ("", UNCATEGORIZED_NAME):
            self.auto_classify_current_form()
        kp_id = self.knowledge_name_to_id(self.knowledge_var.get().strip()) or self.classify_text("\n".join([title, reason, solution, ocr]))
        generated_front, generated_back = self.build_card_text(title, ocr, answer, solution, reason)
        card_front = self.ai_card_front or generated_front
        card_back = self.ai_card_back or generated_back
        structured_meta = self.build_structured_meta(
            subject=subject,
            qtype=qtype,
            title=title,
            ocr=ocr,
            answer=answer,
            solution=solution,
        )
        self.insert_wrong_question_record(
            subject=subject,
            qtype=qtype,
            title=title,
            reason=reason,
            answer=answer,
            solution=solution,
            level=level,
            image_path=self.selected_image_path,
            answer_image_path=self.selected_answer_image_path,
            ocr=ocr,
            answer_ocr=answer_ocr,
            kp_id=kp_id,
            card_front=card_front,
            card_back=card_back,
            ai_analysis=self.ai_analysis_text,
            structured_meta=json.dumps(structured_meta, ensure_ascii=False),
        )

        messagebox.showinfo("成功", "错题已保存，并已生成闪卡。")
        self.clear_form()
        self.refresh_all()

    def clear_form(self) -> None:
        self.subject_var.set("")
        self.qtype_var.set("")
        self.title_var.set("")
        self.level_var.set("一般")
        self.selected_image_path = ""
        self.selected_answer_image_path = ""
        self.ai_card_front = ""
        self.ai_card_back = ""
        self.ai_analysis_text = ""
        self.structured_meta_cache = {}
        self.image_path_var.set("未选择图片")
        self.answer_image_path_var.set("未选择答案图片")
        self.preview_photo = None
        self.answer_preview_photo = None
        self.clear_image_canvas(self.preview_canvas, "暂无题干图片")
        self.clear_image_canvas(self.answer_preview_canvas, "暂无答案图片")
        self.reason_text.delete("1.0", tk.END)
        self.answer_text.delete("1.0", tk.END)
        self.solution_text.delete("1.0", tk.END)
        self.ocr_text.delete("1.0", tk.END)
        self.refresh_knowledge_combobox()

    def refresh_table(self) -> None:
        if not hasattr(self, "tree"):
            return
        self.search_var.set("")
        self.load_table(
            """
            SELECT q.id, q.subject, q.qtype, COALESCE(k.name, ?) AS knowledge, q.title,
                   q.level, q.created_at, q.next_review
            FROM wrong_questions q
            LEFT JOIN knowledge_points k ON q.knowledge_point_id = k.id
            WHERE q.user_id = ?
            ORDER BY q.id DESC
            """,
            (UNCATEGORIZED_NAME, self.user_id),
        )

    def load_table(self, sql: str, params: tuple) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(sql, params)
        rows = cur.fetchall()
        conn.close()
        for row in rows:
            self.tree.insert("", tk.END, values=tuple(row))

    def search_questions(self) -> None:
        keyword = self.search_var.get().strip()
        if not keyword:
            self.refresh_table()
            return
        like_word = f"%{keyword}%"
        self.load_table(
            """
            SELECT q.id, q.subject, q.qtype, COALESCE(k.name, ?) AS knowledge, q.title,
                   q.level, q.created_at, q.next_review
            FROM wrong_questions q
            LEFT JOIN knowledge_points k ON q.knowledge_point_id = k.id
            WHERE q.user_id = ?
              AND (
                q.subject LIKE ? OR q.qtype LIKE ? OR q.title LIKE ?
                OR q.mistake_reason LIKE ? OR q.correct_answer LIKE ? OR q.solution LIKE ?
                OR q.ocr_text LIKE ? OR q.answer_ocr_text LIKE ? OR q.ai_analysis LIKE ?
                OR k.name LIKE ?
              )
            ORDER BY q.id DESC
            """,
            (
                UNCATEGORIZED_NAME,
                self.user_id,
                like_word,
                like_word,
                like_word,
                like_word,
                like_word,
                like_word,
                like_word,
                like_word,
                like_word,
                like_word,
            ),
        )

    def get_selected_id(self) -> int | None:
        selected = self.tree.selection()
        if not selected:
            return None
        values = self.tree.item(selected[0], "values")
        return int(values[0])

    def show_detail(self, _event=None) -> None:
        question_id = self.get_selected_id()
        if question_id is None:
            return

        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            SELECT q.*, COALESCE(k.name, ?) AS knowledge
            FROM wrong_questions q
            LEFT JOIN knowledge_points k ON q.knowledge_point_id = k.id
            WHERE q.user_id = ? AND q.id = ?
            """,
            (UNCATEGORIZED_NAME, self.user_id, question_id),
        )
        row = cur.fetchone()
        conn.close()
        if not row:
            return
        detail_meta = safe_json_loads(row["structured_meta"] if "structured_meta" in row.keys() else "", {})
        normalized_question = normalize_blank_text(str(detail_meta.get("normalized_question") or ""))
        recognition_source = str(detail_meta.get("recognition_source") or "")

        detail = f"""编号：{row['id']}
科目：{row['subject']}
题型：{row['qtype'] or ''}
知识点：{row['knowledge']}
题目标题：{row['title']}
掌握程度：{row['level']}
添加日期：{row['created_at']}
下次复习：{row['next_review']}

错误原因：
{row['mistake_reason'] or ''}

正确答案：
{row['correct_answer'] or ''}

解题思路：
{row['solution'] or ''}

OCR 文字：
{row['ocr_text'] or ''}

答案图片 OCR：
{row['answer_ocr_text'] or ''}

AI 解析：
{row['ai_analysis'] or ''}

结构化题干：
{normalized_question}

识别来源：
{recognition_source}
"""
        self.detail_text.delete("1.0", tk.END)
        self.detail_text.insert(tk.END, detail)
        if row["image_path"]:
            self.show_image_preview(row["image_path"], self.detail_image_label, "detail_photo", max_size=(240, 210))
        elif row["answer_image_path"]:
            self.show_image_preview(row["answer_image_path"], self.detail_image_label, "detail_photo", max_size=(240, 210))
        else:
            self.detail_photo = None
            self.detail_image_label.configure(text="暂无图片", image="")

    def delete_selected(self) -> None:
        question_id = self.get_selected_id()
        if question_id is None:
            messagebox.showwarning("提示", "请先选中一条错题记录。")
            return
        if not messagebox.askyesno("确认删除", f"确定删除编号为 {question_id} 的错题吗？"):
            return

        conn = get_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM review_logs WHERE user_id = ? AND question_id = ?", (self.user_id, question_id))
        cur.execute("DELETE FROM wrong_questions WHERE user_id = ? AND id = ?", (self.user_id, question_id))
        conn.commit()
        conn.close()

        self.detail_text.delete("1.0", tk.END)
        self.detail_photo = None
        self.detail_image_label.configure(text="暂无图片", image="")
        self.refresh_all()

    def refresh_review_table(self) -> None:
        if not hasattr(self, "review_tree"):
            return
        for item in self.review_tree.get_children():
            self.review_tree.delete(item)
        today = date.today().isoformat()
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            SELECT q.id, q.subject, COALESCE(k.name, ?) AS knowledge, q.title, q.level, q.next_review
            FROM wrong_questions q
            LEFT JOIN knowledge_points k ON q.knowledge_point_id = k.id
            WHERE q.user_id = ? AND q.next_review <= ?
            ORDER BY q.next_review ASC, q.id ASC
            """,
            (UNCATEGORIZED_NAME, self.user_id, today),
        )
        rows = cur.fetchall()
        conn.close()
        for row in rows:
            self.review_tree.insert("", tk.END, values=tuple(row))

    def load_flash_cards(self) -> None:
        if not hasattr(self, "flash_text"):
            return
        today = date.today().isoformat()
        conn = get_connection()
        cur = conn.cursor()

        cur.execute(
            """
            SELECT q.*, COALESCE(k.name, ?) AS knowledge
            FROM wrong_questions q
            LEFT JOIN knowledge_points k ON q.knowledge_point_id = k.id
            WHERE q.user_id = ? AND q.next_review <= ?
            ORDER BY q.next_review ASC, q.id ASC
            """,
            (UNCATEGORIZED_NAME, self.user_id, today),
        )
        self.flash_cards = cur.fetchall()
        self.flash_mode = "due"

        if not self.flash_cards:
            cur.execute(
                """
                SELECT q.*, COALESCE(k.name, ?) AS knowledge
                FROM wrong_questions q
                LEFT JOIN knowledge_points k ON q.knowledge_point_id = k.id
                WHERE q.user_id = ?
                ORDER BY q.created_at DESC, q.id DESC
                """,
                (UNCATEGORIZED_NAME, self.user_id),
            )
            self.flash_cards = cur.fetchall()
            self.flash_mode = "all"

        conn.close()
        self.flash_index = 0
        self.flash_showing_answer = False
        self.flash_current_recorded = False
        self.render_flash_card()

    def get_flash_front_text(self, card: sqlite3.Row) -> str:
        meta = self.get_card_meta(card)
        normalized = normalize_blank_text(str(meta.get("normalized_question") or ""))
        if normalized:
            return normalized
        return card["card_front"] or self.build_card_text(
            card["title"], card["ocr_text"] or "", card["correct_answer"] or "", card["solution"] or "", card["mistake_reason"] or ""
        )[0]

    def get_flash_back_text(self, card: sqlite3.Row) -> str:
        return card["card_back"] or self.build_card_text(
            card["title"], card["ocr_text"] or "", card["correct_answer"] or "", card["solution"] or "", card["mistake_reason"] or ""
        )[1]

    def get_card_meta(self, card: sqlite3.Row) -> dict:
        return safe_json_loads(card["structured_meta"] if "structured_meta" in card.keys() else "", {})

    def is_fill_blank_card(self, card: sqlite3.Row) -> bool:
        meta = self.get_card_meta(card)
        qtype = str(meta.get("qtype") or card["qtype"] or "")
        text = "\n".join([str(meta.get("normalized_question") or ""), card["title"] or "", card["ocr_text"] or ""])
        return "填空" in qtype or bool(meta.get("blanks")) or looks_like_fill_blank(text, qtype)

    def is_code_card(self, card: sqlite3.Row) -> bool:
        meta = self.get_card_meta(card)
        qtype = str(meta.get("qtype") or card["qtype"] or "")
        text = "\n".join([str(meta.get("normalized_question") or ""), str(meta.get("code_template") or ""), card["title"] or "", card["ocr_text"] or ""])
        return "代码" in qtype or looks_like_code_question(text, qtype)

    def detect_flash_choices(self, card: sqlite3.Row) -> list[tuple[str, str]]:
        if self.is_fill_blank_card(card) or self.is_code_card(card):
            return []
        meta = self.get_card_meta(card)
        meta_choices = meta.get("choices")
        if isinstance(meta_choices, list):
            choices = []
            for item in meta_choices:
                if isinstance(item, dict):
                    label = str(item.get("label", "")).strip()
                    text = str(item.get("text", "")).strip()
                    if label and text:
                        choices.append((label, f"{label}. {text}"))
            if len(choices) >= 2:
                return choices
        qtype = (card["qtype"] or "").lower()
        text = "\n".join(
            [
                card["title"] or "",
                card["ocr_text"] or "",
                card["card_front"] or "",
            ]
        )
        choices: list[tuple[str, str]] = []
        seen: set[str] = set()
        for line in text.splitlines():
            cleaned = line.strip()
            if not cleaned:
                continue
            match = re.match(r"^[○〇0O]?\s*([A-Ha-h])\s*[\.．、,，:：\)\]）-]?\s*(.+)$", cleaned)
            if match:
                key = match.group(1).upper()
                option_text = match.group(2).strip()
                option_text = re.sub(r"^[A-Ha-h]\s*[\.．、,，:：\)\]）-]?\s*", "", option_text).strip()
                if key not in seen and option_text:
                    seen.add(key)
                    choices.append((key, f"{key}. {option_text}"))
        if len(choices) >= 2:
            return choices

        normalized = text.replace(" ", "")
        if "判断" in qtype or ("正确" in normalized and "错误" in normalized and ("()" in normalized or "（）" in normalized)):
            return [("正确", "正确"), ("错误", "错误")]
        return []

    def render_flash_choice_options(self, card: sqlite3.Row) -> None:
        for child in self.flash_options_frame.winfo_children():
            child.destroy()
        self.flash_current_choices = []
        self.flash_choice_var.set("")
        self.flash_code_box.pack_forget()

        if self.flash_showing_answer:
            self.flash_options_frame.pack_forget()
            self.flash_answer_box.pack_forget()
            self.flash_code_box.pack_forget()
            return

        if self.is_code_card(card):
            self.flash_options_frame.pack_forget()
            self.flash_answer_box.pack_forget()
            self.flash_code_box.pack(fill="both", pady=(12, 0), before=self.flash_feedback_label)
            meta = self.get_card_meta(card)
            template = str(meta.get("code_template") or self.extract_code_template(card["ocr_text"] or card["title"] or ""))
            if template and not self.flash_code_input.get("1.0", tk.END).strip():
                self.flash_code_input.insert(tk.END, template)
            return

        choices = self.detect_flash_choices(card)
        self.flash_current_choices = choices
        if choices:
            self.flash_answer_box.pack_forget()
            self.flash_code_box.pack_forget()
            self.flash_options_frame.pack(fill="x", pady=(12, 0), before=self.flash_feedback_label)
            for value, label in choices:
                ttk.Radiobutton(
                    self.flash_options_frame,
                    text=label,
                    variable=self.flash_choice_var,
                    value=value,
                ).pack(anchor="w", pady=4)
        else:
            self.flash_options_frame.pack_forget()
            self.flash_code_box.pack_forget()
            self.flash_answer_box.pack(fill="x", pady=(12, 0), before=self.flash_feedback_label)

    def render_flash_card(self) -> None:
        self.flash_text.configure(state="normal")
        self.flash_text.delete("1.0", tk.END)
        if not self.flash_cards:
            self.flash_status_var.set("暂无闪卡")
            self.flash_text.insert(tk.END, "还没有保存过错题。添加错题后，这里会自动生成闪卡。")
            self.flash_text.configure(state="disabled")
            self.flash_answer_input.configure(state="normal")
            self.flash_answer_input.delete("1.0", tk.END)
            self.flash_answer_input.configure(state="disabled")
            self.flash_options_frame.pack_forget()
            self.flash_code_box.pack_forget()
            self.flash_answer_box.pack(fill="x", pady=(12, 0), before=self.flash_feedback_label)
            self.flash_feedback_var.set("添加错题后，这里会变成答题式复习。")
            self.flash_photo = None
            self.flash_image_label.configure(text="暂无图片", image="")
            return

        card = self.flash_cards[self.flash_index]
        self.flash_code_input.delete("1.0", tk.END)
        self.flash_stdin_input.delete("1.0", tk.END)
        self.flash_run_output.delete("1.0", tk.END)
        side = "解析" if self.flash_showing_answer else "答题"
        mode_text = "到期复习" if self.flash_mode == "due" else "自由复习"
        self.flash_status_var.set(f"{mode_text}  ·  {self.flash_index + 1} / {len(self.flash_cards)}  ·  {side}  ·  {card['knowledge']}")
        if self.flash_showing_answer:
            text = self.get_flash_back_text(card)
        else:
            text = self.get_flash_front_text(card)
        self.flash_text.insert(tk.END, text)
        self.flash_text.configure(state="disabled")

        self.render_flash_choice_options(card)
        self.flash_answer_input.configure(state="normal")
        if not self.flash_showing_answer and not self.flash_current_choices:
            self.flash_answer_input.focus_set()
        flash_image = card["answer_image_path"] if self.flash_showing_answer and card["answer_image_path"] else card["image_path"]
        if flash_image:
            self.show_image_preview(flash_image, self.flash_image_label, "flash_photo", max_size=(260, 220))
        else:
            self.flash_photo = None
            self.flash_image_label.configure(text="暂无图片", image="")

    def flip_flash_card(self) -> None:
        if not self.flash_cards:
            return
        self.flash_showing_answer = not self.flash_showing_answer
        self.render_flash_card()

    def normalize_quiz_answer(self, text: str) -> str:
        text = text.strip().lower()
        text = re.sub(r"^(正确答案|答案|answer)\s*[:：]\s*", "", text)
        text = text.replace("，", ",").replace("。", ".").replace("；", ";").replace("：", ":")
        text = re.sub(r"\s+", "", text)
        text = re.sub(r"[`'\"“”‘’()\[\]{}<>《》、,.;:!?！？]", "", text)
        return text

    def extract_choice_tokens(self, text: str) -> set[str]:
        tokens = set()
        for match in re.finditer(r"(?<![A-Za-z])([A-Ha-h])(?![A-Za-z])", text):
            tokens.add(match.group(1).upper())
        return tokens

    def answer_matches(self, user_answer: str, correct_answer: str) -> bool:
        user_clean = self.normalize_quiz_answer(user_answer)
        correct_clean = self.normalize_quiz_answer(correct_answer)
        if not user_clean or not correct_clean:
            return False

        user_choices = self.extract_choice_tokens(user_answer)
        correct_choices = self.extract_choice_tokens(correct_answer)
        if correct_choices:
            return bool(user_choices) and user_choices == correct_choices

        user_numbers = re.findall(r"[-+]?\d+(?:\.\d+)?", user_answer)
        correct_numbers = re.findall(r"[-+]?\d+(?:\.\d+)?", correct_answer)
        if len(user_numbers) == 1 and user_numbers == correct_numbers:
            return True

        if user_clean == correct_clean:
            return True
        return False

    def get_standard_answer_for_quiz(self, card: sqlite3.Row) -> str:
        answer = (card["correct_answer"] or "").strip()
        if answer:
            return self.extract_standard_answer_text(answer)
        answer_ocr = (card["answer_ocr_text"] or "").strip()
        if answer_ocr:
            return self.extract_standard_answer_text(answer_ocr)
        return ""

    def extract_standard_answer_text(self, text: str) -> str:
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            match = re.match(r"^(?:正确答案|答案|answer)\s*[:：]\s*(.+)$", stripped, flags=re.IGNORECASE)
            if match:
                return match.group(1).strip()
            if not stripped.startswith(("解析", "解题", "错误原因", "思路")):
                return stripped
        return text.strip()

    def selected_choice_label_matches(self, selected_value: str, standard_answer: str) -> bool:
        if not selected_value or not standard_answer:
            return False
        label = ""
        for value, choice_label in self.flash_current_choices:
            if value == selected_value:
                label = choice_label
                break
        if not label:
            return False
        standard_clean = self.normalize_quiz_answer(self.extract_standard_answer_text(standard_answer))
        label_clean = self.normalize_quiz_answer(label)
        value_clean = self.normalize_quiz_answer(selected_value)
        label_without_value = label_clean
        if value_clean and label_without_value.startswith(value_clean):
            label_without_value = label_without_value[len(value_clean):]
        return bool(standard_clean) and (standard_clean == label_without_value or standard_clean in label_without_value)

    def run_flash_code(self) -> None:
        code = self.flash_code_input.get("1.0", tk.END).strip()
        stdin_text = self.flash_stdin_input.get("1.0", tk.END)
        self.flash_run_output.delete("1.0", tk.END)
        if not code:
            self.flash_run_output.insert(tk.END, "请先输入 Python 代码。")
            return
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                script_path = Path(tmpdir) / "answer.py"
                script_path.write_text(code, encoding="utf-8")
                result = subprocess.run(
                    [sys.executable, str(script_path)],
                    input=stdin_text,
                    text=True,
                    capture_output=True,
                    timeout=5,
                    cwd=tmpdir,
                )
            output_parts = [f"退出码：{result.returncode}"]
            if result.stdout:
                output_parts.append("stdout:\n" + result.stdout.strip())
            if result.stderr:
                output_parts.append("stderr:\n" + result.stderr.strip())
            self.flash_run_output.insert(tk.END, "\n\n".join(output_parts))
        except subprocess.TimeoutExpired:
            self.flash_run_output.insert(tk.END, "运行超时：代码超过 5 秒未结束，已停止。")
        except Exception as exc:
            self.flash_run_output.insert(tk.END, f"运行失败：{exc}")

    def submit_flash_answer(self):
        if not self.flash_cards:
            return "break"
        card = self.flash_cards[self.flash_index]
        if self.is_code_card(card):
            self.flash_showing_answer = True
            self.flash_feedback_var.set("代码题不自动判定。可运行代码查看输出，再手动标记掌握程度。")
            self.render_flash_card()
            return "break"
        if self.flash_current_choices:
            user_answer = self.flash_choice_var.get().strip()
        else:
            user_answer = self.flash_answer_input.get("1.0", tk.END).strip()
        if not user_answer:
            self.flash_feedback_var.set("请先选择或填写答案，再提交。")
            return "break"

        standard_answer = self.get_standard_answer_for_quiz(card)
        if not standard_answer:
            self.flash_showing_answer = True
            self.flash_feedback_var.set("这张卡没有标准答案，先看解析，再用右侧按钮手动标记掌握程度。")
            self.render_flash_card()
            return "break"

        is_correct = self.answer_matches(user_answer, standard_answer)
        if self.flash_current_choices and not is_correct:
            is_correct = self.selected_choice_label_matches(user_answer, standard_answer)

        if is_correct:
            self.record_flash_result(card, "熟练")
            self.advance_flash_card("答对了，已进入下一题。")
        else:
            self.record_flash_result(card, "不会")
            self.flash_showing_answer = True
            self.flash_feedback_var.set("答错了。已安排 1 天后复习，先看解析和正确答案。")
            self.render_flash_card()
        return "break"

    def reveal_flash_answer(self) -> None:
        if not self.flash_cards:
            return
        card = self.flash_cards[self.flash_index]
        self.record_flash_result(card, "不会")
        self.flash_showing_answer = True
        self.flash_feedback_var.set("已记为不会，并安排 1 天后复习。")
        self.render_flash_card()

    def record_flash_result(self, card: sqlite3.Row, level: str) -> None:
        if self.flash_current_recorded:
            return
        next_review = calculate_next_review(level)
        now = datetime.now().isoformat(timespec="seconds")

        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "UPDATE wrong_questions SET level = ?, next_review = ? WHERE user_id = ? AND id = ?",
            (level, next_review, self.user_id, card["id"]),
        )
        cur.execute(
            """
            INSERT INTO review_logs (user_id, question_id, reviewed_at, result_level, next_review)
            VALUES (?, ?, ?, ?, ?)
            """,
            (self.user_id, card["id"], now, level, next_review),
        )
        conn.commit()
        conn.close()
        self.flash_current_recorded = True

    def advance_flash_card(self, feedback: str | None = None) -> None:
        if not self.flash_cards:
            return
        del self.flash_cards[self.flash_index]
        if self.flash_index >= len(self.flash_cards):
            self.flash_index = 0
        self.flash_showing_answer = False
        self.flash_current_recorded = False
        self.flash_answer_input.configure(state="normal")
        self.flash_answer_input.delete("1.0", tk.END)
        if self.flash_cards:
            self.flash_feedback_var.set(feedback or "输入答案后提交；客观题会自动判断，主观题可手动标记。")
        else:
            self.flash_feedback_var.set(feedback or "本轮卡片已完成。")
        self.render_flash_card()
        self.refresh_table()
        self.refresh_review_table()
        self.refresh_stats()

    def review_current_card(self, level: str) -> None:
        if not self.flash_cards:
            return
        card = self.flash_cards[self.flash_index]
        self.record_flash_result(card, level)
        self.advance_flash_card(f"已记为{level}，进入下一题。")

    def refresh_stats(self) -> None:
        if not hasattr(self, "stats_text"):
            return
        today = date.today().isoformat()
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) AS total FROM wrong_questions WHERE user_id = ?", (self.user_id,))
        total = cur.fetchone()["total"]
        cur.execute("SELECT COUNT(*) AS total FROM wrong_questions WHERE user_id = ? AND next_review <= ?", (self.user_id, today))
        due_count = cur.fetchone()["total"]
        cur.execute(
            """
            SELECT COALESCE(k.name, ?) AS knowledge, COUNT(*) AS count
            FROM wrong_questions q
            LEFT JOIN knowledge_points k ON q.knowledge_point_id = k.id
            WHERE q.user_id = ?
            GROUP BY COALESCE(k.name, ?)
            ORDER BY count DESC
            """,
            (UNCATEGORIZED_NAME, self.user_id, UNCATEGORIZED_NAME),
        )
        knowledge_rows = cur.fetchall()
        cur.execute(
            "SELECT level, COUNT(*) AS count FROM wrong_questions WHERE user_id = ? GROUP BY level ORDER BY count DESC",
            (self.user_id,),
        )
        level_rows = cur.fetchall()
        cur.execute("SELECT COUNT(*) AS total FROM review_logs WHERE user_id = ?", (self.user_id,))
        review_count = cur.fetchone()["total"]
        conn.close()

        lines = [
            "【总体统计】",
            f"错题总数：{total}",
            f"今天需要复习：{due_count}",
            f"累计闪卡复习次数：{review_count}",
            "",
            "【按知识点统计】",
        ]
        if knowledge_rows:
            lines.extend([f"{row['knowledge']}: {row['count']} 道" for row in knowledge_rows])
        else:
            lines.append("暂无数据")
        lines.append("")
        lines.append("【按掌握程度统计】")
        if level_rows:
            lines.extend([f"{row['level'] or '未设置'}: {row['count']} 道" for row in level_rows])
        else:
            lines.append("暂无数据")

        self.stats_text.delete("1.0", tk.END)
        self.stats_text.insert(tk.END, "\n".join(lines))

    def get_export_rows(self) -> list[sqlite3.Row]:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            SELECT q.id, q.subject, q.qtype, COALESCE(k.name, ?) AS knowledge, q.title,
                   q.mistake_reason, q.correct_answer, q.solution, q.level, q.created_at,
                   q.next_review, q.image_path, q.answer_image_path, q.ocr_text, q.answer_ocr_text,
                   q.ai_analysis, q.structured_meta
            FROM wrong_questions q
            LEFT JOIN knowledge_points k ON q.knowledge_point_id = k.id
            WHERE q.user_id = ?
            ORDER BY q.id ASC
            """,
            (UNCATEGORIZED_NAME, self.user_id),
        )
        rows = cur.fetchall()
        conn.close()
        return rows

    def export_csv(self) -> None:
        rows = self.get_export_rows()
        if not rows:
            messagebox.showwarning("提示", "目前没有可以导出的错题。")
            return

        file_path = filedialog.asksaveasfilename(
            title="保存 CSV 文件",
            defaultextension=".csv",
            filetypes=[("CSV 文件", "*.csv")],
        )
        if not file_path:
            return

        headers = [
            "编号",
            "科目",
            "题型",
            "知识点",
            "题目标题",
            "错误原因",
            "正确答案",
            "解题思路",
            "掌握程度",
            "添加日期",
            "下次复习",
            "题干图片路径",
            "答案图片路径",
            "题干 OCR 文字",
            "答案 OCR 文字",
            "AI 解析",
            "结构化识别信息",
        ]
        with open(file_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            writer.writerows([tuple(row) for row in rows])
        messagebox.showinfo("成功", "CSV 文件已导出。")

    def export_word(self) -> None:
        rows = self.get_export_rows()
        if not rows:
            messagebox.showwarning("提示", "目前没有可以导出的错题。")
            return

        file_path = filedialog.asksaveasfilename(
            title="保存 Word 文件",
            defaultextension=".docx",
            filetypes=[("Word 文档", "*.docx")],
        )
        if not file_path:
            return

        self.write_word_document(Path(file_path), rows)
        messagebox.showinfo("成功", "Word 文件已导出。")

    def word_run(self, text: str, *, bold: bool = False, size: int | None = None) -> str:
        props = []
        if bold:
            props.append("<w:b/>")
        if size is not None:
            props.append(f'<w:sz w:val="{size}"/>')
        prop_xml = f"<w:rPr>{''.join(props)}</w:rPr>" if props else ""
        parts = []
        lines = str(text or "").splitlines() or [""]
        for index, line in enumerate(lines):
            if index:
                parts.append("<w:br/>")
            parts.append(f'<w:t xml:space="preserve">{xml_escape(line)}</w:t>')
        return f"<w:r>{prop_xml}{''.join(parts)}</w:r>"

    def word_paragraph(
        self,
        text: str = "",
        *,
        bold: bool = False,
        size: int | None = None,
        shade: str | None = None,
        border: bool = False,
        spacing_after: int = 120,
    ) -> str:
        props = [f'<w:spacing w:after="{spacing_after}"/>']
        if shade:
            props.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{shade}"/>')
        if border:
            props.append(
                '<w:pBdr>'
                '<w:top w:val="single" w:sz="8" w:space="4" w:color="D0D7DE"/>'
                '<w:left w:val="single" w:sz="8" w:space="4" w:color="D0D7DE"/>'
                '<w:bottom w:val="single" w:sz="8" w:space="4" w:color="D0D7DE"/>'
                '<w:right w:val="single" w:sz="8" w:space="4" w:color="D0D7DE"/>'
                "</w:pBdr>"
            )
        return f"<w:p><w:pPr>{''.join(props)}</w:pPr>{self.word_run(text, bold=bold, size=size)}</w:p>"

    def word_section(self, title: str, value: str, *, shade: str = "F6F8FA") -> list[str]:
        value = str(value or "").strip()
        if not value:
            return []
        return [
            self.word_paragraph(title, bold=True, size=24, shade="EAF2FF", border=True, spacing_after=40),
            self.word_paragraph(value, shade=shade, border=True, spacing_after=180),
        ]

    def word_separator(self) -> str:
        return (
            '<w:p><w:pPr><w:pBdr>'
            '<w:bottom w:val="single" w:sz="16" w:space="8" w:color="8C959F"/>'
            '</w:pBdr><w:spacing w:after="260"/></w:pPr></w:p>'
        )

    def write_word_document(self, file_path: Path, rows: list[sqlite3.Row]) -> None:
        body = [
            self.word_paragraph(APP_NAME + " 错题导出", bold=True, size=36),
            self.word_paragraph(f"导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}"),
            self.word_paragraph(f"错题数量：{len(rows)}"),
            self.word_paragraph(""),
        ]
        for index, row in enumerate(rows, start=1):
            meta_json = row["structured_meta"] if "structured_meta" in row.keys() else ""
            meta_data = safe_json_loads(meta_json, {})
            normalized_question = normalize_blank_text(str(meta_data.get("normalized_question") or row["ocr_text"] or row["title"] or ""))
            body.append(self.word_paragraph(f"{index}. {row['title'] or '未命名错题'}", bold=True, size=28))
            meta = f"科目：{row['subject'] or ''}    题型：{row['qtype'] or ''}    知识点：{row['knowledge'] or ''}    掌握：{row['level'] or ''}"
            body.append(self.word_paragraph(meta, shade="F0F3F6", border=True))
            body.append(self.word_paragraph(f"添加日期：{row['created_at'] or ''}    下次复习：{row['next_review'] or ''}", shade="F6F8FA", border=True))
            sections = [
                ("题干", normalized_question),
                ("正确答案", row["correct_answer"]),
                ("答案 OCR", row["answer_ocr_text"]),
                ("解题思路", row["solution"]),
                ("错误原因", row["mistake_reason"]),
                ("AI 解析", row["ai_analysis"]),
                ("原始识别文字", row["ocr_text"] if normalized_question != (row["ocr_text"] or "").strip() else ""),
                ("识别来源", meta_data.get("recognition_source", "")),
                ("题干图片路径", row["image_path"]),
                ("答案图片路径", row["answer_image_path"]),
            ]
            for title, value in sections:
                body.extend(self.word_section(title, value))
            body.append(self.word_separator())

        document_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    {''.join(body)}
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/>
    </w:sectPr>
  </w:body>
</w:document>
"""
        content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>
"""
        relationships = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>
"""
        with zipfile.ZipFile(file_path, "w", zipfile.ZIP_DEFLATED) as docx:
            docx.writestr("[Content_Types].xml", content_types)
            docx.writestr("_rels/.rels", relationships)
            docx.writestr("word/document.xml", document_xml)


if __name__ == "__main__":
    enable_high_dpi_awareness()
    init_database()
    root = tk.Tk()
    configure_root_window(root)
    auto_login = DEFAULT_USERNAME if "--desktop-auto-login" in sys.argv else None
    app = WrongBookApp(root, auto_login_username=auto_login)
    root.mainloop()
