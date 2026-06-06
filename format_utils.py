# reference_formatter.py
"""
参考文献格式验证与校准模块
负责解析参考文献文本、提取字段、验证格式合法性、校准字段格式
"""
import re
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum


class DocumentType(Enum):
    """文献类型枚举"""
    JOURNAL = "journal"
    BOOK = "book"
    CONFERENCE = "conference"
    DISSERTATION = "dissertation"
    REPORT = "report"
    STANDARD = "standard"
    NEWSPAPER = "newspaper"
    PATENT = "patent"
    ELECTRONIC = "electronic"
    UNKNOWN = "unknown"


@dataclass
class ParsedReference:
    """解析后的参考文献数据类（格式验证/校准结果）"""
    raw_text: str
    title: Optional[str] = None
    authors: List[str] = field(default_factory=list)
    year: Optional[str] = None
    doi: Optional[str] = None
    document_type: str = "unknown"
    journal: Optional[str] = None
    publisher: Optional[str] = None
    volume: Optional[str] = None
    issue: Optional[str] = None
    pages: Optional[str] = None
    isbn: Optional[str] = None
    has_chinese: bool = False
    has_doi: bool = False
    is_preprint_likely: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典（便于MCP调用）"""
        return {
            "raw_text": self.raw_text[:100] + ("..." if len(self.raw_text) > 100 else ""),
            "title": self.title,
            "authors": self.authors,
            "year": self.year,
            "doi": self.doi,
            "document_type": self.document_type,
            "has_chinese": self.has_chinese,
            "has_doi": self.has_doi,
            "is_preprint_likely": self.is_preprint_likely,
            "journal": self.journal,
            "publisher": self.publisher,
            "volume": self.volume,
            "issue": self.issue,
            "pages": self.pages,
            "isbn": self.isbn
        }


class ReferenceParser:
    """参考文献格式验证与校准核心类"""

    # 定义文献类型标识映射
    DOC_TYPE_MAP = {
        'J': 'journal',
        'M': 'book',
        'C': 'conference',
        'D': 'dissertation',
        'R': 'report',
        'S': 'standard',
        'N': 'newspaper',
        'P': 'patent',
        'EB': 'electronic'
    }

    def __init__(self):
        self.compiled_patterns = self._compile_patterns()

    def _compile_patterns(self) -> Dict[str, re.Pattern]:
        """编译格式验证常用的正则表达式模式"""
        return {
            'doi': re.compile(r'\b(10\.\d{4,}/[\S]+[^.;,\s])\b'),
            'year': re.compile(r'\b(19|20)\d{2}\b'),
            'chinese': re.compile(r'[\u4e00-\u9fa5]'),
            'doc_type': re.compile(r'\[([A-Z]+)\]'),
            'pages': re.compile(r'(\d{1,4})\s*[-~]\s*(\d{1,4})'),
            'volume_issue': re.compile(r'(\d{1,4})\s*\(\s*(\d{1,4})\s*\)'),
            'isbn': re.compile(r'ISBN\s*[:：]?\s*([\d\-Xx]+)', re.I),
            'index': re.compile(r'^\[\d+\]\s*'),
            'author_split': re.compile(r'[，,;；、]\s*'),
            'publisher': re.compile(r'([\u4e00-\u9fa5]+)[：:]\s*([^，,.]+?)(?=[，,.]|$)'),
            'preprint_keywords': re.compile(r'arxiv|preprint|预印本', re.I),
            'chinese_author_title': re.compile(r'^([^。]+?)[.。]\s*(.+?)(?:\s*\[[A-Z]+\]|\s*[.,。]|$)'),
            # 英文作者/标题分隔更可靠的是“句点”，而不是逗号（避免 "Lastname, Firstname. Title" 被误切）
            'english_author_title': re.compile(r'^([A-Za-z].+?)\.\s*(.+?)(?:\s*\[[A-Z]+\]|\.|$)')
        }

    def validate_format(self, ref_text: str) -> bool:
        """验证参考文献基本格式合法性"""
        if not ref_text or len(ref_text.strip()) < 10:
            return False
        # 至少包含年份/DOI/作者+标题其中一项核心信息
        has_year = bool(self.compiled_patterns['year'].search(ref_text))
        has_doi = bool(self.compiled_patterns['doi'].search(ref_text))
        has_author_title = bool(
            self.compiled_patterns['chinese_author_title'].search(ref_text) or
            self.compiled_patterns['english_author_title'].search(ref_text)
        )
        return has_year or has_doi or has_author_title

    def calibrate_format(self, ref_text: str) -> str:
        """校准参考文献格式（清理冗余字符、统一分隔符）"""
        # 移除首尾空白、多余换行
        calibrated = ref_text.strip().replace('\n', ' ').replace('\r', '')
        # 移除重复空格
        calibrated = re.sub(r'\s+', ' ', calibrated)
        # 统一中英文标点（仅校准分隔符）
        calibrated = calibrated.replace('，', ',').replace('。', '.').replace('：', ':')
        # 移除冗余的[]符号（非文献类型标记）
        calibrated = re.sub(r'\[|\](?![A-Z])', '', calibrated)
        return calibrated

    def parse(self, ref_text: str) -> ParsedReference:
        """解析+验证+校准单条参考文献，返回结构化结果"""
        # 基础格式校准
        calibrated_text = self.calibrate_format(ref_text)
        # 创建基础对象
        parsed = ParsedReference(raw_text=ref_text)

        # 基础格式验证
        parsed.has_chinese = bool(self.compiled_patterns['chinese'].search(calibrated_text))
        parsed.is_preprint_likely = bool(self.compiled_patterns['preprint_keywords'].search(calibrated_text))

        # 解析并校准各字段
        self._parse_doi(parsed, calibrated_text)
        self._parse_year(parsed, calibrated_text)
        self._parse_document_type(parsed, calibrated_text)
        self._parse_authors_and_title(parsed, calibrated_text)
        self._parse_journal_info(parsed, calibrated_text)
        self._parse_publisher(parsed, calibrated_text)
        self._parse_isbn(parsed, calibrated_text)
        self._parse_volume_issue_pages(parsed, calibrated_text)

        return parsed

    def _parse_doi(self, parsed: ParsedReference, text: str):
        """解析并校准DOI字段"""
        doi_match = self.compiled_patterns['doi'].search(text)
        if doi_match:
            parsed.doi = doi_match.group(1).strip()
            parsed.has_doi = True

    def _parse_year(self, parsed: ParsedReference, text: str):
        """解析并校准年份字段"""
        year_match = self.compiled_patterns['year'].search(text)
        if year_match:
            parsed.year = year_match.group().strip()

    def _parse_document_type(self, parsed: ParsedReference, text: str):
        """解析并校准文献类型字段"""
        type_match = self.compiled_patterns['doc_type'].search(text)
        if type_match:
            type_code = type_match.group(1)
            parsed.document_type = self.DOC_TYPE_MAP.get(type_code, 'unknown')

    def _parse_authors_and_title(self, parsed: ParsedReference, text: str):
        """解析并校准作者和标题字段（修复版）"""
        text_without_index = self.compiled_patterns['index'].sub('', text)

        # 中文格式：作者。标题[文献类型]
        if parsed.has_chinese:
            match = self.compiled_patterns['chinese_author_title'].search(text_without_index)
            if match:
                authors_part, title_part = match.groups()
                authors = authors_part.split('、') if '、' in authors_part else [authors_part]
                parsed.authors = [a.strip() for a in authors if a.strip()]
                parsed.title = title_part.strip()
                return

        # 英文格式：作者. 标题. 期刊...
        match = self.compiled_patterns['english_author_title'].search(text_without_index)
        if match:
            authors_part, title_part = match.groups()
            authors = authors_part.split(',') if ',' in authors_part else [authors_part]
            parsed.authors = [a.strip() for a in authors if a.strip()]
            parsed.title = title_part.strip()
            return

        # 后备校准策略：按句点分割
        if '.' in text_without_index:
            parts = text_without_index.split('.', 1)
            if len(parts) == 2:
                parsed.authors = [parts[0].strip()]
                title_end = parts[1].find('.')
                if title_end != -1:
                    parsed.title = parts[1][:title_end].strip()
                else:
                    type_match = self.compiled_patterns['doc_type'].search(parts[1])
                    parsed.title = parts[1][:type_match.start()].strip() if type_match else parts[1].strip()

        # 最终兜底：取前50字符作为标题
        if not parsed.title:
            parsed.title = text_without_index[:50].strip()

    def _parse_journal_info(self, parsed: ParsedReference, text: str):
        """解析并校准期刊信息字段"""
        if parsed.document_type != 'journal':
            return
        pattern = r'\[J\]\s*[.。]?\s*([^，,.]+?)[，,.]'
        match = re.search(pattern, text)
        if match:
            parsed.journal = match.group(1).strip()

    def _parse_publisher(self, parsed: ParsedReference, text: str):
        """解析并校准出版社字段"""
        if parsed.document_type != 'book':
            return
        match = self.compiled_patterns['publisher'].search(text)
        if match:
            parsed.publisher = match.group(2).strip()

    def _parse_isbn(self, parsed: ParsedReference, text: str):
        """解析并校准ISBN字段"""
        match = self.compiled_patterns['isbn'].search(text)
        if match:
            parsed.isbn = match.group(1).strip()

    def _parse_volume_issue_pages(self, parsed: ParsedReference, text: str):
        """解析并校准卷、期、页码字段"""
        volume_issue_match = self.compiled_patterns['volume_issue'].search(text)
        if volume_issue_match:
            parsed.volume = volume_issue_match.group(1).strip()
            parsed.issue = volume_issue_match.group(2).strip()

        pages_match = self.compiled_patterns['pages'].search(text)
        if pages_match:
            parsed.pages = f"{pages_match.group(1)}-{pages_match.group(2)}"



if __name__ == '__main__':
    parser = ReferenceParser()
    ref_txt = "[1] 王小二， 张伟. 深度学习在图像识别中的应用[J]. 计算机学报, 2023, 46(5): 1024-1035. doi: 10.1234/j.issn.1000.2023.05.01"
    parser_result = parser.parse(ref_txt)
    print(parser_result.to_dict())