import logging
import sys
from typing import Optional

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import ConfigError, Settings, load_settings
from provider_client import ProviderClient, ProviderRequestError
from session_store import SessionStore


logger = logging.getLogger(__name__)


def configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        stream=sys.stdout,
    )
    logging.getLogger().setLevel(level)


def get_settings(context: ContextTypes.DEFAULT_TYPE) -> Settings:
    return context.application.bot_data["settings"]


def get_session_store(context: ContextTypes.DEFAULT_TYPE) -> SessionStore:
    return context.application.bot_data["session_store"]


def get_provider_client(context: ContextTypes.DEFAULT_TYPE) -> ProviderClient:
    return context.application.bot_data["provider_client"]


def get_chat_id(update: Update) -> Optional[int]:
    chat = update.effective_chat
    return chat.id if chat else None


async def reply_in_chunks(update: Update, text: str) -> None:
    message = update.effective_message
    if message is None:
        return

    max_chunk_size = 3500
    chunks = [text[i : i + max_chunk_size] for i in range(0, len(text), max_chunk_size)]
    for chunk in chunks or [""]:
        await message.reply_text(chunk)


async def ensure_authorized(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    settings = get_settings(context)
    chat_id = get_chat_id(update)
    if chat_id in settings.allowed_chat_ids:
        return True

    logger.warning(
        "Unauthorized Telegram access blocked. chat_id=%s user_id=%s",
        chat_id,
        getattr(update.effective_user, "id", None),
    )
    if update.effective_message:
        await update.effective_message.reply_text("未授权的 chat id，无法使用这个 bot。")
    return False


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_authorized(update, context):
        return

    settings = get_settings(context)
    session_store = get_session_store(context)
    chat_id = get_chat_id(update)
    if chat_id is None:
        logger.warning("Received /start with no chat_id. update_id=%s", update.update_id)
        return

    message = update.effective_message
    if message is None:
        return

    session = session_store.get_or_create_session(chat_id, settings.default_provider)
    text = (
        "你好，我已经准备好聊天了。\n"
        f"当前 provider: {session.current_provider}\n\n"
        "可用命令:\n"
        "/providers - 查看 provider 列表\n"
        "/use <provider> - 切换 provider\n"
        "/clear - 清空上下文"
    )
    await message.reply_text(text)


async def providers_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_authorized(update, context):
        return

    settings = get_settings(context)
    session_store = get_session_store(context)
    chat_id = get_chat_id(update)
    if chat_id is None:
        logger.warning("Received /providers with no chat_id. update_id=%s", update.update_id)
        return

    message = update.effective_message
    if message is None:
        return

    session = session_store.get_or_create_session(chat_id, settings.default_provider)
    lines = ["可用 providers:"]
    for provider_name in settings.provider_names:
        marker = " (当前)" if provider_name == session.current_provider else ""
        lines.append(f"- {provider_name}{marker}")

    await message.reply_text("\n".join(lines))


async def use_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_authorized(update, context):
        return

    settings = get_settings(context)
    session_store = get_session_store(context)
    chat_id = get_chat_id(update)
    if chat_id is None:
        logger.warning("Received /use with no chat_id. update_id=%s", update.update_id)
        return

    message = update.effective_message
    if message is None:
        return

    if not context.args:
        await message.reply_text("用法: /use <provider>")
        return

    provider_name = context.args[0].strip()
    if provider_name not in settings.providers:
        await message.reply_text(
            f"未找到 provider: {provider_name}\n可用项: {', '.join(settings.provider_names)}"
        )
        return

    session_store.set_current_provider(chat_id, provider_name, settings.default_provider)
    logger.info("Chat provider switched. chat_id=%s provider=%s", chat_id, provider_name)
    await message.reply_text(f"已切换到 provider: {provider_name}")


async def clear_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_authorized(update, context):
        return

    settings = get_settings(context)
    session_store = get_session_store(context)
    chat_id = get_chat_id(update)
    if chat_id is None:
        logger.warning("Received /clear with no chat_id. update_id=%s", update.update_id)
        return

    message = update.effective_message
    if message is None:
        return

    session_store.clear_messages(chat_id, settings.default_provider)
    logger.info("Chat context cleared. chat_id=%s", chat_id)
    await message.reply_text("当前 chat 的上下文已清空。")


async def chat_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_authorized(update, context):
        return

    message = update.effective_message
    if message is None or not message.text:
        return

    user_text = message.text.strip()
    if not user_text:
        return

    settings = get_settings(context)
    session_store = get_session_store(context)
    provider_client = get_provider_client(context)
    chat_id = get_chat_id(update)
    if chat_id is None:
        logger.warning("Received message with no chat_id. update_id=%s", update.update_id)
        return

    session = session_store.get_or_create_session(chat_id, settings.default_provider)
    provider = settings.providers.get(session.current_provider)
    if provider is None:
        logger.error(
            "Current provider missing from settings. chat_id=%s provider=%s fallback=%s",
            chat_id,
            session.current_provider,
            settings.default_provider,
        )
        session_store.set_current_provider(chat_id, settings.default_provider, settings.default_provider)
        provider = settings.providers[settings.default_provider]
        session = session_store.get_or_create_session(chat_id, settings.default_provider)

    outbound_messages = session_store.build_request_messages(
        chat_id=chat_id,
        user_text=user_text,
        default_provider=settings.default_provider,
    )

    logger.info(
        "Sending chat completion request. chat_id=%s provider=%s context_messages=%s",
        chat_id,
        provider.name,
        len(outbound_messages),
    )
    await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)

    try:
        assistant_text = await provider_client.send_chat(provider, outbound_messages)
    except ProviderRequestError as exc:
        logger.error(
            "Provider request failed. chat_id=%s provider=%s reason=%s",
            chat_id,
            provider.name,
            exc.user_message,
            exc_info=True,
        )
        await message.reply_text(f"当前 provider 调用失败：{exc.user_message}")
        return
    except Exception:
        logger.exception(
            "Unexpected provider error. chat_id=%s provider=%s",
            chat_id,
            provider.name,
        )
        await message.reply_text("发生了未预期错误，请稍后重试。")
        return

    session_store.record_exchange(
        chat_id=chat_id,
        user_text=user_text,
        assistant_text=assistant_text,
        default_provider=settings.default_provider,
    )
    logger.info(
        "Chat completion succeeded. chat_id=%s provider=%s reply_length=%s",
        chat_id,
        provider.name,
        len(assistant_text),
    )
    await reply_in_chunks(update, assistant_text)


async def telegram_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    error = context.error
    if error is None:
        logger.error("Unhandled Telegram handler error without exception object. update=%s", update)
        return

    logger.error(
        "Unhandled Telegram handler error. update=%s error=%s",
        update,
        error,
        exc_info=(type(error), error, error.__traceback__),
    )


async def post_init(application: Application) -> None:
    settings: Settings = application.bot_data["settings"]
    application.bot_data["provider_client"] = ProviderClient(
        timeout_seconds=settings.http_timeout_seconds,
        logger_name="provider_client",
    )
    logger.info(
        "Bot initialized. providers=%s default_provider=%s allowed_chat_ids=%s",
        ",".join(settings.provider_names),
        settings.default_provider,
        sorted(settings.allowed_chat_ids),
    )


async def post_shutdown(application: Application) -> None:
    provider_client: Optional[ProviderClient] = application.bot_data.get("provider_client")
    if provider_client is not None:
        await provider_client.aclose()
    logger.info("Bot shutdown complete.")


def build_application(settings: Settings) -> Application:
    application = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .concurrent_updates(False)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    application.bot_data["settings"] = settings
    application.bot_data["session_store"] = SessionStore(
        max_context_messages=settings.max_context_messages
    )

    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("providers", providers_command))
    application.add_handler(CommandHandler("use", use_command))
    application.add_handler(CommandHandler("clear", clear_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat_message))
    application.add_error_handler(telegram_error_handler)

    return application


def main() -> None:
    configure_logging("INFO")
    try:
        settings = load_settings()
    except ConfigError as exc:
        logger.error("Configuration error: %s", exc)
        raise SystemExit(1) from exc

    configure_logging(settings.log_level)
    application = build_application(settings)
    application.run_polling(drop_pending_updates=False, allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
