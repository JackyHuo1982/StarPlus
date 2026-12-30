"""China-Textbook-New 教材目录抓取、TOC 缓存与知识点教材坐标挂载脚本。

职责：
1. 只读读取 china-textbook-new/catalog.json（239 本小学/初中教材）。
2. 可选通过 --fetch-toc 礼貌限速（并发 4 线程，超时 15s）抓取 kebiao.org 章节目录，
   并缓存到 toc_cache.json；后续默认读取本地缓存离线幂等重跑。
3. 保守精准匹配知识点与教材章节页码：
   - 严格限定 subject == tb.subject 且 grade_level == tb.stage；
   - grade_detail 或 kgraph_ids 显式带年级/册次且与教材冲突时跳过；
   - 同册次同出版社给小加分并优先；
   - 支持 exact / contains / token / chapter_prefix 四档保守匹配；
   - 每个 (knowledge_id, textbook_id) 最多保留得分最高的 2 条章节。
4. 幂等写入 textbook_catalog 与 knowledge_textbook_refs。

零新增重型依赖：仅使用 Python 标准库与现有 SQLAlchemy / ORM 模型。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

# 允许从仓库根目录直接执行
_REPO_ROOT = Path(__file__).resolve().parents[1]
_API_ROOT = _REPO_ROOT / "apps" / "api"
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from sqlalchemy import inspect, select, text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine  # noqa: E402

from app.db.models import KnowledgeTextbookRef, TextbookCatalog  # noqa: E402

DEFAULT_DATA_DIR = Path(r"d:\Gemini\StarPlus-data\china-textbook-new")
DEFAULT_CATALOG_PATH = DEFAULT_DATA_DIR / "catalog.json"
DEFAULT_TOC_CACHE_PATH = DEFAULT_DATA_DIR / "toc_cache.json"

STAGE_MAP = {
    "小学": "primary",
    "初中": "junior_high",
}

SUBJECT_MAP = {
    "数学": "math",
    "语文": "chinese",
    "英语": "english",
    "物理": "physics",
    "化学": "chemistry",
    "生物学": "biology",
    "历史": "history",
    "地理": "geography",
    "地理图册": "geography_atlas",
    "道德与法治": "politics",
    "科学": "science",
    "音乐": "music",
    "美术": "art",
    "体育与健康": "pe",
}

PUBLISHER_CODE_MAP = {
    "rjb": ("人教",),
    "bsdb": ("北师大",),
    "sjb": ("苏教",),
    "hjb": ("沪教",),
    "zjb": ("浙教",),
    "jkb": ("教科",),
    "ylb": ("译林",),
    "bjb": ("北京",),
}

_CN_GRADE_MAP = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

# 纯栏目/汇总条目：保留在 toc_json 中，但不参与知识点挂载匹配
_GENERIC_TITLES = {
    "小结",
    "复习与提高",
    "整理与提升",
    "整理与复习",
    "复习题",
    "总复习",
    "回顾与思考",
    "数学活动",
    "数学游戏",
    "学习准备",
    "综合与实践",
    "附录",
    "后记",
    "前言",
    "致同学",
    "编者的话",
    "索引",
    "词汇表",
    "阅读与思考",
    "阅读与写作",
    "名著导读",
    "写作",
    "口语交际",
    "综合性学习",
    "课外古诗词诵读",
    "实验与探究",
    "跨学科实践",
    "物理在线",
    "科学世界",
    "探究实践",
    "练习",
    "活动",
    "单元小结",
    "本章小结",
    "单元复习",
    "本节复习",
    "快乐读书吧",
    "语文园地",
    "识字",
    "口语交际",
    "习作",
    "写字表",
    "识字表",
    "词语表",
}

_LEVEL1_RE = re.compile(
    r"^(第[一二三四五六七八九十\d]+[章单元部篇]|绪论|引言|附录|综合与实践|总复习|整理与复习|"
    r"[一二三四五六七八九十]+[\s、.]\s*\S+|Unit\s+\d+|Module\s+\d+)",
    re.IGNORECASE,
)

_PREFIX_STRIP_RE = re.compile(
    r"^(?:"
    r"第[一二三四五六七八九十\d]+[章单元节课题课篇部]\s*|"
    r"课题\s*\d+\s*|"
    r"实验活动\s*\d+\s*|"
    r"跨学科实践活动\s*\d+\s*|"
    r"探究\s*\d+\s*|"
    r"\d+(?:\.\d+)+\s*|"
    r"[一二三四五六七八九十]+[、.．]\s*|"
    r"[一二三四五六七八九十]+\s+(?=[\u4e00-\u9fffA-Za-z0-9])|"
    r"\d+[、.．]\s*"
    r")+",
    re.IGNORECASE,
)

_PAGE_NUM_RE = re.compile(r"第\s*(\d+)\s*页")
_GRADE_DETAIL_RE = re.compile(r"([1-9一二三四五六七八九])年级\s*([上下]?)(?:册)?")
_KGRAPH_PREFIX_RE = re.compile(r"^[a-z]+_(\d+)([ab]?)_([a-z0-9]+)_", re.IGNORECASE)
_CLEAN_PUNCT_RE = re.compile(r"[\s\u3000·•.,，。;；:：!！?？()（）\[\]【】《》“”\"'‘’、—\-–～~]+")


def _clean_text(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def _normalize_match_text(val: str) -> str:
    s = _clean_text(val).lower()
    s = _CLEAN_PUNCT_RE.sub("", s)
    return s


def strip_chapter_prefix(title: str) -> str:
    """去除章节编号前缀（如 '1.1 '、'课题2 '、'第3节 '、'一 '）。"""
    t = _clean_text(title)
    t = _PREFIX_STRIP_RE.sub("", t).strip()
    return t


def _infer_toc_level(title: str) -> int:
    t = _clean_text(title)
    if _LEVEL1_RE.match(t) and not re.match(r"^\d+\.\d+", t):
        # 例如 "第1课" / "第2节" / "第3单元" 中，课/节归 level=2
        if re.match(r"^第[一二三四五六七八九十\d]+[节课]", t):
            return 2
        return 1
    return 2


def _is_generic_toc_title(raw_title: str, core_title: str) -> bool:
    for candidate in (_clean_text(raw_title), _clean_text(core_title)):
        norm = _normalize_match_text(candidate)
        if not norm:
            return True
        if candidate in _GENERIC_TITLES or norm in _GENERIC_TITLES:
            return True
        if re.fullmatch(r"(?:语文园地|练习|复习|单元复习|复习题|附录|实验活动|综合练习)[一二三四五六七八九十\d]*", norm):
            return True
        if re.fullmatch(r"第[一二三四五六七八九十\d]+单元(?:小结|复习|整理与提升|复习与提高)", norm):
            return True
        if norm.startswith(("阅读与思考", "整理与提升", "复习与提高", "科学世界", "物理在线")):
            return True
        if re.fullmatch(r"lesson\d+|review\d*", norm, re.IGNORECASE):
            return True
    return False


class _KebiaoTOCParser(HTMLParser):
    """解析 kebiao.org 教材详情页中的 <li><a href="/textbook-units/...">...</a> <span class="kbp-note">第 X 页</span></li>。"""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.items: list[dict[str, Any]] = []
        self._in_li = False
        self._in_unit_a = False
        self._in_note_span = False
        self._current_href: str | None = None
        self._current_title_parts: list[str] = []
        self._current_note_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "li":
            self._in_li = True
            self._current_href = None
            self._current_title_parts = []
            self._current_note_parts = []
        elif tag == "a" and self._in_li:
            href = attr_map.get("href") or ""
            if "/textbook-units/" in href:
                self._in_unit_a = True
                self._current_href = urllib.parse.urljoin(self.base_url, href)
                self._current_title_parts = []
        elif tag == "span" and self._in_li and self._current_href:
            cls = attr_map.get("class") or ""
            if "kbp-note" in cls.split():
                self._in_note_span = True
                self._current_note_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_unit_a:
            self._current_title_parts.append(data)
        elif self._in_note_span:
            self._current_note_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_unit_a:
            self._in_unit_a = False
        elif tag == "span" and self._in_note_span:
            self._in_note_span = False
        elif tag == "li" and self._in_li:
            if self._current_href:
                title = _clean_text("".join(self._current_title_parts))
                if title:
                    note = _clean_text("".join(self._current_note_parts))
                    m_page = _PAGE_NUM_RE.search(note)
                    page_no = int(m_page.group(1)) if m_page else None
                    self.items.append(
                        {
                            "title": title[:200],
                            "page": page_no,
                            "level": _infer_toc_level(title),
                            "unit_url": self._current_href,
                        }
                    )
            self._in_li = False
            self._current_href = None
            self._current_title_parts = []
            self._current_note_parts = []


def parse_toc_html(html: str, base_url: str = "https://www.kebiao.org/") -> list[dict[str, Any]]:
    parser = _KebiaoTOCParser(base_url)
    parser.feed(html)
    parser.close()
    return parser.items


def _fetch_single_toc(url: str, *, timeout: float = 15.0) -> tuple[str, list[dict[str, Any]], str | None]:
    time.sleep(0.15)  # 礼貌限速
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "StarPlus-TextbookCatalog/1.0 (+local educational indexing)",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
        html = raw.decode("utf-8", errors="replace")
        toc = parse_toc_html(html, url)
        return url, toc, None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return url, [], str(exc)


def load_or_fetch_toc_cache(
    books: list[dict[str, Any]],
    cache_path: Path,
    *,
    fetch_toc: bool = False,
    force_refetch: bool = False,
    max_workers: int = 4,
    timeout: float = 15.0,
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    cache: dict[str, dict[str, Any]] = {}
    if cache_path.exists():
        try:
            loaded = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cache = loaded
        except json.JSONDecodeError:
            cache = {}

    urls = sorted({str(b["kebiao_url"]).strip() for b in books if b.get("kebiao_url")})
    fetch_stats = {"total_urls": len(urls), "cache_hits": 0, "fetched_ok": 0, "fetched_failed": 0, "empty_toc": 0}

    to_fetch: list[str] = []
    for u in urls:
        entry = cache.get(u)
        if not force_refetch and isinstance(entry, dict) and entry.get("toc") and not entry.get("error"):
            fetch_stats["cache_hits"] += 1
        elif fetch_toc:
            to_fetch.append(u)

    if to_fetch:
        now_iso = datetime.now(timezone.utc).isoformat()
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(_fetch_single_toc, u, timeout=timeout): u for u in to_fetch}
            for fut in as_completed(futures):
                u, toc, err = fut.result()
                if err:
                    fetch_stats["fetched_failed"] += 1
                    cache[u] = {"toc": [], "synced_at": None, "error": err}
                else:
                    if not toc:
                        fetch_stats["empty_toc"] += 1
                    fetch_stats["fetched_ok"] += 1
                    cache[u] = {"toc": toc, "synced_at": now_iso, "error": None}

        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")

    return cache, fetch_stats


def _parse_grade_detail(grade_detail: str | None) -> tuple[int | None, str | None, str | None]:
    """从 grade_detail 提取 (grade_num, volume_hint, chapter_hint)。"""
    if not grade_detail:
        return None, None, None
    gd = _clean_text(grade_detail)
    grade_num: int | None = None
    volume_hint: str | None = None
    m = _GRADE_DETAIL_RE.search(gd)
    if m:
        g_raw, sem = m.group(1), m.group(2)
        grade_num = int(g_raw) if g_raw.isdigit() else _CN_GRADE_MAP.get(g_raw)
        if sem == "上":
            volume_hint = "上册"
        elif sem == "下":
            volume_hint = "下册"
    chapter_hint: str | None = None
    if "·" in gd:
        tail = gd.split("·", 1)[1].strip()
        if tail and not tail.endswith("版") and "必修" not in tail:
            chapter_hint = tail
    return grade_num, volume_hint, chapter_hint


def _extract_kgraph_coords(source_ref: dict[str, Any] | None) -> list[tuple[int, str | None, str]]:
    """从 source_ref.kgraph_ids 提取 (grade_num, volume_hint, pub_code)。"""
    if not isinstance(source_ref, dict):
        return []
    kg_ids = source_ref.get("kgraph_ids") or []
    if not isinstance(kg_ids, list):
        return []
    out: list[tuple[int, str | None, str]] = []
    for raw in kg_ids:
        m = _KGRAPH_PREFIX_RE.match(_clean_text(raw))
        if not m:
            continue
        g_num = int(m.group(1))
        sem = m.group(2).lower()
        pub = m.group(3).lower()
        vol = "上册" if sem == "a" else ("下册" if sem == "b" else None)
        out.append((g_num, vol, pub))
    return out


def _edition_matches_pub(edition: str, pub_code: str) -> bool:
    keywords = PUBLISHER_CODE_MAP.get(pub_code)
    if not keywords:
        return False
    return any(kw in edition for kw in keywords)


def _jaccard_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    bigrams_a = {a[i : i + 2] for i in range(len(a) - 1)} if len(a) >= 2 else {a}
    bigrams_b = {b[i : i + 2] for i in range(len(b) - 1)} if len(b) >= 2 else {b}
    chars_a, chars_b = set(a), set(b)
    bg_inter = len(bigrams_a & bigrams_b)
    bg_union = len(bigrams_a | bigrams_b)
    ch_inter = len(chars_a & chars_b)
    ch_union = len(chars_a | chars_b)
    bg_j = (bg_inter / bg_union) if bg_union else 0.0
    ch_j = (ch_inter / ch_union) if ch_union else 0.0
    return 0.65 * bg_j + 0.35 * ch_j


def match_knowledge_to_textbooks(
    nodes: list[dict[str, Any]],
    textbooks: list[dict[str, Any]],
    *,
    max_refs_per_book: int = 2,
) -> list[dict[str, Any]]:
    """保守精准匹配知识点与教材章节目录。"""
    # 预处理教材 TOC 条目，按 (subject, stage) 分桶
    tb_by_bucket: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for tb in textbooks:
        toc = tb.get("toc_json") or []
        if not toc:
            continue
        prepared_entries: list[dict[str, Any]] = []
        for entry in toc:
            title = _clean_text(entry.get("title"))
            core = strip_chapter_prefix(title)
            if _is_generic_toc_title(title, core):
                continue
            norm_core = _normalize_match_text(core)
            if len(norm_core) < 2:
                continue
            prepared_entries.append(
                {
                    "title": title[:200],
                    "page": entry.get("page"),
                    "core": core,
                    "norm_core": norm_core,
                }
            )
        if prepared_entries:
            tb_by_bucket[(tb["subject"], tb["stage"])].append({**tb, "_entries": prepared_entries})

    refs: list[dict[str, Any]] = []

    for node in nodes:
        bucket = tb_by_bucket.get((node["subject"], node["grade_level"]))
        if not bucket:
            continue
        node_name_norm = _normalize_match_text(node["name"])
        if len(node_name_norm) < 2:
            continue

        gd_grade, gd_vol, gd_chapter = _parse_grade_detail(node.get("grade_detail"))
        gd_chapter_norm = _normalize_match_text(strip_chapter_prefix(gd_chapter)) if gd_chapter else ""
        kg_coords = _extract_kgraph_coords(node.get("source_ref"))

        # 计算所有候选教材的匹配
        per_book_candidates: list[tuple[bool, list[dict[str, Any]]]] = []
        has_any_same_volume = False

        for tb in bucket:
            tb_grade = int(tb["grade"])
            tb_vol = str(tb["volume"])
            tb_edition = str(tb["edition"])

            # 1. grade_detail 年级冲突严格跳过
            if gd_grade is not None and gd_grade != tb_grade:
                continue
            # 2. grade_detail 明确含上/下册且与教材册次不符（全一册除外）时跳过
            if gd_vol and tb_vol != "全一册" and gd_vol != tb_vol:
                continue

            # 3. kgraph_ids 显式册次校验与加分
            exact_vol_match = False
            pub_match = False
            if kg_coords:
                grade_ok = False
                for kg_g, kg_vol, kg_pub in kg_coords:
                    if kg_g == tb_grade and (kg_vol is None or tb_vol == "全一册" or kg_vol == tb_vol):
                        grade_ok = True
                        if kg_vol == tb_vol or (kg_vol is None and tb_vol == "全一册"):
                            exact_vol_match = True
                        if _edition_matches_pub(tb_edition, kg_pub):
                            pub_match = True
                if not grade_ok:
                    continue

            strict_same_vol = exact_vol_match or (gd_grade == tb_grade and gd_vol == tb_vol)
            bonus = (0.05 if exact_vol_match else 0.0) + (0.03 if pub_match else 0.0)

            book_matches: list[dict[str, Any]] = []
            seen_titles: set[str] = set()

            for ent in tb["_entries"]:
                t_norm = ent["norm_core"]
                title = ent["title"]
                if title in seen_titles:
                    continue

                method: str | None = None
                score = 0.0

                # 档位 1: exact
                if node_name_norm == t_norm and len(t_norm) >= 2:
                    method = "exact"
                    score = 1.0
                # 档位 2: chapter_prefix（grade_detail 里的章节名与 TOC 标题一致）
                elif (
                    gd_chapter_norm
                    and len(gd_chapter_norm) >= 3
                    and (gd_chapter_norm == t_norm or (len(t_norm) >= 3 and (gd_chapter_norm in t_norm or t_norm in gd_chapter_norm)))
                ):
                    ratio = min(len(gd_chapter_norm), len(t_norm)) / max(len(gd_chapter_norm), len(t_norm))
                    if ratio >= 0.55:
                        method = "chapter_prefix"
                        score = round(min(1.0, 0.80 + 0.14 * ratio + bonus), 4)
                # 档位 3: contains（保守长度占比门槛，防止单/双字高频词乱挂）
                elif len(t_norm) >= 3 and len(node_name_norm) >= 2 and (t_norm in node_name_norm or node_name_norm in t_norm):
                    ratio = min(len(t_norm), len(node_name_norm)) / max(len(t_norm), len(node_name_norm))
                    if ratio >= 0.45:
                        method = "contains"
                        score = round(min(0.98, 0.82 + 0.10 * ratio + bonus), 4)
                # 档位 4: token Jaccard（仅限同年级同册且长标题；双方均含数字时必须有交集，防 7的乘法口诀 误挂 5的乘法口诀）
                elif strict_same_vol and len(t_norm) >= 4 and len(node_name_norm) >= 3:
                    nums_node = set(re.findall(r"\d+", node_name_norm))
                    nums_toc = set(re.findall(r"\d+", t_norm))
                    if nums_node and nums_toc and not (nums_node & nums_toc):
                        continue
                    sim = _jaccard_similarity(node_name_norm, t_norm)
                    if sim >= 0.65:
                        method = "token"
                        score = round(min(0.95, sim + bonus), 4)

                if method is not None:
                    seen_titles.add(title)
                    book_matches.append(
                        {
                            "knowledge_id": node["id"],
                            "textbook_id": tb["id"],
                            "chapter_title": title,
                            "page_no": ent["page"],
                            "match_method": method,
                            "match_score": score,
                        }
                    )

            if book_matches:
                # 排序：得分降序，exact 优先，page 升序
                method_rank = {"exact": 0, "contains": 1, "chapter_prefix": 2, "token": 3}
                book_matches.sort(
                    key=lambda x: (
                        -x["match_score"],
                        method_rank.get(x["match_method"], 9),
                        x["page_no"] if x["page_no"] is not None else 99999,
                    )
                )
                top = book_matches[:max_refs_per_book]
                if exact_vol_match and pub_match:
                    has_any_same_volume = True
                per_book_candidates.append((exact_vol_match and pub_match, top))

        # 若节点有同册同版精确命中，则仅保留同册同版（避免同名多版噪音，仍保留多版时也允许无精确命中时全量）
        for is_exact_pub_vol, top in per_book_candidates:
            if has_any_same_volume and not is_exact_pub_vol:
                continue
            refs.extend(top)

    return refs


def _build_textbook_records(
    catalog_path: Path,
    toc_cache: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    raw_books = payload.get("books") if isinstance(payload, dict) else payload
    if not isinstance(raw_books, list):
        raise ValueError(f"catalog.json 格式异常：{catalog_path}")

    records: list[dict[str, Any]] = []
    for b in raw_books:
        stage_raw = _clean_text(b.get("stage"))
        stage = STAGE_MAP.get(stage_raw)
        if not stage:
            continue
        subj_label = _clean_text(b.get("subject"))
        subject = SUBJECT_MAP.get(subj_label, "other")
        status_label = _clean_text(b.get("status"))
        is_rev_2022 = ("2022" in status_label) and ("修订" in status_label)
        kebiao_url = _clean_text(b.get("kebiao_url")) or None
        platform_url = _clean_text(b.get("platform_url")) or None

        toc_json: list[dict[str, Any]] = []
        toc_synced_at: datetime | None = None
        if kebiao_url and kebiao_url in toc_cache:
            entry = toc_cache[kebiao_url]
            if isinstance(entry, dict) and isinstance(entry.get("toc"), list) and entry["toc"]:
                toc_json = entry["toc"]
                raw_ts = entry.get("synced_at")
                if isinstance(raw_ts, str) and raw_ts:
                    try:
                        toc_synced_at = datetime.fromisoformat(raw_ts)
                    except ValueError:
                        toc_synced_at = None

        records.append(
            {
                "id": uuid.uuid4(),
                "sha256": _clean_text(b.get("sha256")),
                "stage": stage,
                "subject": subject,
                "subject_label": subj_label[:32],
                "grade": int(b.get("grade") or 0),
                "volume": _clean_text(b.get("volume"))[:32],
                "edition": _clean_text(b.get("edition"))[:64],
                "status_label": status_label[:64],
                "is_revised_2022": is_rev_2022,
                "pages": int(b.get("pages") or 0),
                "bytes": int(b.get("bytes") or 0),
                "repo_path": _clean_text(b.get("path"))[:256],
                "platform_url": platform_url,
                "kebiao_url": kebiao_url,
                "source_name": _clean_text(b.get("source"))[:128],
                "toc_json": toc_json,
                "toc_synced_at": toc_synced_at,
            }
        )
    return records


async def _load_db_readonly(
    engine: AsyncEngine,
) -> tuple[list[dict[str, Any]], dict[str, uuid.UUID], set[tuple[uuid.UUID, uuid.UUID, str]], bool]:
    """只读加载 knowledge_nodes 与已有 textbook_catalog / knowledge_textbook_refs。"""
    async with engine.connect() as conn:
        def _inspect_tables(sync_conn: Any) -> tuple[set[str], set[str]]:
            insp = inspect(sync_conn)
            tables = set(insp.get_table_names())
            kn_cols = {c["name"] for c in insp.get_columns("knowledge_nodes")} if "knowledge_nodes" in tables else set()
            return tables, kn_cols

        tables, kn_cols = await conn.run_sync(_inspect_tables)
        has_tb_tables = "textbook_catalog" in tables and "knowledge_textbook_refs" in tables

        nodes: list[dict[str, Any]] = []
        if "knowledge_nodes" in tables:
            cols = ["id", "name", "subject", "grade_level", "grade_detail"]
            if "source_ref" in kn_cols:
                cols.append("source_ref")
            if "node_type" in kn_cols:
                cols.append("node_type")
            rows = (await conn.execute(text(f"SELECT {', '.join(cols)} FROM knowledge_nodes"))).mappings().all()
            for r in rows:
                nid = r["id"] if isinstance(r["id"], uuid.UUID) else uuid.UUID(str(r["id"]))
                raw_ref = r.get("source_ref")
                if isinstance(raw_ref, str):
                    try:
                        raw_ref = json.loads(raw_ref)
                    except json.JSONDecodeError:
                        raw_ref = {}
                nodes.append(
                    {
                        "id": nid,
                        "name": str(r["name"]),
                        "subject": str(r["subject"]),
                        "grade_level": str(r["grade_level"]),
                        "grade_detail": r["grade_detail"],
                        "node_type": str(r.get("node_type") or "concept"),
                        "source_ref": raw_ref if isinstance(raw_ref, dict) else {},
                    }
                )

        existing_tb_id_by_sha: dict[str, uuid.UUID] = {}
        existing_ref_keys: set[tuple[uuid.UUID, uuid.UUID, str]] = set()
        if "textbook_catalog" in tables:
            for tb_id, sha in (await conn.execute(text("SELECT id, sha256 FROM textbook_catalog"))).all():
                existing_tb_id_by_sha[str(sha)] = tb_id if isinstance(tb_id, uuid.UUID) else uuid.UUID(str(tb_id))
        if "knowledge_textbook_refs" in tables:
            for k_id, t_id, ct in (
                await conn.execute(text("SELECT knowledge_id, textbook_id, chapter_title FROM knowledge_textbook_refs"))
            ).all():
                existing_ref_keys.add(
                    (
                        k_id if isinstance(k_id, uuid.UUID) else uuid.UUID(str(k_id)),
                        t_id if isinstance(t_id, uuid.UUID) else uuid.UUID(str(t_id)),
                        str(ct),
                    )
                )

        return nodes, existing_tb_id_by_sha, existing_ref_keys, has_tb_tables


async def run_import(
    catalog_path: Path,
    toc_cache_path: Path,
    database_url: str | None,
    *,
    fetch_toc: bool = False,
    force_refetch: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    if not catalog_path.exists():
        raise FileNotFoundError(f"缺少 catalog.json：{catalog_path}")

    payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    raw_books = payload.get("books") if isinstance(payload, dict) else payload
    toc_cache, fetch_stats = load_or_fetch_toc_cache(
        raw_books,
        toc_cache_path,
        fetch_toc=fetch_toc,
        force_refetch=force_refetch,
    )
    tb_records = _build_textbook_records(catalog_path, toc_cache)

    stats: dict[str, Any] = {
        "dry_run": dry_run,
        "catalog_path": str(catalog_path),
        "toc_cache_path": str(toc_cache_path),
        "toc_fetch": fetch_stats,
        "textbooks_total": len(tb_records),
        "textbooks_with_toc": sum(1 for r in tb_records if r["toc_json"]),
        "toc_entries_total": sum(len(r["toc_json"]) for r in tb_records),
        "textbooks_by_subject": dict(Counter(r["subject"] for r in tb_records)),
        "textbooks_revised_2022": sum(1 for r in tb_records if r["is_revised_2022"]),
        "existing_db": {
            "connected": False,
            "has_textbook_tables": False,
            "knowledge_nodes": 0,
            "existing_textbooks": 0,
            "existing_refs": 0,
        },
        "planned_new_textbooks": 0,
        "planned_updated_textbooks": 0,
        "planned_new_refs": 0,
        "planned_updated_refs": 0,
        "refs_total": 0,
        "matched_distinct_knowledge_nodes": 0,
        "refs_by_method": {},
        "refs_by_subject": {},
    }

    engine: AsyncEngine | None = None
    nodes: list[dict[str, Any]] = []
    existing_tb_id_by_sha: dict[str, uuid.UUID] = {}
    existing_ref_keys: set[tuple[uuid.UUID, uuid.UUID, str]] = set()

    if database_url:
        engine = create_async_engine(database_url, echo=False, future=True)
        nodes, existing_tb_id_by_sha, existing_ref_keys, has_tb_tables = await _load_db_readonly(engine)
        stats["existing_db"] = {
            "connected": True,
            "has_textbook_tables": has_tb_tables,
            "knowledge_nodes": len(nodes),
            "existing_textbooks": len(existing_tb_id_by_sha),
            "existing_refs": len(existing_ref_keys),
        }
        if not dry_run and not has_tb_tables:
            await engine.dispose()
            raise RuntimeError("目标库缺少 textbook_catalog / knowledge_textbook_refs 表，请先执行 alembic upgrade head。")
    elif not dry_run:
        raise ValueError("正式导入必须提供 --database-url 或设置 STARPLUS_DATABASE_URL。")

    # 复用已有 textbook_catalog.id 保证外键稳定幂等
    for rec in tb_records:
        existing_id = existing_tb_id_by_sha.get(rec["sha256"])
        if existing_id:
            rec["id"] = existing_id
            stats["planned_updated_textbooks"] += 1
        else:
            stats["planned_new_textbooks"] += 1

    refs = match_knowledge_to_textbooks(nodes, tb_records)
    tb_subj_by_id = {r["id"]: r["subject"] for r in tb_records}
    stats["refs_total"] = len(refs)
    stats["matched_distinct_knowledge_nodes"] = len({r["knowledge_id"] for r in refs})
    stats["refs_by_method"] = dict(Counter(r["match_method"] for r in refs))
    stats["refs_by_subject"] = dict(Counter(tb_subj_by_id[r["textbook_id"]] for r in refs))

    for ref in refs:
        key = (ref["knowledge_id"], ref["textbook_id"], ref["chapter_title"])
        if key in existing_ref_keys:
            stats["planned_updated_refs"] += 1
        else:
            stats["planned_new_refs"] += 1

    if dry_run:
        if engine is not None:
            await engine.dispose()
        return stats

    assert engine is not None
    sf = async_sessionmaker(engine, expire_on_commit=False)
    async with sf() as session:
        # 1. upsert textbook_catalog
        existing_tbs = {
            obj.sha256: obj
            for obj in (await session.execute(select(TextbookCatalog))).scalars().all()
        }
        for rec in tb_records:
            cur = existing_tbs.get(rec["sha256"])
            if cur is None:
                session.add(TextbookCatalog(**rec))
            else:
                for field in (
                    "stage",
                    "subject",
                    "subject_label",
                    "grade",
                    "volume",
                    "edition",
                    "status_label",
                    "is_revised_2022",
                    "pages",
                    "bytes",
                    "repo_path",
                    "platform_url",
                    "kebiao_url",
                    "source_name",
                ):
                    setattr(cur, field, rec[field])
                if rec["toc_json"]:
                    cur.toc_json = list(rec["toc_json"])
                    cur.toc_synced_at = rec["toc_synced_at"]
        await session.flush()

        # 2. upsert knowledge_textbook_refs
        existing_refs = {
            (obj.knowledge_id, obj.textbook_id, obj.chapter_title): obj
            for obj in (await session.execute(select(KnowledgeTextbookRef))).scalars().all()
        }
        batch_size = 500
        for idx, ref in enumerate(refs, start=1):
            key = (ref["knowledge_id"], ref["textbook_id"], ref["chapter_title"])
            cur_ref = existing_refs.get(key)
            if cur_ref is None:
                session.add(KnowledgeTextbookRef(**ref))
                existing_refs[key] = True  # type: ignore[assignment]
            elif cur_ref is not True:
                cur_ref.page_no = ref["page_no"]
                cur_ref.match_method = ref["match_method"]
                cur_ref.match_score = ref["match_score"]
            if idx % batch_size == 0:
                await session.flush()

        await session.commit()

    await engine.dispose()
    return stats


def _resolve_database_url(cli_url: str | None) -> str | None:
    if cli_url:
        return cli_url
    for env_key in ("STARPLUS_DATABASE_URL", "DATABASE_URL"):
        val = os.environ.get(env_key)
        if val:
            return val
    try:
        from app.core.config import get_settings

        return get_settings().database_url
    except Exception:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="抓取/缓存 China-Textbook-New 目录并挂载知识点教材坐标")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG_PATH, help="catalog.json 路径（只读）")
    parser.add_argument("--toc-cache", type=Path, default=DEFAULT_TOC_CACHE_PATH, help="toc_cache.json 缓存路径")
    parser.add_argument("--fetch-toc", action="store_true", help="抓取未缓存的 kebiao_url 目录并写入缓存")
    parser.add_argument("--force-refetch", action="store_true", help="配合 --fetch-toc 强制重新抓取全部 URL")
    parser.add_argument("--database-url", type=str, default=None, help="目标异步数据库连接串")
    parser.add_argument("--dry-run", action="store_true", help="仅统计不写库")
    args = parser.parse_args()

    db_url = _resolve_database_url(args.database_url)
    report = asyncio.run(
        run_import(
            args.catalog,
            args.toc_cache,
            db_url,
            fetch_toc=args.fetch_toc,
            force_refetch=args.force_refetch,
            dry_run=args.dry_run,
        )
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
