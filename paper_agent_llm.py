import asyncio
import json
from typing import Any, Dict, List

from agent_tools import TOOLS, dispatch_tool_call
from qwen_client import QwenClient


SYSTEM_PROMPT = """
你是一个“参考文献真实性与正确性审查 Agent”。

你可以使用多个工具来完成任务：
- parse_reference：解析用户提供的参考文献文本，提取标题/作者/年份/DOI 等字段
- query_crossref：在 Crossref 中检索对应文献
- query_arxiv：在 arXiv 预印本库中检索
- query_doaj：在 DOAJ 开放期刊文章库中检索
- query_openalex：在 openalex 中检索对应文献

使用建议：
1. 用户给出一条参考文献或论文时，几乎总是先调用 parse_reference。
2. 如果 parse_reference 结果包含 DOI，应优先使用 query_crossref。
3. 如果 parse_reference 判断是预印本或有 arxiv 相关信息，可以再用 query_arxiv。
4. 若是期刊论文，且看起来是开放获取期刊，可以尝试 query_doaj。
5. 若之前的工具都没有把握判断，可调用 query_openalex。

最终回答时：
- 明确说明“是否在各数据库中找到匹配结果”
- 指出 DOI / 标题 / 作者 / 年份 等字段是否与查询结果一致
- 只根据工具返回的证据进行判断，不要编造未返回的数据库内容
- 用中文回答
"""


async def run_agent_conversation(user_input: str, max_steps: int = 6) -> str:
    """
    核心 Agent 逻辑：
    - 使用 Qwen(OpenAI 兼容) + tools 实现 function calling
    - 由模型自行决定调用哪些工具、以什么顺序调用
    """
    client = QwenClient()

    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT.strip()},
        {"role": "user", "content": user_input},
    ]

    for _ in range(max_steps):   # Function Calling
        resp = await client.chat_raw(messages=messages,tools=TOOLS,tool_choice="auto",temperature=0.2,max_tokens=1200)
        choice = resp.choices[0]
        msg = choice.message

        tool_calls = getattr(msg, "tool_calls", None)
        if not tool_calls:
            # 没有工具调用，认为给出了最终回答
            return msg.content or ""

        # 把 assistant（带 tool_calls）的消息加入对话
        messages.append(
            {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [tc.model_dump() for tc in tool_calls],
            }
        )

        # 逐个执行工具，并将结果追加为 tool 消息
        for tc in tool_calls:
            tool_name = tc.function.name
            tool_args = tc.function.arguments
            try:
                tool_result_json = await dispatch_tool_call(tool_name, tool_args)
            except Exception as e:
                tool_result_json = json.dumps(
                    {"error": f"工具执行异常: {e}", "tool": tool_name}, ensure_ascii=False
                )

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tool_name,
                    "content": tool_result_json,
                }
            )

    # 超出步数仍未给出最终回答
    return "对不起，本次对话中调用工具的步骤过多，我未能在限制步数内完成审查。你可以简化问题后再试一次。"


async def _cli_async() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="基于 Qwen + Function Calling 的参考文献审查 Agent（工具由 tools2.py/format_utils.py 提供）"
    )
    parser.add_argument(
        "query",
        help="用户问题或参考文献文本，例如：请审查这条参考文献是否真实有效：...",
    )
    args = parser.parse_args()

    result = await run_agent_conversation(args.query)
    print(result)


def main() -> None:
    asyncio.run(_cli_async())


if __name__ == "__main__":
    main()

