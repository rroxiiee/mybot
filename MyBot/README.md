# MyBot

一个简单的 Telegram 文本聊天 bot。

它会把 Telegram 消息转发到你配置的 OpenAI 兼容 provider，并把回复发回 Telegram。第一版只支持文本聊天、单 chat 单 provider 切换、内存上下文。

## 功能

- `/start`
- `/providers`
- `/use <provider>`
- `/clear`
- 仅允许指定 `chat id` 使用
- 支持多个 provider
- 记录超时、HTTP 错误、非 JSON、异常返回格式

## 环境变量

复制 `.env.example` 为 `.env`，然后填写：

- `TELEGRAM_BOT_TOKEN`
- `ALLOWED_CHAT_IDS`
- `DEFAULT_PROVIDER`
- `HTTP_TIMEOUT_SECONDS`
- `MAX_CONTEXT_MESSAGES`
- `LOG_LEVEL`
- `PROVIDERS_JSON`

`PROVIDERS_JSON` 是一个 JSON 数组。`base_url` 建议直接写到 provider 实际使用的 API 前缀，例如很多兼容站点会用 `.../v1`。

## 本地运行

```bash
pip install -r requirements.txt
python app.py
```

## Zeabur 部署

- 项目类型选择 Python
- 安装依赖：`pip install -r requirements.txt`
- 启动命令：`python app.py`
- 在 Zeabur 环境变量中填写 `.env.example` 里的同名变量
- 这是 long polling 版本，不需要配置 Telegram webhook
