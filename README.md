# Ignitestu

这是一个基于 Python 的本地桌面版复习本管理系统，名为 Ignitestu，适合作为课程大作业原型。程序使用 `tkinter` 构建界面，使用 `sqlite3` 保存本地数据，支持多用户登录、错题管理、图片 OCR、知识点自动归类、Flash Card 复习，以及可选的多模型 AI 解析。

## 功能

- 用户注册与登录
- 多用户数据隔离
- 添加、查看、搜索、删除错题
- 上传题干图片并预览
- 智能识别题干：本地 OCR 先识别，数学/公式乱码时可用视觉模型辅助结构化识别
- 批量导入题干图片，导入前可选择“自动归类 / 使用当前知识点 / 先放入未分类”
- 上传答案图片并 OCR 识别答案
- 自定义知识点与关键词
- 根据关键词自动归类知识点
- 多模型 AI 解析：自动填写科目、题型、知识点、答案、解析、错误原因和闪卡内容
- 今日复习提醒
- 交互式 Flash Card 复习：先答题，答对进入下一题，答错显示解析并安排后续复习
- 填空题自动显示横线空位；代码题可在闪卡中运行 Python 代码
- 数据统计
- 导出 CSV
- 导出 Word，题干、答案、解析分区显示

## 环境要求

- Python 3.10 或更高版本
- Windows、macOS 或 Linux 均可运行

## 安装依赖

进入项目目录后运行：

```bash
pip install -r requirements.txt
```

Windows 用户也可以直接双击：

```text
install_ocr_dependencies.bat
```

依赖包括：

- `Pillow`：图片预览
- `pytesseract`：连接本地 Tesseract OCR
- `openai`：用于访问 OpenAI-compatible 多模型接口

## OCR 说明

图片文字识别使用 `pytesseract`，它还需要电脑安装 Tesseract OCR 程序。

Windows 用户可安装：

https://github.com/UB-Mannheim/tesseract/wiki

如果暂时没有安装 Tesseract，程序仍然可以正常使用：可以上传图片、手动填写题目文字和答案文字，系统会继续根据你输入的文字进行知识点归类。

“智能识别题干”会先用本地 OCR。若识别结果疑似数学公式、矩阵、上下标或乱码较多，并且当前 AI 提供商支持图片输入，程序会尝试调用视觉模型生成结构化题干。填空位会统一整理成 `______`。

## 多模型 AI 设置

点击“添加错题”页面里的“AI 设置”，可以选择不同 AI 提供商：

- `OpenAI`：默认 Base URL 为 `https://api.openai.com/v1`，默认模型 `gpt-5.4-mini`
- `DeepSeek`：默认 Base URL 为 `https://api.deepseek.com`，默认模型 `deepseek-chat`
- `Gemini`：默认 Base URL 为 `https://generativelanguage.googleapis.com/v1beta/openai/`，默认模型 `gemini-2.5-flash`
- `豆包`：默认使用火山方舟 OpenAI-compatible 地址示例，模型名建议按控制台实际值填写
- `自定义`：填写任意 OpenAI-compatible Chat Completions 接口

API Key 默认只保存在本次程序运行内存中，不会写入数据库。关闭程序后需要重新输入，适合课堂展示和本地使用。

### 图片输入

支持图片的模型可以勾选“把题干图和答案图发送给模型”，AI 会直接看图分析题目和答案。

不支持图片的模型，例如 DeepSeek 默认按文本模型处理，程序会优先使用本地 OCR 得到的题干文字和答案文字，再把文字交给 AI 解析。数学、公式、矩阵题建议切换到支持图片输入的模型做“智能识别题干”。

### 环境变量

如果你不想每次手动输入，也可以提前设置环境变量：

```text
OPENAI_API_KEY
DEEPSEEK_API_KEY
GEMINI_API_KEY
ARK_API_KEY
WRONGBOOK_AI_API_KEY
WRONGBOOK_AI_PROVIDER
WRONGBOOK_AI_MODEL
WRONGBOOK_AI_BASE_URL
WRONGBOOK_AI_SEND_IMAGES
```

示例：

```powershell
$env:WRONGBOOK_AI_PROVIDER="DeepSeek"
$env:DEEPSEEK_API_KEY="你的 Key"
$env:WRONGBOOK_AI_MODEL="deepseek-chat"
```

## 运行

```bash
python wrongbook_demo.py
```

Windows 用户推荐双击：

```text
run_wrongbook.bat
```

第一次运行会自动创建 `wrongbook.db` 数据库和 `uploads` 图片目录。

## 使用建议

1. 先注册一个账号并登录。
2. 在“知识点管理”中添加知识点，例如“Python 列表”，关键词可写：`列表, list, append, 索引`。
3. 在“添加错题”中上传题干图片、答案图片，或手动填写文字。
4. 点击“智能识别题干”和“识别答案文字”，用 OCR 或视觉模型自动填充内容。
5. 如需一次导入多张题干图，先填写“科目”，再点击“批量导入题干图片”；系统会询问这些图片如何分类，然后逐张 OCR 并生成闪卡。
6. 点击“自动归类”，系统会根据关键词选择知识点。
7. 如需 AI 解析，先点“AI 设置”填入提供商、Key、模型名和 Base URL，再点击“AI 解析/归类”。
8. 保存错题后，在“闪卡复习”中作答；选择题点选项，填空题输入答案，代码题可运行 Python 代码查看输出。答错会显示解析并安排之后复习。

## 数据迁移

如果目录下已有旧版 `wrongbook.db`，程序启动时会自动补充新字段。旧错题会归入默认用户 `default_user`，避免历史数据丢失。
