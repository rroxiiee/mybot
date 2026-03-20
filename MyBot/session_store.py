from dataclasses import dataclass, field


@dataclass
class ChatSession:
    current_provider: str
    messages: list[dict[str, str]] = field(default_factory=list)


class SessionStore:
    def __init__(self, max_context_messages: int):
        self._max_context_messages = max_context_messages
        self._sessions: dict[int, ChatSession] = {}

    def get_or_create_session(self, chat_id: int, default_provider: str) -> ChatSession:
        session = self._sessions.get(chat_id)
        if session is None:
            session = ChatSession(current_provider=default_provider)
            self._sessions[chat_id] = session
        return session

    def set_current_provider(self, chat_id: int, provider_name: str, default_provider: str) -> None:
        session = self.get_or_create_session(chat_id, default_provider)
        session.current_provider = provider_name

    def clear_messages(self, chat_id: int, default_provider: str) -> None:
        session = self.get_or_create_session(chat_id, default_provider)
        session.messages.clear()

    def build_request_messages(
        self,
        chat_id: int,
        user_text: str,
        default_provider: str,
    ) -> list[dict[str, str]]:
        session = self.get_or_create_session(chat_id, default_provider)
        return [*session.messages, {"role": "user", "content": user_text}]

    def record_exchange(
        self,
        chat_id: int,
        user_text: str,
        assistant_text: str,
        default_provider: str,
    ) -> None:
        session = self.get_or_create_session(chat_id, default_provider)
        session.messages.extend(
            [
                {"role": "user", "content": user_text},
                {"role": "assistant", "content": assistant_text},
            ]
        )
        if len(session.messages) > self._max_context_messages:
            session.messages = session.messages[-self._max_context_messages :]
