import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    base_url: str
    api_key: str
    model: str
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    allowed_chat_ids: set[int]
    providers: dict[str, ProviderConfig]
    provider_names: list[str]
    default_provider: str
    http_timeout_seconds: float
    max_context_messages: int
    log_level: str


def load_settings() -> Settings:
    env = _load_environment()

    telegram_bot_token = _read_required_env(env, "TELEGRAM_BOT_TOKEN")
    allowed_chat_ids = _parse_allowed_chat_ids(_read_required_env(env, "ALLOWED_CHAT_IDS"))
    providers = _parse_providers(_read_required_env(env, "PROVIDERS_JSON"))
    provider_names = list(providers.keys())

    default_provider = env.get("DEFAULT_PROVIDER", "").strip()
    if not default_provider:
        default_provider = provider_names[0]
    if default_provider not in providers:
        raise ConfigError(f"DEFAULT_PROVIDER 不存在: {default_provider}")

    http_timeout_seconds = _parse_float_env(env, "HTTP_TIMEOUT_SECONDS", default=60.0)
    if http_timeout_seconds <= 0:
        raise ConfigError("HTTP_TIMEOUT_SECONDS 必须大于 0")

    max_context_messages = _parse_int_env(env, "MAX_CONTEXT_MESSAGES", default=12)
    if max_context_messages <= 0:
        raise ConfigError("MAX_CONTEXT_MESSAGES 必须大于 0")

    log_level = env.get("LOG_LEVEL", "INFO").strip().upper() or "INFO"

    return Settings(
        telegram_bot_token=telegram_bot_token,
        allowed_chat_ids=allowed_chat_ids,
        providers=providers,
        provider_names=provider_names,
        default_provider=default_provider,
        http_timeout_seconds=http_timeout_seconds,
        max_context_messages=max_context_messages,
        log_level=log_level,
    )


def _load_environment() -> dict[str, str]:
    file_env: dict[str, str] = {}
    env_path = Path(".env")
    if env_path.exists():
        raw_values = dotenv_values(env_path, interpolate=False)
        file_env = {key: value for key, value in raw_values.items() if key and value is not None}

    merged_env = {**file_env, **os.environ}
    resolved_env: dict[str, str] = {}
    for key, value in merged_env.items():
        resolved_env[key] = _resolve_env_value(str(value), merged_env, seen_keys={key})
    return resolved_env


def _resolve_env_value(value: str, env: dict[str, str], seen_keys: set[str]) -> str:
    pattern = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

    def replace(match: re.Match[str]) -> str:
        var_name = match.group(1)
        raw_replacement = env.get(var_name, "")
        if var_name in seen_keys:
            raise ConfigError(f"环境变量存在循环引用: {' -> '.join([*seen_keys, var_name])}")
        return _resolve_env_value(
            str(raw_replacement),
            env,
            seen_keys={*seen_keys, var_name},
        )

    return pattern.sub(replace, value)


def _read_required_env(env: dict[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(f"缺少环境变量: {name}")
    return value


def _parse_allowed_chat_ids(raw_value: str) -> set[int]:
    values = [item.strip() for item in raw_value.split(",") if item.strip()]
    if not values:
        raise ConfigError("ALLOWED_CHAT_IDS 不能为空")

    allowed_chat_ids: set[int] = set()
    for value in values:
        try:
            allowed_chat_ids.add(int(value))
        except ValueError as exc:
            raise ConfigError(f"ALLOWED_CHAT_IDS 含有非法 chat id: {value}") from exc
    return allowed_chat_ids


def _parse_providers(raw_value: str) -> dict[str, ProviderConfig]:
    try:
        data = json.loads(raw_value)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"PROVIDERS_JSON 不是合法 JSON: {exc}") from exc

    if not isinstance(data, list) or not data:
        raise ConfigError("PROVIDERS_JSON 必须是非空数组")

    providers: dict[str, ProviderConfig] = {}
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ConfigError(f"PROVIDERS_JSON 第 {index + 1} 项必须是对象")

        provider = ProviderConfig(
            name=_read_provider_field(item, "name", index),
            base_url=_read_provider_field(item, "base_url", index),
            api_key=_read_provider_field(item, "api_key", index),
            model=_read_provider_field(item, "model", index),
            headers=_parse_headers(item.get("headers", {}), index),
        )

        if provider.name in providers:
            raise ConfigError(f"provider 名称重复: {provider.name}")
        providers[provider.name] = provider

    return providers


def _read_provider_field(item: dict, key: str, index: int) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"PROVIDERS_JSON 第 {index + 1} 项缺少有效字段: {key}")
    return value.strip()


def _parse_headers(raw_headers: object, index: int) -> dict[str, str]:
    if raw_headers in ({}, None):
        return {}
    if not isinstance(raw_headers, dict):
        raise ConfigError(f"PROVIDERS_JSON 第 {index + 1} 项的 headers 必须是对象")

    headers: dict[str, str] = {}
    for key, value in raw_headers.items():
        if not isinstance(key, str) or not key.strip():
            raise ConfigError(f"PROVIDERS_JSON 第 {index + 1} 项含有非法 header 名称")
        if not isinstance(value, (str, int, float, bool)):
            raise ConfigError(
                f"PROVIDERS_JSON 第 {index + 1} 项的 header 值必须可转成字符串: {key}"
            )
        headers[key.strip()] = str(value)
    return headers


def _parse_int_env(env: dict[str, str], name: str, default: int) -> int:
    raw_value = env.get(name, "").strip()
    if not raw_value:
        return default
    try:
        return int(raw_value)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是整数") from exc


def _parse_float_env(env: dict[str, str], name: str, default: float) -> float:
    raw_value = env.get(name, "").strip()
    if not raw_value:
        return default
    try:
        return float(raw_value)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是数字") from exc
