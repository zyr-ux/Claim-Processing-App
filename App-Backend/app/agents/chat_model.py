from collections.abc import Callable, Sequence
from typing import Any, cast
from uuid import uuid4

from google import genai
from google.genai import types
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import LanguageModelInput
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import Field

from app.core.config import Settings, get_settings
from app.services.llm_gateway import _provider_schema, redact_prompt_text

_TRANSIENT_ERRORS = {
    "APITimeoutError",
    "ConnectError",
    "ServerError",
    "ResourceExhausted",
}


class GeminiGatewayChatModel(BaseChatModel):
    settings: Settings | None = None
    bound_tools: list[Any] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "gemini-gateway"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Callable[..., Any] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, AIMessage]:
        return self.model_copy(update={"bound_tools": list(tools)})

    def _to_genai_tools(self) -> list[types.Tool] | None:
        if not self.bound_tools:
            return None
        declarations = []
        for tool in self.bound_tools:
            if isinstance(tool, BaseTool):
                schema = (
                    tool.args_schema.model_json_schema()
                    if hasattr(tool.args_schema, "model_json_schema")
                    else {}
                )
                declarations.append(
                    types.FunctionDeclaration(
                        name=tool.name,
                        description=tool.description,
                        parameters=_provider_schema(schema),
                    )
                )
        return [types.Tool(function_declarations=declarations)] if declarations else None

    def _to_genai_contents(
        self, messages: list[BaseMessage]
    ) -> tuple[str | None, list[types.Content]]:
        system_parts: list[str] = []
        contents: list[types.Content] = []
        for message in messages:
            if isinstance(message, SystemMessage):
                system_parts.append(redact_prompt_text(str(message.content)))
            elif isinstance(message, HumanMessage):
                contents.append(
                    types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=redact_prompt_text(str(message.content)))],
                    )
                )
            elif isinstance(message, AIMessage):
                parts: list[types.Part] = []
                if message.content:
                    parts.append(types.Part.from_text(text=str(message.content)))
                for call in message.tool_calls:
                    parts.append(
                        types.Part.from_function_call(
                            name=call["name"],
                            args=dict(call.get("args", {})),
                        )
                    )
                if parts:
                    contents.append(types.Content(role="model", parts=parts))
            elif isinstance(message, ToolMessage):
                contents.append(
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_function_response(
                                name=message.name or "tool",
                                response={"result": redact_prompt_text(str(message.content))},
                            )
                        ],
                    )
                )
        system_instruction = "\n".join(system_parts) if system_parts else None
        return system_instruction, contents

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        config = self.settings or get_settings()
        if config.google_api_key is None:
            raise RuntimeError("provider_unconfigured")

        client = genai.Client(
            api_key=config.google_api_key.get_secret_value(),
            http_options=types.HttpOptions(timeout=config.ai_timeout_seconds * 1000),
        )
        system_instruction, contents = self._to_genai_contents(messages)
        try:
            response = client.models.generate_content(
                model=config.ai_model,
                contents=cast(types.ContentListUnionDict, contents),
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    tools=self._to_genai_tools(),
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(
                        disable=True
                    ),
                    temperature=0,
                    max_output_tokens=config.ai_max_output_tokens,
                ),
            )
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            if (
                status == 429
                or (isinstance(status, int) and status >= 500)
                or type(exc).__name__ in _TRANSIENT_ERRORS
            ):
                raise TimeoutError("provider_temporarily_unavailable") from exc
            raise ValueError("provider_request_failed") from exc

        text_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        candidates = response.candidates or []
        if candidates and candidates[0].content and candidates[0].content.parts:
            for part in candidates[0].content.parts:
                if part.text:
                    text_parts.append(part.text)
                fc = part.function_call
                if fc is not None and fc.name:
                    tool_calls.append(
                        {
                            "id": uuid4().hex,
                            "name": fc.name,
                            "args": dict(fc.args or {}),
                            "type": "tool_call",
                        }
                    )
        ai_message = AIMessage(content="\n".join(text_parts), tool_calls=tool_calls)
        return ChatResult(generations=[ChatGeneration(message=ai_message)])
