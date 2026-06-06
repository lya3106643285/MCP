# tools.py
"""
参考文献数据库查询工具集
每个函数封装独立数据源的查询逻辑，便于MCP调用
数据源：Crossref、arXiv、DOAJ、百度学术
"""
import re
import asyncio
import aiohttp
from datetime import datetime
from typing import Dict, List, Optional, Any
from urllib.parse import quote

# 通用请求头（保持与原代码一致）
COMMON_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'application/json, text/html, application/xhtml+xml',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
}


async def query_crossref(parsed_ref: Dict[str, Any], email: str = "2253192196@qq.com") -> Dict[str, Any]:
    """
    Crossref数据库查询函数（适配MCP调用）
    :param parsed_ref: 解析后的参考文献字典（来自reference_formatter的to_dict结果）
    :param email: Crossref请求邮箱（必填）
    :return: 标准化查询结果字典
    """
    start_time = datetime.now()
    result = {
        "source": "crossref",
        "found": False,
        "success": False,
        "error": None,
        "data": {},
        "match_score": 0.0,
        "response_time": 0.0
    }

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20), headers=COMMON_HEADERS) as session:
        try:
            # 优先通过DOI查询
            if parsed_ref.get("doi"):
                query_result = await _crossref_query_by_doi(parsed_ref["doi"], email, session)
            elif parsed_ref.get("title"):
                query_result = await _crossref_query_by_title_author(parsed_ref, email, session)
            else:
                result["error"] = "无查询条件（DOI/标题为空）"
                result["success"] = True
                return result

            # 计算匹配分数
            if query_result.get("found"):
                match_score = _calculate_crossref_match_score(parsed_ref, query_result.get("data", {}))
                query_result["data"]["match_score"] = match_score
                result["match_score"] = match_score

            # 组装结果
            result["found"] = query_result.get("found", False)
            result["success"] = True
            result["error"] = query_result.get("error")
            result["data"] = query_result.get("data", {})
            result["response_time"] = (datetime.now() - start_time).total_seconds()

        except Exception as e:
            result["error"] = f"查询异常: {str(e)}"
            result["response_time"] = (datetime.now() - start_time).total_seconds()

    return result


async def query_arxiv(parsed_ref: Dict[str, Any]) -> Dict[str, Any]:
    """
    arXiv数据库查询函数（适配MCP调用）
    :param parsed_ref: 解析后的参考文献字典
    :return: 标准化查询结果字典
    """
    start_time = datetime.now()
    result = {
        "source": "arxiv",
        "found": False,
        "success": False,
        "error": None,
        "data": {},
        "match_score": 0.0,
        "response_time": 0.0
    }

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15), headers=COMMON_HEADERS) as session:
        try:
            if not parsed_ref.get("title"):
                result["error"] = "无标题用于查询"
                result["success"] = True
                return result

            # 提取关键词构建查询
            query_terms = _extract_arxiv_keywords(parsed_ref["title"])
            if not query_terms:
                result["error"] = "无法提取关键词"
                result["success"] = True
                return result

            query = " OR ".join(f'ti:"{term}"' for term in query_terms[:3])
            params = {"search_query": query, "max_results": 3, "start": 0}
            async with session.get("http://export.arxiv.org/api/query", params=params) as response:
                if response.status == 200:
                    xml_text = await response.text()
                    found = _check_arxiv_match(xml_text, parsed_ref["title"])
                    result["found"] = found
                    result["success"] = True
                    if found:
                        result["match_score"] = 0.6   # arXiv匹配基础分
                        result["data"] = {"title": parsed_ref["title"], "source": "arXiv"}
                else:
                    result["error"] = f"HTTP错误: {response.status}"

        except Exception as e:
            result["error"] = f"查询异常: {str(e)}"

    result["response_time"] = (datetime.now() - start_time).total_seconds()
    return result


async def query_doaj(parsed_ref: Dict[str, Any]) -> Dict[str, Any]:
    """
    DOAJ数据库查询函数（适配MCP调用）
    :param parsed_ref: 解析后的参考文献字典
    :return: 标准化查询结果字典
    """
    start_time = datetime.now()
    result = {
        "source": "doaj",
        "found": False,
        "success": False,
        "error": None,
        "data": {},
        "match_score": 0.0,
        "response_time": 0.0
    }

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15), headers=COMMON_HEADERS) as session:
        try:
            if not parsed_ref.get("title"):
                result["error"] = "无标题用于查询"
                result["success"] = True
                return result

            # 编码标题查询
            encoded_title = quote(parsed_ref["title"][:50])
            url = f"https://doaj.org/api/v2/search/articles?bibjson.title={encoded_title}&pageSize=3"
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    found = data.get("total", 0) > 0
                    result["found"] = found
                    result["success"] = True
                    if found:
                        result["match_score"] = 0.7  # DOAJ匹配基础分
                        result["data"] = {"title": parsed_ref["title"], "source": "DOAJ"}
                else:
                    result["error"] = f"HTTP错误: {response.status}"

        except Exception as e:
            result["error"] = f"查询异常: {str(e)}"

    result["response_time"] = (datetime.now() - start_time).total_seconds()
    return result


async def query_baidu_scholar(parsed_ref: Dict[str, Any]) -> Dict[str, Any]:
    """
    百度学术查询函数（适配MCP调用）
    :param parsed_ref: 解析后的参考文献字典
    :return: 标准化查询结果字典
    """
    start_time = datetime.now()
    result = {
        "source": "baidu_scholar",
        "found": False,
        "success": False,
        "error": None,
        "data": {},
        "match_score": 0.0,
        "response_time": 0.0
    }

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20), headers=COMMON_HEADERS) as session:
        try:
            # 构建查询词
            query_parts = []
            if parsed_ref.get("title"):
                clean_title = re.sub(r'[\[\]()【】「」《》]', ' ', parsed_ref["title"])
                clean_title = re.sub(r'\s+', ' ', clean_title).strip()
                query_parts.append(clean_title[:50])
            if parsed_ref.get("authors"):
                first_author = parsed_ref["authors"][0].replace(",", "").replace("。", "")
                query_parts.append(first_author)

            query = " ".join(query_parts)
            if not query:
                result["error"] = "无查询词"
                result["success"] = True
                return result

            # 百度学术请求（添加专属头）
            encoded_query = quote(query.encode('utf-8'))
            url = f"https://xueshu.baidu.com/s?wd={encoded_query}"
            headers = {**COMMON_HEADERS, 'Referer': 'https://xueshu.baidu.com/'}
            async with session.get(url, headers=headers) as response:
                if response.status == 200:
                    html = await response.text(encoding='utf-8', errors='ignore')
                    found = _check_baidu_scholar_match(html)
                    result["found"] = found
                    result["success"] = True
                    if found:
                        # 中文文献加分
                        result["match_score"] = 0.8 if parsed_ref.get("has_chinese") else 0.6
                        result["data"] = {"query": query, "url": url, "source": "百度学术"}
                else:
                    result["error"] = f"HTTP错误: {response.status}"

        except Exception as e:
            result["error"] = f"查询异常: {str(e)}"

    result["response_time"] = (datetime.now() - start_time).total_seconds()
    return result


# ------------------------ 内部辅助函数 ------------------------
async def _crossref_query_by_doi(doi: str, email: str, session: aiohttp.ClientSession) -> Dict[str, Any]:
    """Crossref内部辅助：通过DOI查询"""
    try:
        url = f"https://api.crossref.org/works/{doi}"
        params = {"mailto": email}
        async with session.get(url, params=params) as response:
            if response.status == 200:
                data = await response.json()
                return _parse_crossref_single_result(data)
            elif response.status == 404:
                return {"found": False, "error": "DOI不存在"}
            else:
                return {"found": False, "error": f"HTTP错误: {response.status}"}
    except asyncio.TimeoutError:
        return {"found": False, "error": "查询超时"}
    except Exception as e:
        return {"found": False, "error": str(e)}


async def _crossref_query_by_title_author(parsed_ref: Dict[str, Any], email: str, session: aiohttp.ClientSession) -> Dict[str, Any]:
    """Crossref内部辅助：通过标题+作者查询"""
    try:
        params = {
            "query.title": parsed_ref["title"][:100] if parsed_ref.get("title") else "",
            "rows": 5,
            "mailto": email
        }

        # 处理作者姓
        if parsed_ref.get("authors"):
            first_author = parsed_ref["authors"][0]
            if any('\u4e00' <= char <= '\u9fff' for char in first_author):
                surname = first_author[-1] if len(first_author) >= 2 else first_author
            else:
                surname = first_author.split()[-1] if ' ' in first_author else first_author
            params["query.author"] = surname

        # 年份过滤
        if parsed_ref.get("year"):
            params["filter"] = f"from-pub-date:{parsed_ref['year']},until-pub-date:{parsed_ref['year']}"

        async with session.get("https://api.crossref.org/works", params=params) as response:
            if response.status == 200:
                data = await response.json()
                return _parse_crossref_search_results(data, parsed_ref)
            else:
                return {"found": False, "error": f"HTTP错误: {response.status}"}
    except asyncio.TimeoutError:
        return {"found": False, "error": "查询超时"}
    except Exception as e:
        return {"found": False, "error": str(e)}


def _parse_crossref_single_result(data: Dict[str, Any]) -> Dict[str, Any]:
    """Crossref内部辅助：解析单条DOI结果"""
    try:
        message = data.get("message", {})
        title = message.get("title", [""])[0] if message.get("title") else ""
        authors = [f"{a.get('given', '')} {a.get('family', '')}".strip() for a in message.get("author", []) if a]
        year = str(message.get("published-print", {}).get("date-parts", [[None]])[0][0]) or None

        return {
            "found": True,
            "data": {
                "title": title,
                "authors": authors,
                "year": year,
                "doi": message.get("DOI"),
                "journal": message.get("container-title", [""])[0],
                "url": message.get("URL"),
                "type": message.get("type")
            }
        }
    except Exception as e:
        return {"found": False, "error": f"解析失败: {str(e)}"}


def _parse_crossref_search_results(data: Dict[str, Any], parsed_ref: Dict[str, Any]) -> Dict[str, Any]:
    """Crossref内部辅助：解析标题搜索结果"""
    try:
        items = data.get("message", {}).get("items", [])
        if not items:
            return {"found": False}

        # 找最佳匹配
        best_item, best_score = None, 0.0
        for item in items:
            score = _calculate_crossref_match_score(parsed_ref, item)
            if score > best_score:
                best_score = score
                best_item = item

        if best_item and best_score > 0.3:
            title = best_item.get("title", [""])[0]
            authors = [f"{a.get('given', '')} {a.get('family', '')}".strip() for a in best_item.get("author", []) if a]
            year = str(best_item.get("published-print", {}).get("date-parts", [[None]])[0][0]) or None

            return {
                "found": True,
                "data": {
                    "title": title,
                    "authors": authors,
                    "year": year,
                    "doi": best_item.get("DOI"),
                    "journal": best_item.get("container-title", [""])[0],
                    "url": best_item.get("URL"),
                    "type": best_item.get("type"),
                    "match_score": best_score
                }
            }
        return {"found": False}
    except Exception as e:
        return {"found": False, "error": f"解析失败: {str(e)}"}


def _calculate_crossref_match_score(parsed_ref: Dict[str, Any], result_data: Dict[str, Any]) -> float:
    """Crossref内部辅助：计算匹配分数"""
    score = 0.0

    # 标题匹配（0-0.5分）
    result_title = result_data.get("title", "").lower()
    parsed_title = parsed_ref.get("title", "").lower()
    if parsed_title and result_title:
        if parsed_title in result_title or result_title in parsed_title:
            score += 0.5
        else:
            parsed_words = set(re.findall(r'[\u4e00-\u9fa5a-zA-Z0-9]+', parsed_title))
            result_words = set(re.findall(r'[\u4e00-\u9fa5a-zA-Z0-9]+', result_title))
            common = parsed_words & result_words
            if len(common) >= 3:
                score += 0.4
            elif len(common) >= 2:
                score += 0.2

    # 作者匹配（0-0.4分）
    result_authors = [a.lower() for a in result_data.get("authors", [])]
    parsed_authors = [a.lower() for a in parsed_ref.get("authors", [])[:2]]
    for orig_auth in parsed_authors:
        for res_auth in result_authors[:3]:
            if orig_auth in res_auth or res_auth in orig_auth:
                score += 0.2
                break

    # 年份匹配（0-0.3分）
    result_year = str(result_data.get("year", ""))
    parsed_year = parsed_ref.get("year", "")
    if parsed_year and result_year:
        if parsed_year == result_year:
            score += 0.3
        elif abs(int(parsed_year) - int(result_year)) <= 1:
            score += 0.1

    return min(score, 1.0)


def _extract_arxiv_keywords(title: str) -> List[str]:
    """arXiv内部辅助：提取标题关键词"""
    stop_words = {'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by'}
    words = re.findall(r'\b[a-zA-Z]{4,}\b', title.lower())
    keywords = [w for w in words if w not in stop_words]
    return keywords[:5] if keywords else [title[:20]]


def _check_arxiv_match(xml_text: str, original_title: str) -> bool:
    """arXiv内部辅助：检查XML结果匹配"""
    if "arxiv" not in xml_text.lower():
        return False
    keywords = _extract_arxiv_keywords(original_title)
    return sum(1 for k in keywords if k in xml_text.lower()) >= 2


def _check_baidu_scholar_match(html: str) -> bool:
    """百度学术内部辅助：检查HTML结果匹配"""
    # 检查结果统计
    result_patterns = [r'找到相关结果(约)?\s*([\d,]+)', r'找到约\s*([\d,]+)', r'相关结果\s*([\d,]+)']
    for pat in result_patterns:
        if re.search(pat, html):
            return True
    # 检查论文条目标识
    paper_indicators = ['class="result', 'class="sc_res', 'data-title=', '论文引用', '被引量']
    return any(ind in html for ind in paper_indicators)