# Telegram Bot 接入（Polling）

## 目标

- Telegram 与本地 AI 助手互通（收发消息）
- 会话历史落库并在重启后保持同步
- 支持 `/clear` 清除会话上下文
- 先使用 polling，无需内网穿透和 webhook

## 1) 配置 Token

在项目根目录 `.env` 添加：

```env
TELEGRAM_BOT_TOKEN=<你的 bot token>
```

## 2) 启动后端 API

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 3) 启动 Telegram Polling Bridge

另开一个终端：

```bash
python -m app.telegram_bot_polling
```

看到 `Telegram polling bridge started.` 即表示桥接层在监听消息。

## 4) Telegram 侧使用

- `/start`：显示帮助
- `/clear`：清空当前 chat 的历史上下文
- 普通文本：直接进入 AI 聊天
- 图片：桥接层会转成“图片消息 + caption + file_id”的结构化文本再交给 AI
- 语音：桥接层会转成“语音消息 + file_id + 时长”的结构化文本；当前默认不自动转写，AI 会先提示用户补文字

## 5) 同步说明

- 历史存储在 SQLite `app_kv`，按 `chat_id` 隔离。
- 同一个 Telegram chat 的上下文在 bot 重启后仍可延续。

## 6) 后续增强建议

- 加入语音转写（Whisper/ASR）后，将语音先转文字再喂给 `run_chat_completion`。
- 加入图片理解（Vision）后，将 `file_id` 下载并送到视觉模型。
- 增加白名单 chat_id，避免陌生人调用。
