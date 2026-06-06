from typing import Any, Dict, List, Optional
from openai import AsyncOpenAI


# 注意：这里留的是占位符，运行前请在本地替换为你自己的 Qwen API Key
_QWEN_API_KEY = "  "
_QWEN_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
_DEFAULT_QWEN_MODEL = "qwen-plus"


class QwenClient:
    """
    基于官方 `openai` 包的 Qwen 客户端（OpenAI Chat Completions 兼容接口）。

    - 不再依赖环境变量，统一从本文件中的 `_QWEN_API_KEY` 读取密钥
    - 只要你把占位符替换为真实 key，即可直接通过 openai.chat.completions 调用 Qwen
    """

    def __init__(self,api_key: Optional[str] = None,model: str = _DEFAULT_QWEN_MODEL,base_url: str = _QWEN_BASE_URL) -> None:
        key = (api_key or _QWEN_API_KEY).strip()
        if not key:
            raise ValueError("Qwen API key 未配置，请在 qwen_client.py 中填入你的 key。")

        self.model = model
        self.client = AsyncOpenAI(
            api_key=key,
            base_url=base_url.rstrip("/"),
        )

    async def chat_raw(self, messages, tools=None, tool_choice=None, model=None,temperature=0.2,max_tokens=1200,extra=None):
        """
        原始 Chat Completions 调用，返回完整响应对象（用于 function calling / 工具调用）。
        """
        payload: Dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools is not None:
            payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        if extra:
            payload.update(extra)

        return await self.client.chat.completions.create(**payload)

    async def chat_completions(self, messages, model=None, temperature=0.2, max_tokens=1200, extra=None) -> str:
        """
        简化版：仅返回文本内容（不使用 tools）。
        """
        resp = await self.chat_raw(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            extra=extra,
        )
        return resp.choices[0].message.content
