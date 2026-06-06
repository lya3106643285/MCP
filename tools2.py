"""
tools2.py - 学术数据库查询工具集（完全重构 + DOAJ 最终修复）
==============================================================
功能特点：
1. 每个数据库提供简化版搜索函数：只接收论文标题，返回原始结果列表（List[Dict]）
2. 兼容原有 Agent 接口：query_xxx(parsed_ref) 返回与原格式一致的字典
3. 已移除不稳定的百度学术，新增 OpenAlex（免费、无限制）
4. 修复 DOAJ API 为正确路径 /v3/search/articles/{query}，彻底解决 404
5. Semantic Scholar 添加请求延迟避免 429，OpenAlex 稳定可用
6. 所有函数均为异步，内部完成 HTTP 请求，输出详细调试信息

简化版函数列表（学长要求版本）：
    - search_crossref_by_title(title, max_results=15)
    - search_arxiv_by_title(title, max_results=15)
    - search_doaj_by_title(title, max_results=15)   ✅ 已修复
    - search_semantic_scholar_by_title(title, max_results=15)
    - search_openalex_by_title(title, max_results=15)
    - search_all_by_title(title)

兼容原 Agent 接口：
    - query_crossref(parsed_ref, email=...)
    - query_arxiv(parsed_ref)
    - query_doaj(parsed_ref)
"""

import re
import asyncio
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Dict, List, Any, Optional
from urllib.parse import quote
import aiohttp

# ==================== 通用配置 ====================
COMMON_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html, application/xhtml+xml",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# ==================== 1. Crossref 简化搜索 ====================
async def search_crossref_by_title(title: str, max_results: int = 15) -> List[Dict[str, Any]]:
    """按标题搜索 Crossref，返回原始结果列表"""
    url = "https://api.crossref.org/works"
    params = {
        "query.bibliographic": title[:200],
        "rows": max_results,
        "select": "DOI,title,author,abstract,published,container-title,URL,type"
    }
    async with aiohttp.ClientSession(headers=COMMON_HEADERS) as session:
        try:
            async with session.get(url, params=params, timeout=30) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    items = data.get("message", {}).get("items", [])
                    results = []
                    for item in items:
                        title_list = item.get("title", [])
                        title_text = title_list[0] if title_list else ""
                        authors = []
                        for author in item.get("author", []):
                            given = author.get("given", "")
                            family = author.get("family", "")
                            if given or family:
                                authors.append(f"{given} {family}".strip())
                            elif author.get("name"):
                                authors.append(author["name"])
                        published = item.get("published", {}).get("date-parts", [[None]])[0]
                        year = str(published[0]) if published and published[0] else ""
                        results.append({
                            "source": "crossref",
                            "title": title_text,
                            "authors": authors,
                            "year": year,
                            "doi": item.get("DOI", ""),
                            "journal": item.get("container-title", [""])[0],
                            "url": item.get("URL", f"https://doi.org/{item.get('DOI', '')}"),
                            "abstract": item.get("abstract", "")[:500] if item.get("abstract") else "",
                            "type": item.get("type", "")
                        })
                    print(f"[Crossref] 搜索 '{title[:30]}...' 成功，返回 {len(results)} 条")
                    return results
                else:
                    print(f"[Crossref] HTTP {resp.status}")
                    return []
        except Exception as e:
            print(f"[Crossref] 异常: {e}")
            return []

# ==================== 2. arXiv 简化搜索 ====================
async def search_arxiv_by_title(title: str, max_results: int = 15) -> List[Dict[str, Any]]:
    """按标题搜索 arXiv，返回原始结果列表"""
    url = "http://export.arxiv.org/api/query"
    params = {
        "search_query": f'ti:"{title[:100]}"',
        "start": 0,
        "max_results": max_results,
        "sortBy": "relevance",
        "sortOrder": "descending"
    }
    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(url, params=params, timeout=30) as resp:
                if resp.status == 200:
                    xml_text = await resp.text()
                    root = ET.fromstring(xml_text)
                    ns = {'atom': 'http://www.w3.org/2005/Atom'}
                    entries = root.findall('atom:entry', ns)
                    results = []
                    for entry in entries:
                        title_elem = entry.find('atom:title', ns)
                        title_text = title_elem.text.strip() if title_elem is not None else ""
                        authors = [author.text.strip() for author in entry.findall('atom:author/atom:name', ns) if author.text]
                        summary_elem = entry.find('atom:summary', ns)
                        summary = summary_elem.text.strip() if summary_elem is not None else ""
                        published_elem = entry.find('atom:published', ns)
                        published = published_elem.text if published_elem is not None else ""
                        arxiv_id = ""
                        pdf_url = ""
                        for link in entry.findall('atom:link', ns):
                            href = link.get('href', '')
                            if link.get('title') == 'pdf':
                                pdf_url = href
                            elif 'arxiv.org/abs' in href:
                                arxiv_id = href.split('/abs/')[-1]
                        results.append({
                            "source": "arxiv",
                            "title": title_text,
                            "authors": authors,
                            "summary": summary,
                            "published": published,
                            "arxiv_id": arxiv_id,
                            "pdf_url": pdf_url
                        })
                    print(f"[arXiv] 搜索 '{title[:30]}...' 成功，返回 {len(results)} 条")
                    return results
                else:
                    print(f"[arXiv] HTTP {resp.status}")
                    return []
        except Exception as e:
            print(f"[arXiv] 异常: {e}")
            return []

# ==================== 3. DOAJ 简化搜索（✅ 已最终修复，使用 /search/articles/{query}）====================
async def search_doaj_by_title(title: str, max_results: int = 15) -> List[Dict[str, Any]]:
    """
    按标题搜索 DOAJ (v3 API，正式修复版)
    使用官方搜索端点：/api/v3/search/articles/{query}
    文档：https://doaj.org/api/v3/docs#tag/Search
    """
    # 构建 Lucene 查询：title:"精确短语"
    query = f'title:"{title[:100]}"'
    url = f"https://doaj.org/api/v3/search/articles/{quote(query)}"
    params = {
        "pageSize": max_results
    }
    async with aiohttp.ClientSession(headers=COMMON_HEADERS) as session:
        try:
            async with session.get(url, params=params, timeout=30) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    items = data.get("results", [])  # search 接口返回 results 数组
                    results = []
                    for item in items:
                        bib = item.get("bibjson", {})
                        # DOI
                        doi = next((id.get("id", "") for id in bib.get("identifier", []) if id.get("type") == "doi"), "")
                        # 链接
                        url_link = next((link.get("url", "") for link in bib.get("link", []) if link.get("type") == "fulltext"), "")
                        # 关键词
                        keywords = bib.get("keywords", [])
                        if isinstance(keywords, str):
                            keywords = [keywords]
                        results.append({
                            "source": "doaj",
                            "title": bib.get("title", ""),
                            "authors": [author.get("name", "") for author in bib.get("author", [])],
                            "abstract": bib.get("abstract", ""),
                            "year": bib.get("year", ""),
                            "journal": bib.get("journal", {}).get("title", ""),
                            "keywords": keywords,
                            "doi": doi,
                            "url": url_link,
                            "language": bib.get("language", [""])[0] if bib.get("language") else ""
                        })
                    print(f"[DOAJ] 搜索 '{title[:30]}...' 成功，返回 {len(results)} 条")
                    return results
                else:
                    print(f"[DOAJ] HTTP {resp.status}")
                    return []
        except Exception as e:
            print(f"[DOAJ] 异常: {e}")
            return []

# ==================== 4. Semantic Scholar 简化搜索（延迟避免429）====================
async def search_semantic_scholar_by_title(title: str, max_results: int = 15) -> List[Dict[str, Any]]:
    """按标题搜索 Semantic Scholar，添加固定延迟避免 429"""
    await asyncio.sleep(7)
    url = "https://api.semanticscholar.org/graph/v1/paper/search"
    params = {
        "query": title,
        "limit": max_results,
        "fields": "paperId,title,authors,abstract,year,venue,citationCount,url"
    }
    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(url, params=params, timeout=30) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    papers = data.get("data", [])
                    results = []
                    for paper in papers:
                        results.append({
                            "source": "semantic_scholar",
                            "paper_id": paper.get("paperId", ""),
                            "title": paper.get("title", ""),
                            "authors": [author.get("name", "") for author in paper.get("authors", [])],
                            "abstract": paper.get("abstract", "")[:500] if paper.get("abstract") else "",
                            "year": paper.get("year", ""),
                            "venue": paper.get("venue", ""),
                            "citation_count": paper.get("citationCount", 0),
                            "url": paper.get("url", f"https://www.semanticscholar.org/paper/{paper.get('paperId', '')}")
                        })
                    print(f"[Semantic Scholar] 搜索 '{title[:30]}...' 成功，返回 {len(results)} 条")
                    return results
                elif resp.status == 429:
                    print(f"[Semantic Scholar] HTTP 429 (请求过快)，建议增加延迟时间")
                    return []
                else:
                    print(f"[Semantic Scholar] HTTP {resp.status}")
                    return []
        except Exception as e:
            print(f"[Semantic Scholar] 异常: {e}")
            return []

# ==================== 5. OpenAlex 简化搜索（免费、无限制）====================
async def search_openalex_by_title(title: str, max_results: int = 15) -> List[Dict[str, Any]]:
    """搜索 OpenAlex 数据库（完全免费，不限流，无需 API Key）"""
    url = "https://api.openalex.org/works"
    params = {
        "search": title,
        "per-page": max_results,
        "sort": "relevance_score:desc"
    }
    headers = {"User-Agent": "mailto:2253192196@qq.com"}  # 可替换为您的邮箱
    async with aiohttp.ClientSession(headers=headers) as session:
        try:
            async with session.get(url, params=params, timeout=30) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    results = []
                    for work in data.get("results", []):
                        authors = []
                        for authorship in work.get("authorships", []):
                            author = authorship.get("author", {})
                            if author.get("display_name"):
                                authors.append(author["display_name"])
                        publication_date = work.get("publication_date", "")
                        year = publication_date.split("-")[0] if publication_date else ""
                        venue = work.get("host_venue", {})
                        journal_name = venue.get("display_name", "")
                        doi = work.get("doi", "")
                        if doi and doi.startswith("https://doi.org/"):
                            doi = doi[16:]
                        results.append({
                            "source": "openalex",
                            "title": work.get("title", ""),
                            "authors": authors,
                            "year": year,
                            "doi": doi,
                            "journal": journal_name,
                            "url": work.get("id", "").replace("https://openalex.org/", "https://openalex.org/works/"),
                            "citation_count": work.get("cited_by_count", 0),
                            "type": work.get("type", ""),
                            "abstract": work.get("abstract", "")[:500] if work.get("abstract") else ""
                        })
                    print(f"[OpenAlex] 搜索 '{title[:30]}...' 成功，返回 {len(results)} 条")
                    return results
                else:
                    print(f"[OpenAlex] HTTP {resp.status}")
                    return []
        except Exception as e:
            print(f"[OpenAlex] 异常: {e}")
            return []

# ==================== 6. 综合搜索 ====================
async def search_all_by_title(title: str) -> Dict[str, List[Dict]]:
    """同时搜索所有支持的数据库（并行调用）"""
    tasks = [
        search_crossref_by_title(title),
        search_arxiv_by_title(title),
        search_doaj_by_title(title),
        search_semantic_scholar_by_title(title),
        search_openalex_by_title(title)
    ]
    cross, arxiv, doaj, ss, oa = await asyncio.gather(*tasks, return_exceptions=True)

    results = {
        "crossref": cross if not isinstance(cross, Exception) else [],
        "arxiv": arxiv if not isinstance(arxiv, Exception) else [],
        "doaj": doaj if not isinstance(doaj, Exception) else [],
        "semantic_scholar": ss if not isinstance(ss, Exception) else [],
        "openalex": oa if not isinstance(oa, Exception) else []
    }

    print("\n[综合搜索] 完成，各库命中数：")
    for name, lst in results.items():
        print(f"  {name}: {len(lst)} 条")
    return results


# ==================== 兼容原 Agent 接口 ====================
async def query_crossref(parsed_ref: Dict[str, Any], email: str = "2253192196@qq.com") -> Dict[str, Any]:
    """兼容原接口：通过 parsed_ref 查询 Crossref"""
    print("query_crossref 被调用")
    start = datetime.now()
    result = {
        "source": "crossref",
        "found": False,
        "success": False,
        "error": None,
        "data": {},
        "match_score": 0.0,
        "response_time": 0.0
    }
    title = parsed_ref.get("title", "").strip()
    if not title:
        result["error"] = "无标题"
        result["success"] = True
        return result
    try:
        full_results = await search_crossref_by_title(title, max_results=15)
        if full_results:
            result["found"] = True
            result["success"] = True
            best = full_results[0]
            result["data"] = best
            result["data"]["full_results"] = full_results
            if title.lower() in best.get("title", "").lower() or best.get("title", "").lower() in title.lower():
                result["match_score"] = 0.8
            else:
                result["match_score"] = 0.5
        else:
            result["found"] = False
            result["success"] = True
    except Exception as e:
        result["error"] = str(e)
    result["response_time"] = (datetime.now() - start).total_seconds()
    return result


async def query_arxiv(parsed_ref: Dict[str, Any]) -> Dict[str, Any]:
    """兼容原接口：通过 parsed_ref 查询 arXiv"""
    print("query_arxiv 被调用")
    start = datetime.now()
    result = {
        "source": "arxiv",
        "found": False,
        "success": False,
        "error": None,
        "data": {},
        "match_score": 0.0,
        "response_time": 0.0
    }
    title = parsed_ref.get("title", "").strip()
    if not title:
        result["error"] = "无标题"
        result["success"] = True
        return result
    try:
        full_results = await search_arxiv_by_title(title, max_results=10)
        if full_results:
            result["found"] = True
            result["success"] = True
            best = full_results[0]
            result["data"] = best
            result["data"]["full_results"] = full_results
            if title.lower() in best.get("title", "").lower():
                result["match_score"] = 0.7
            else:
                result["match_score"] = 0.5
        else:
            result["found"] = False
            result["success"] = True
    except Exception as e:
        result["error"] = str(e)
    result["response_time"] = (datetime.now() - start).total_seconds()
    return result


# ==================== OpenAlex 兼容接口 ====================
async def query_openalex(parsed_ref: Dict[str, Any]) -> Dict[str, Any]:
    """
    兼容原 Agent 接口：通过 parsed_ref 查询 OpenAlex
    """
    print("query_openalex 被调用")
    start = datetime.now()
    result = {
        "source": "openalex",
        "found": False,
        "success": False,
        "error": None,
        "data": {},
        "match_score": 0.0,
        "response_time": 0.0
    }
    title = parsed_ref.get("title", "").strip()
    if not title:
        result["error"] = "无标题"
        result["success"] = True
        return result
    try:
        full_results = await search_openalex_by_title(title, max_results=10)
        if full_results:
            result["found"] = True
            result["success"] = True
            best = full_results[0]
            result["data"] = best
            result["data"]["full_results"] = full_results
            # 匹配分
            if title.lower() in best.get("title", "").lower():
                result["match_score"] = 0.7
            else:
                result["match_score"] = 0.5
        else:
            result["found"] = False
            result["success"] = True
    except Exception as e:
        result["error"] = str(e)
    result["response_time"] = (datetime.now() - start).total_seconds()
    return result


# ==================== 新增：Semantic Scholar 兼容接口 ====================
async def query_semantic_scholar(parsed_ref: Dict[str, Any]) -> Dict[str, Any]:
    """
    兼容原 Agent 接口：通过 parsed_ref 查询 Semantic Scholar
    """
    print("query_semantic_scholar 被调用")
    start = datetime.now()
    result = {
        "source": "semantic_scholar",
        "found": False,
        "success": False,
        "error": None,
        "data": {},
        "match_score": 0.0,
        "response_time": 0.0
    }
    title = parsed_ref.get("title", "").strip()
    if not title:
        result["error"] = "无标题"
        result["success"] = True
        return result
    try:
        full_results = await search_semantic_scholar_by_title(title, max_results=10)
        if full_results:
            result["found"] = True
            result["success"] = True
            best = full_results[0]
            result["data"] = best
            result["data"]["full_results"] = full_results
            # 匹配分：基于标题包含关系
            if title.lower() in best.get("title", "").lower():
                result["match_score"] = 0.7
            else:
                result["match_score"] = 0.5
        else:
            result["found"] = False
            result["success"] = True
    except Exception as e:
        result["error"] = str(e)
    result["response_time"] = (datetime.now() - start).total_seconds()
    return result


async def query_doaj(parsed_ref: Dict[str, Any]) -> Dict[str, Any]:
    """兼容原接口：通过 parsed_ref 查询 DOAJ"""
    print("query_doaj 被调用")
    start = datetime.now()
    result = {
        "source": "doaj",
        "found": False,
        "success": False,
        "error": None,
        "data": {},
        "match_score": 0.0,
        "response_time": 0.0
    }
    title = parsed_ref.get("title", "").strip()
    if not title:
        result["error"] = "无标题"
        result["success"] = True
        return result
    try:
        full_results = await search_doaj_by_title(title, max_results=10)
        if full_results:
            result["found"] = True
            result["success"] = True
            best = full_results[0]
            result["data"] = best
            result["data"]["full_results"] = full_results
            result["match_score"] = 0.6
        else:
            result["found"] = False
            result["success"] = True
    except Exception as e:
        result["error"] = str(e)
    result["response_time"] = (datetime.now() - start).total_seconds()
    return result

# ==================== 导出公共接口 ====================
__all__ = [
    "search_crossref_by_title",
    "search_arxiv_by_title",
    "search_doaj_by_title",
    "search_semantic_scholar_by_title",
    "search_openalex_by_title",
    "search_all_by_title",
    "query_crossref",
    "query_arxiv",
    "query_doaj",
    "query_openalex",
    "query_semantic_scholar",
]