import asyncio
import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from format_utils import ReferenceParser

# ✅ 导入所有需要的数据库查询函数
from tools2 import (
    query_crossref,
    query_arxiv,
    query_doaj,
    query_openalex,
    query_semantic_scholar
)


def _safe_int(x: Optional[str]) -> Optional[int]:
    try:
        return int(x) if x is not None and str(x).strip() else None
    except Exception:
        return None


def _normalize_title(t: str) -> str:
    return " ".join((t or "").strip().lower().split())


def _title_overlap_score(a: str, b: str) -> float:
    wa = set(_normalize_title(a).split())
    wb = set(_normalize_title(b).split())
    if not wa or not wb:
        return 0.0
    common = wa & wb
    return len(common) / max(len(wa), len(wb))


@dataclass
class AuditVerdict:
    exists_confidence: float
    correctness_confidence: float
    risk_flags: List[str]
    notes: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "exists_confidence": self.exists_confidence,
            "correctness_confidence": self.correctness_confidence,
            "risk_flags": self.risk_flags,
            "notes": self.notes,
        }


class PaperAuditAgent:
    """
    论文真实性/正确性审查 Agent（适配 tools2 重构版）
    数据源：Crossref、arXiv、DOAJ、OpenAlex、Semantic Scholar（5个）
    百度学术已移除，新增 OpenAlex 和 Semantic Scholar
    """

    def __init__(self, crossref_email: str = "2253192196@qq.com") -> None:
        self.crossref_email = crossref_email
        self.ref_parser = ReferenceParser()

    def parse_reference(self, reference_text: str) -> Dict[str, Any]:
        parsed = self.ref_parser.parse(reference_text)
        d = parsed.to_dict()
        d["raw_text_full"] = reference_text
        return d

    async def query_all_sources(self, parsed_ref: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """并发查询所有 5 个数据库"""
        crossref_coro = query_crossref(parsed_ref, email=self.crossref_email)
        arxiv_coro = query_arxiv(parsed_ref)
        doaj_coro = query_doaj(parsed_ref)
        openalex_coro = query_openalex(parsed_ref)
        semantic_coro = query_semantic_scholar(parsed_ref)   # ✅ 新增

        crossref, arxiv, doaj, openalex, semantic = await asyncio.gather(
            crossref_coro,
            arxiv_coro,
            doaj_coro,
            openalex_coro,
            semantic_coro,
            return_exceptions=True
        )

        def _wrap(name: str, v: Any) -> Dict[str, Any]:
            if isinstance(v, Exception):
                return {
                    "source": name,
                    "found": False,
                    "success": False,
                    "error": f"查询异常: {str(v)}",
                    "data": {},
                    "match_score": 0.0,
                    "response_time": 0.0,
                }
            return v

        return {
            "crossref": _wrap("crossref", crossref),
            "arxiv": _wrap("arxiv", arxiv),
            "doaj": _wrap("doaj", doaj),
            "openalex": _wrap("openalex", openalex),
            "semantic_scholar": _wrap("semantic_scholar", semantic),  # ✅ 新增
        }

    def _aggregate_verdict(self, parsed_ref: Dict[str, Any], results: Dict[str, Dict[str, Any]]) -> Tuple[AuditVerdict, Dict[str, Any]]:
        """
        聚合审查结果：
        - 真实性权重（5个数据库）：
            Crossref 0.40, DOAJ 0.15, arXiv 0.15, OpenAlex 0.15, Semantic Scholar 0.15
        - 正确性以 Crossref 为主，若无则参考其他源
        """
        notes: List[str] = []
        flags: List[str] = []

        # ✅ 新权重：5个数据库
        weights = {
            "crossref": 0.40,
            "doaj": 0.15,
            "arxiv": 0.15,
            "openalex": 0.15,
            "semantic_scholar": 0.15,
        }
        exist_score = 0.0
        exist_hits: List[str] = []
        for src, w in weights.items():
            r = results.get(src, {})
            if r.get("success") and r.get("found"):
                match = float(r.get("match_score") or 0.6)
                exist_score += w * match
                exist_hits.append(src)
        exists_conf = min(1.0, exist_score)

        if not exist_hits:
            flags.append("NOT_FOUND_IN_SOURCES")
            notes.append("未在 Crossref/arXiv/DOAJ/OpenAlex/Semantic Scholar 中检索到明显匹配结果（风险较高）。")
        else:
            notes.append(f"检索命中数据源：{', '.join(exist_hits)}")

        # 正确性置信度初始化
        correctness_conf = 0.4 * exists_conf
        crossref = results.get("crossref", {})
        crossref_data = crossref.get("data") or {}

        if crossref.get("found"):
            correctness_conf = max(correctness_conf, float(crossref.get("match_score") or 0.0))

            # DOI 校验
            in_doi = (parsed_ref.get("doi") or "").strip()
            out_doi = (crossref_data.get("doi") or "").strip()
            if in_doi and out_doi and in_doi.lower() != out_doi.lower():
                flags.append("DOI_MISMATCH")
                notes.append(f"DOI 不一致：输入={in_doi}；Crossref={out_doi}")
                correctness_conf = min(correctness_conf, 0.55)
            elif in_doi and not out_doi:
                flags.append("DOI_NOT_CONFIRMED")
                notes.append("输入包含 DOI，但 Crossref 未返回 DOI（可能未命中或条目字段缺失）。")
            elif out_doi and not in_doi:
                notes.append(f"Crossref 返回 DOI：{out_doi}")

            # 年份校验
            in_year = _safe_int(parsed_ref.get("year"))
            out_year = _safe_int(crossref_data.get("year"))
            if in_year and out_year:
                if in_year != out_year:
                    flags.append("YEAR_MISMATCH")
                    notes.append(f"年份不一致：输入={in_year}；Crossref={out_year}")
                    correctness_conf = min(correctness_conf, 0.65)
            elif in_year and not out_year:
                flags.append("YEAR_NOT_CONFIRMED")
                notes.append("输入包含年份，但 Crossref 未能确认发表年份。")

            # 标题校验
            in_title = parsed_ref.get("title") or ""
            out_title = crossref_data.get("title") or ""
            if in_title and out_title:
                overlap = _title_overlap_score(in_title, out_title)
                if overlap < 0.35:
                    flags.append("TITLE_POSSIBLE_MISMATCH")
                    notes.append("标题与 Crossref 返回标题重合度较低，可能引用了不同版本/不同论文。")
                    correctness_conf = min(correctness_conf, 0.6)

            # 作者粗校验
            in_authors = [a.strip() for a in (parsed_ref.get("authors") or []) if a and str(a).strip()]
            out_authors = [a.strip() for a in (crossref_data.get("authors") or []) if a and str(a).strip()]
            if in_authors and out_authors:
                in0 = in_authors[0].lower()
                out0 = out_authors[0].lower()
                if in0 and out0 and (in0 not in out0 and out0 not in in0):
                    flags.append("FIRST_AUTHOR_POSSIBLE_MISMATCH")
                    notes.append("第一作者与 Crossref 返回第一作者可能不一致（也可能仅格式差异）。")

        else:
            # Crossref 未命中，但其他源命中
            other_hit = any(
                results.get(s, {}).get("success") and results.get(s, {}).get("found")
                for s in ("arxiv", "doaj", "openalex", "semantic_scholar")
            )
            if other_hit:
                flags.append("NO_CROSSREF_MATCH")
                notes.append("Crossref 未命中，但其他源命中：可能是预印本、开放获取文献或元数据不完整。")
                correctness_conf = min(0.7, max(correctness_conf, 0.45 + 0.4 * exists_conf))

        # 预印本提示
        if parsed_ref.get("is_preprint_likely"):
            flags.append("PREPRINT_LIKELY")
            notes.append("输入内容疑似预印本（arXiv/preprint 关键词），真实性可通过 arXiv 侧重确认，但“期刊发表信息”需额外核验。")

        verdict = AuditVerdict(
            exists_confidence=round(exists_conf, 3),
            correctness_confidence=round(min(1.0, max(0.0, correctness_conf)), 3),
            risk_flags=flags,
            notes=notes,
        )

        evidence = {
            "parsed_reference": parsed_ref,
            "source_results": results,
        }
        return verdict, evidence

    async def audit(self, reference_text: str, user_claims: Optional[str] = None, qwen_report: bool = True) -> Dict[str, Any]:
        """对外接口函数"""
        parsed_ref = self.parse_reference(reference_text)
        results = await self.query_all_sources(parsed_ref)
        verdict, evidence = self._aggregate_verdict(parsed_ref, results)

        output: Dict[str, Any] = {
            "verdict": verdict.to_dict(),
            "evidence": evidence,
        }

        if user_claims:
            output["user_claims"] = user_claims

        if qwen_report:
            try:
                from qwen_client import QwenClient
                client = QwenClient()
                report = await self._generate_qwen_report(client, output)
                output["qwen_report"] = report
            except Exception as e:
                output["qwen_report_error"] = str(e)

        return output

    async def _generate_qwen_report(self, client: Any, audit_json: Dict[str, Any]) -> str:
        """Qwen 报告生成（提示词不变）"""
        system = (
            "你是论文引用审查专家。你只能基于输入的 JSON 证据进行判断，禁止编造任何数据库返回内容。"
            "输出必须是中文，结构固定为：\n"
            "1) 结论（真实性/正确性 + 置信度）\n"
            "2) 关键证据（逐条列出命中数据源与要点）\n"
            "3) 风险点/不一致项（如 DOI/年份/标题/作者冲突）\n"
            "4) 建议（用户下一步如何补充信息核验）\n"
            "如果证据不足，明确说不足，并说明缺什么。"
        )
        user = (
            "请基于以下审查 JSON 生成报告。\n\n"
            f"审查JSON：\n{json.dumps(audit_json, ensure_ascii=False)}"
        )
        return await client.chat_completions(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.2,
            max_tokens=1200,
        )


async def _cli_async() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="论文真实性/正确性审查 Agent（5数据库版：Crossref/arXiv/DOAJ/OpenAlex/Semantic Scholar）")
    parser.add_argument("reference", help="参考文献文本（或论文标题/DOI 组合）")
    parser.add_argument("--claims", default=None, help="用户对论文的主张/描述（可选）")
    parser.add_argument("--no-qwen", action="store_true", help="不调用 Qwen，仅输出结构化 JSON")
    parser.add_argument("--crossref-email", default="2253192196@qq.com", help="Crossref mailto 邮箱")
    args = parser.parse_args()

    agent = PaperAuditAgent(crossref_email=args.crossref_email)
    out = await agent.audit(args.reference, user_claims=args.claims, qwen_report=not args.no_qwen)
    print(json.dumps(out, ensure_ascii=False, indent=2))


def main() -> None:
    asyncio.run(_cli_async())


if __name__ == "__main__":
    main()