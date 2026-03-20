import json
import logging
from urllib.parse import urlparse, urlunparse

import httpx

from config import ProviderConfig


class ProviderRequestError(Exception):
    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


class ProviderClient:
    def __init__(self, timeout_seconds: float, logger_name: str = __name__):
        self._logger = logging.getLogger(logger_name)
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout_seconds))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def send_chat(self, provider: ProviderConfig, messages: list[dict[str, str]]) -> str:
        url = self._build_chat_url(provider.base_url)
        headers = {
            "Authorization": f"Bearer {provider.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        headers.update(provider.headers)
        payload = {
            "model": provider.model,
            "messages": messages,
        }

        try:
            response = await self._client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            self._logger.warning(
                "Provider timeout. provider=%s url=%s error=%s",
                provider.name,
                url,
                exc,
            )
            raise ProviderRequestError("请求超时，请稍后重试或切换其他 provider。") from exc
        except httpx.RequestError as exc:
            self._logger.error(
                "Provider request transport error. provider=%s url=%s error=%s",
                provider.name,
                url,
                exc,
            )
            raise ProviderRequestError("无法连接上游 provider，请检查网络或 provider 配置。") from exc

        if not response.is_success:
            detail = self._extract_error_detail(response)
            self._logger.error(
                "Provider HTTP error. provider=%s status=%s url=%s detail=%s",
                provider.name,
                response.status_code,
                url,
                detail,
            )
            raise ProviderRequestError(self._http_error_message(response.status_code))

        try:
            data = response.json()
        except json.JSONDecodeError as exc:
            preview = self._preview_text(response.text)
            self._logger.error(
                "Provider returned non-JSON response. provider=%s url=%s preview=%s",
                provider.name,
                url,
                preview,
            )
            raise ProviderRequestError("上游返回了无法解析的结果。") from exc

        content = self._extract_content(data)
        if not content:
            self._logger.error(
                "Provider returned unexpected payload. provider=%s url=%s payload=%s",
                provider.name,
                url,
                self._preview_text(json.dumps(data, ensure_ascii=False)),
            )
            raise ProviderRequestError("上游返回格式异常，未找到有效回复内容。")

        return content

    def _build_chat_url(self, base_url: str) -> str:
        cleaned = base_url.strip().rstrip("/")
        parsed = urlparse(cleaned)
        path = parsed.path.rstrip("/")
        lower_path = path.lower()

        if lower_path.endswith("/chat/completions"):
            final_path = path
        elif lower_path.endswith("/v1"):
            final_path = f"{path}/chat/completions"
        elif not path:
            final_path = "/chat/completions"
        else:
            final_path = f"{path}/chat/completions"

        return urlunparse(parsed._replace(path=final_path, params="", query="", fragment=""))

    def _extract_content(self, data: object) -> str:
        if not isinstance(data, dict):
            return ""

        choices = data.get("choices")
        if isinstance(choices, list) and choices:
            first_choice = choices[0]
            if isinstance(first_choice, dict):
                message = first_choice.get("message")
                if isinstance(message, dict):
                    content = self._content_to_text(message.get("content"))
                    if content:
                        return content

                text = self._content_to_text(first_choice.get("text"))
                if text:
                    return text

        return ""

    def _content_to_text(self, value: object) -> str:
        if isinstance(value, str):
            return value.strip()

        if isinstance(value, list):
            parts: list[str] = []
            for item in value:
                if isinstance(item, str) and item.strip():
                    parts.append(item.strip())
                    continue
                if not isinstance(item, dict):
                    continue

                text = item.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
                    continue

                content = item.get("content")
                if isinstance(content, str) and content.strip():
                    parts.append(content.strip())

            return "\n".join(parts).strip()

        if isinstance(value, dict):
            text = value.get("text")
            if isinstance(text, str):
                return text.strip()

        return ""

    def _extract_error_detail(self, response: httpx.Response) -> str:
        try:
            data = response.json()
        except json.JSONDecodeError:
            return self._preview_text(response.text)

        if isinstance(data, dict):
            error = data.get("error")
            if isinstance(error, dict):
                message = error.get("message")
                if isinstance(message, str) and message.strip():
                    return self._preview_text(message)
            message = data.get("message")
            if isinstance(message, str) and message.strip():
                return self._preview_text(message)

        return self._preview_text(json.dumps(data, ensure_ascii=False))

    def _http_error_message(self, status_code: int) -> str:
        if status_code in (401, 403):
            return f"上游鉴权失败（HTTP {status_code}），请检查 API Key 或 headers。"
        if status_code == 429:
            return "上游限流了，请稍后重试或切换其他 provider。"
        if status_code >= 500:
            return f"上游服务异常（HTTP {status_code}）。"
        return f"上游返回错误状态码（HTTP {status_code}）。"

    def _preview_text(self, value: str, limit: int = 400) -> str:
        compact = " ".join(value.split())
        if len(compact) <= limit:
            return compact
        return compact[:limit] + "..."
