import json
from typing import Any, Dict, Optional
from paper_audit_agent import PaperAuditAgent


def _load_env_default_crossref_email() -> str:
    import os
    return os.getenv("CROSSREF_EMAIL", "2253192196@qq.com").strip()


async def _audit(reference: str, claims: Optional[str] = None, use_qwen: bool = True) -> Dict[str, Any]:
    agent = PaperAuditAgent(crossref_email=_load_env_default_crossref_email())
    return await agent.audit(reference_text=reference, user_claims=claims, qwen_report=use_qwen)


def main() -> None:
    """
    MCP Server（FastMCP）：
    - 工具：audit_paper(reference: str, claims?: str, use_qwen?: bool) -> dict

    运行方式（示例）：
      python mcp_paper_audit_server.py
    """
    try:
        from mcp.server.fastmcp import FastMCP
    except Exception as e:
        raise RuntimeError(
            "未安装 mcp 包，无法启动 MCP Server。请先执行：pip install mcp\n"
            f"原始错误：{e}"
        )

    mcp = FastMCP("paper-audit-agent")

    @mcp.tool()
    async def audit_paper(reference: str, claims: Optional[str] = None, use_qwen: bool = True) -> Dict[str, Any]:
        """
        论文真实性/正确性审查：
        - reference: 参考文献文本（或标题/DOI）
        - claims: 用户对论文的主张/描述（可选）
        - use_qwen: 是否调用 Qwen 生成自然语言报告（默认 True；需 DASHSCOPE_API_KEY）
        """
        return await _audit(reference=reference, claims=claims, use_qwen=use_qwen)

    @mcp.tool()
    async def audit_paper_json(reference_json: str, use_qwen: bool = True) -> Dict[str, Any]:
        """
        JSON 入参版本（便于某些客户端传复杂文本）：
        - reference_json: {"reference": "...", "claims": "..."} 字符串
        """
        obj = json.loads(reference_json)
        reference = obj.get("reference") or ""
        claims = obj.get("claims")
        return await _audit(reference=reference, claims=claims, use_qwen=use_qwen)

    mcp.run()


if __name__ == "__main__":
    main()

