"""
agent_tools.py
----------------
面向 LLM Function Calling / MCP 的工具包装：
- 把 ReferenceParser、Crossref / arXiv / DOAJ / 百度学术 查询包装成可调用的“工具函数”
- 同时给出 OpenAI tools 规范的 JSON Schema，便于直接挂到 Qwen(OpenAI 兼容) 上
"""

import asyncio
import json
from typing import Any, Dict, List

from format_utils import ReferenceParser
from tools2 import query_arxiv, query_crossref, query_doaj, query_openalex, query_semantic_scholar


_parser = ReferenceParser()


# ---------- 工具函数（真正执行逻辑，供 Agent 调用） ----------


async def tool_parse_reference(raw_text: str) -> Dict[str, Any]:
    """解析并校准单条参考文献，返回结构化字段。"""
    parsed = _parser.parse(raw_text)
    d = parsed.to_dict()
    d["raw_text_full"] = raw_text
    return d


async def tool_query_crossref(parsed_ref: Dict[str, Any], email: str = "2253192196@qq.com") -> Dict[str, Any]:
    """查询 Crossref 数据库。"""
    return await query_crossref(parsed_ref, email=email)


async def tool_query_arxiv(parsed_ref: Dict[str, Any]) -> Dict[str, Any]:
    """查询 arXiv 数据库。"""
    return await query_arxiv(parsed_ref)


async def tool_query_doaj(parsed_ref: Dict[str, Any]) -> Dict[str, Any]:
    """查询 DOAJ 数据库。"""
    return await query_doaj(parsed_ref)


async def tool_query_openalex(parsed_ref: Dict[str, Any]) -> Dict[str, Any]:
    """查询百度学术。"""
    return await query_openalex(parsed_ref)


TOOL_FUNC_MAP = {
    "parse_reference": tool_parse_reference,
    "query_crossref": tool_query_crossref,
    "query_arxiv": tool_query_arxiv,
    "query_doaj": tool_query_doaj,
    "query_openalex": tool_query_openalex,
}


# ---------- OpenAI / Qwen 工具定义（用于 function calling） ----------

TOOLS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "parse_reference",
            "description": "解析用户给出的参考文献文本，进行格式校准并提取标题、作者、年份、DOI 等字段。",
            "parameters": {
                "type": "object",
                "properties": {
                    "raw_text": {
                        "type": "string",
                        "description": "原始参考文献字符串（可以是中英混排，如期刊文献条目）。",
                    }
                },
                "required": ["raw_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_crossref",
            "description": "根据结构化参考文献信息查询 Crossref 数据库，优先使用 DOI，其次使用标题+作者+年份。",
            "parameters": {
                "type": "object",
                "properties": {
                    "parsed_ref": {
                        "type": "object",
                        "description": "parse_reference 工具返回的结构化参考文献字典。",
                    },
                    "email": {
                        "type": "string",
                        "description": "用于 Crossref mailto 的邮箱地址。",
                        "default": "2253192196@qq.com",
                    },
                },
                "required": ["parsed_ref"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_arxiv",
            "description": "根据结构化参考文献信息（主要是标题）查询 arXiv 预印本库。",
            "parameters": {
                "type": "object",
                "properties": {
                    "parsed_ref": {
                        "type": "object",
                        "description": "parse_reference 工具返回的结构化参考文献字典。",
                    }
                },
                "required": ["parsed_ref"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_doaj",
            "description": "根据结构化参考文献信息（主要是标题）查询 DOAJ 开放获取期刊文章库。",
            "parameters": {
                "type": "object",
                "properties": {
                    "parsed_ref": {
                        "type": "object",
                        "description": "parse_reference 工具返回的结构化参考文献字典。",
                    }
                },
                "required": ["parsed_ref"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_openalex",
            "description": "根据结构化参考文献信息（标题+作者）在 openalex 进行模糊检索",
            "parameters": {
                "type": "object",
                "properties": {
                    "parsed_ref": {
                        "type": "object",
                        "description": "parse_reference 工具返回的结构化参考文献字典。",
                    }
                },
                "required": ["parsed_ref"],
            },
        },
    },
]


async def dispatch_tool_call(name: str, arguments_json: str) -> str:
    """
    将 LLM 返回的 tool_call 映射到具体 Python 函数并执行，返回 JSON 字符串结果。
    """
    if name not in TOOL_FUNC_MAP:
        raise ValueError(f"未知工具: {name}")

    func = TOOL_FUNC_MAP[name]
    args = json.loads(arguments_json or "{}")

    # 所有工具函数都是 async
    result = await func(**args)
    return json.dumps(result, ensure_ascii=False)

