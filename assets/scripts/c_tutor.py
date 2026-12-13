#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""c_tutor.py — 配对 dsh-dl-c skill 的 C 语言学习脚本。

能力：
  search    在牛客网（ac.nowcoder.com）按关键词搜索题目，失败时回退本地题库
  fetch     拉取并缓存一道题的题面与样例
  practice  生成一套练习（默认 5 道基础 + 1 道算法），写入会话
  judge     编译并运行用户的 C 代码，逐样例对比输出
  run       只运行一段 C 代码，不做判题
  record    记录一次练习结果或备注
  summary   生成 Markdown / DOCX 学习总结
  state     查看当前会话状态
  selftest  自检：gcc、本地题库、可选联网

设计原则：
  - 只用 Python 标准库；gcc/clang 由系统提供。
  - 所有网络请求带缓存与限速；牛客反爬时自动回退本地题库。
  - 判题在本地完成，不上传用户代码。
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from html.parser import HTMLParser

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE = "https://ac.nowcoder.com"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://ac.nowcoder.com/",
}

MODE_TOPICS = {
    "小登": ["输入输出", "循环", "数组", "字符串", "函数"],
    "中登": ["数组", "字符串", "函数", "排序", "结构体"],
    "老登": ["排序", "递归", "二分", "贪心", "动态规划"],
}
MODE_INTRO = [
    {
        "name": "小登",
        "for": "初学者",
        "explain": "先问你学到哪，只用已学语法；每个新概念按六段式细讲",
        "code": "关键行逐行注释",
        "scope": "只练当前章节，不超纲",
    },
    {
        "name": "中登",
        "for": "常规进度",
        "explain": "新概念讲定义、为什么、示例和常见错误",
        "code": "逻辑行注释 ≥ 50%",
        "scope": "可以跨章节综合",
    },
    {
        "name": "老登",
        "for": "进阶",
        "explain": "默认基础已掌握，只讲关键点和取舍，给更简洁/更高效的写法",
        "code": "关键处注释",
        "scope": "适度扩展相关知识点",
    },
]
MODE_RATING = {"小登": 900, "中登": 1300, "老登": 1900}
MODE_ALGO = {"小登": "模拟", "中登": "排序", "老登": "递归"}
FALLBACK_TOPICS = ["语言题", "模拟", "基础"]
BASIC_TAGS = {"语言题", "过关题目", "输入输出", "基础", "语法"}
LEARNABLE_TOPICS = [
    "输入输出", "变量", "分支", "循环", "数组",
    "字符串", "函数", "指针", "结构体", "递归", "排序",
]


def expand_progress(progress):
    """按课程顺序把「学到 X」展开成「X 及之前都学过」。"""
    if not progress:
        return None
    learned = set(progress)
    last = -1
    for item in progress:
        if item in LEARNABLE_TOPICS:
            last = max(last, LEARNABLE_TOPICS.index(item))
    if last >= 0:
        learned.update(LEARNABLE_TOPICS[: last + 1])
    return sorted(learned, key=lambda x: LEARNABLE_TOPICS.index(x) if x in LEARNABLE_TOPICS else 99)
RESULT_LABELS = {
    "pass": "通过",
    "fail": "未通过",
    "compile_error": "编译错误",
    "skip": "跳过",
    "note": "记录",
}
CN_NUM = ["一", "二", "三", "四", "五", "六", "七", "八"]

VOID_TAGS = {
    "br", "hr", "img", "input", "meta", "link", "area", "base",
    "col", "embed", "source", "track", "wbr",
}
BLOCK_TAGS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "pre", "br", "table"}


class TutorError(Exception):
    """可预期的业务错误，打印后退出码 2。"""


class NetworkBlocked(TutorError):
    """牛客返回反爬/限流页面。"""


# ---------------------------------------------------------------------------
# 路径与状态
# ---------------------------------------------------------------------------

def repo_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def local_bank_path():
    return os.path.join(repo_root(), "data", "local_bank.json")


def load_local_bank():
    path = local_bank_path()
    if not os.path.exists(path):
        raise TutorError(f"本地题库不存在：{path}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def chapters_path():
    return os.path.join(repo_root(), "data", "chapters.json")


def load_chapters():
    path = chapters_path()
    if not os.path.exists(path):
        raise TutorError(f"章节数据不存在：{path}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def glossary_path():
    return os.path.join(repo_root(), "data", "glossary.json")


def load_glossary():
    path = glossary_path()
    if not os.path.exists(path):
        raise TutorError(f"术语表不存在：{path}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def resolve_chapter(query):
    """支持「第10章」「ch10」「数组和指针」等写法。"""
    if not query:
        raise TutorError("请提供章节，例如 --chapter 第10章。")
    chapters = load_chapters()["chapters"]
    q = query.strip().lower()
    for ch in chapters:
        if q == ch["id"].lower() or q in ch["title"].lower() or q == ch["title"].lower():
            return ch
    m = re.search(r"(\d+)", q)
    if m:
        cid = "ch%02d" % int(m.group(1))
        for ch in chapters:
            if ch["id"] == cid:
                return ch
    titles = "、".join(ch["title"] for ch in chapters)
    raise TutorError(f"找不到章节「{query}」。可选：{titles}")


def find_glossary_terms(term):
    terms = load_glossary()["terms"]
    q = term.strip().lower()
    exact = [t for t in terms if q == t["term"].lower() or q in [a.lower() for a in t.get("aliases", [])]]
    if exact:
        return exact
    return [t for t in terms if q in t["term"].lower()]


def prepare_data_dir(path):
    for sub in ("cache/lists", "cache/problems", "runs", "summaries", "tmp"):
        os.makedirs(os.path.join(path, sub), exist_ok=True)
    return path


def session_path(data_dir):
    return os.path.join(data_dir, "session.json")


def load_session(data_dir):
    path = session_path(data_dir)
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {
        "version": 1,
        "mode": "中登",
        "progress": [],
        "sets": [],
        "used": [],
        "created_at": now(),
    }


def save_session(data_dir, session):
    with open(session_path(data_dir), "w", encoding="utf-8") as f:
        json.dump(session, f, ensure_ascii=False, indent=2)


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def stamp():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


# ---------------------------------------------------------------------------
# HTTP + 缓存
# ---------------------------------------------------------------------------

_last_request = 0.0


def _throttle():
    global _last_request
    wait = 1.2 - (time.time() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.time()


def _cache_file(data_dir, kind, url):
    key = hashlib.sha1(url.encode("utf-8")).hexdigest()[:20]
    return os.path.join(data_dir, "cache", kind, key + ".html")


def _cache_fresh(path, ttl):
    if not os.path.exists(path):
        return False
    return (time.time() - os.path.getmtime(path)) < ttl


def http_get(url, data_dir, kind=None, ttl=6 * 3600, refresh=False):
    cache_path = _cache_file(data_dir, kind, url) if kind else None
    if cache_path and not refresh and _cache_fresh(cache_path, ttl):
        with open(cache_path, encoding="utf-8") as f:
            return f.read()

    last_err = None
    for attempt in range(3):
        try:
            _throttle()
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
                charset = "utf-8"
                m = re.search(r"charset=([\w-]+)", resp.headers.get("content-type", "") or "")
                if m:
                    charset = m.group(1)
            html = raw.decode(charset, "replace")
            break
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code == 404:
                raise TutorError(f"页面不存在（404）：{url}")
            if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise TutorError(f"访问牛客失败：HTTP {exc.code} {url}")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise TutorError(f"访问牛客失败：{exc}")
    else:
        raise TutorError(f"访问牛客失败：{last_err}")

    _check_block(html, url)
    if cache_path:
        with open(cache_path, "w", encoding="utf-8") as f:
            f.write(html)
    return html


def _check_block(html, url):
    if "acm/problem" in url and len(html) > 15000:
        return
    markers = ("访问过于频繁", "请稍候", "安全验证", "验证码", "人机验证")
    if len(html) < 8000 or any(m in html for m in markers):
        raise NetworkBlocked(
            "牛客返回了限流/验证页面，已停止抓取。"
            "请稍后重试，或使用 --source local 走本地题库。"
        )


# ---------------------------------------------------------------------------
# 极简 HTML 树解析
# ---------------------------------------------------------------------------

class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag, attrs, parent=None):
        self.tag = tag
        self.attrs = dict(attrs)
        self.children = []
        self.parent = parent


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", [])
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag.lower(), attrs, self.stack[-1])
        self.stack[-1].children.append(node)
        if node.tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = Node(tag.lower(), attrs, self.stack[-1])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def parse_html(html):
    builder = _Builder()
    builder.feed(html)
    return builder.root


def walk(node):
    yield node
    for child in node.children:
        if isinstance(child, Node):
            yield from walk(child)


def find_all(node, tag=None, cls=None):
    result = []
    for item in walk(node):
        if tag and item.tag != tag:
            continue
        if cls and cls not in item.attrs.get("class", ""):
            continue
        result.append(item)
    return result


def node_text(node):
    parts = []

    def rec(item):
        for child in item.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag == "img":
                alt = child.attrs.get("alt", "").strip()
                if alt and not alt.startswith("\\hspace") and not alt.startswith("\\,"):
                    parts.append(" " + alt + " ")
            else:
                if child.tag in BLOCK_TAGS:
                    parts.append("\n")
                rec(child)
                if child.tag in BLOCK_TAGS:
                    parts.append("\n")

    rec(node)
    text = "".join(parts).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]*\n+", "\n", text)
    return text.strip()


def next_sibling(node):
    if node.parent is None:
        return None
    siblings = [c for c in node.parent.children if isinstance(c, Node)]
    try:
        return siblings[siblings.index(node) + 1]
    except (ValueError, IndexError):
        return None


# ---------------------------------------------------------------------------
# 牛客页面解析
# ---------------------------------------------------------------------------

def parse_problem_html(html, pid):
    root = parse_html(html)

    title_nodes = find_all(root, "title")
    title = node_text(title_nodes[0]) if title_nodes else ""
    title = re.split(r"[_|]", title)[0].strip()

    stmt_nodes = find_all(root, "div", "subject-question")
    statement = node_text(stmt_nodes[0]) if stmt_nodes else ""

    input_desc = output_desc = ""
    for h2 in find_all(root, "h2"):
        label = node_text(h2)
        if "输入描述" in label and not input_desc:
            after = next_sibling(h2)
            if after is not None:
                pres = find_all(after, "pre")
                input_desc = node_text(pres[0]) if pres else node_text(after)
        elif "输出描述" in label and not output_desc:
            after = next_sibling(h2)
            if after is not None:
                pres = find_all(after, "pre")
                output_desc = node_text(pres[0]) if pres else node_text(after)

    samples = []
    for box in find_all(root, "div", "question-oi"):
        classes = box.attrs.get("class", "")
        if any(x in classes for x in ("question-oi-hd", "question-oi-bd", "question-oi-mod")):
            continue
        pres = find_all(box, "pre")
        if len(pres) >= 2:
            samples.append({
                "input": node_text(pres[0]),
                "output": node_text(pres[1]),
            })

    limits = {}
    m = re.search(r"时间限制[:：]\s*([^<\n]+)", html)
    if m:
        limits["time"] = re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"空间限制[:：]\s*([^<\n]+)", html)
    if m:
        limits["memory"] = re.sub(r"\s+", " ", m.group(1)).strip()

    return {
        "id": str(pid),
        "source": "nowcoder",
        "url": f"{BASE}/acm/problem/{pid}",
        "title": title or f"题目 {pid}",
        "statement": statement,
        "input": input_desc,
        "output": output_desc,
        "samples": samples,
        "limits": limits,
        "fetched_at": now(),
    }


def parse_list_html(html):
    rows = []
    for m in re.finditer(r'<tr\s+data-problemId="(\d+)"\s*>(.*?)</tr>', html, re.S):
        pid, body = m.group(1), m.group(2)
        tm = re.search(r'class="title"[^>]*>(.*?)</a>', body, re.S)
        if not tm:
            continue
        raw_title = re.sub(r"<[^>]+>", "\n", tm.group(1))
        lines = [x.strip() for x in raw_title.split("\n") if x.strip()]
        if not lines:
            continue
        title = lines[0]
        tags = []
        for tag_m in re.finditer(r'class="tag-label[^"]*"[^>]*>(.*?)</a>', body, re.S):
            tag = re.sub(r"<[^>]+>", "", tag_m.group(1)).strip()
            if tag and tag not in tags:
                tags.append(tag)

        cells = []
        for td in re.findall(r"<td[^>]*>(.*?)</td>", body, re.S):
            text = re.sub(r"<[^>]+>", " ", td)
            text = re.sub(r"\s+", " ", text).strip()
            if text:
                cells.append(text)

        rating = None
        passes = None
        if cells:
            if cells[-1].replace(",", "").isdigit():
                passes = int(cells[-1].replace(",", ""))
            if len(cells) >= 2 and cells[-2].replace(",", "").isdigit():
                rating = int(cells[-2].replace(",", ""))

        rows.append({
            "id": pid,
            "title": title,
            "tags": tags,
            "rating": rating,
            "passes": passes,
            "url": f"{BASE}/acm/problem/{pid}",
        })
    return rows


# ---------------------------------------------------------------------------
# 题目获取（牛客 + 本地）
# ---------------------------------------------------------------------------

def fetch_problem(pid, data_dir, refresh=False):
    pid = str(pid)
    cache_path = os.path.join(data_dir, "cache", "problems", f"{pid}.json")
    if not refresh and os.path.exists(cache_path):
        if (time.time() - os.path.getmtime(cache_path)) < 7 * 24 * 3600:
            with open(cache_path, encoding="utf-8") as f:
                return json.load(f)

    html = http_get(
        f"{BASE}/acm/problem/{pid}",
        data_dir,
        kind="problems",
        ttl=7 * 24 * 3600,
        refresh=refresh,
    )
    problem = parse_problem_html(html, pid)
    if not problem["statement"]:
        raise TutorError(f"题目 {pid} 没有解析到题面，可能页面结构已变化。")
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(problem, f, ensure_ascii=False, indent=2)
    return problem


def search_nowcoder(keyword, data_dir, max_rating=None, limit=20, refresh=False, min_rating=None):
    query = urllib.parse.quote(keyword)
    url = f"{BASE}/acm/problem/list?keyword={query}"
    html = http_get(url, data_dir, kind="lists", ttl=6 * 3600, refresh=refresh)
    rows = parse_list_html(html)
    if max_rating is not None:
        rows = [r for r in rows if r["rating"] is None or r["rating"] <= max_rating]
    if min_rating is not None:
        rows = [r for r in rows if r["rating"] is not None and r["rating"] >= min_rating]
    rows.sort(key=lambda r: (r["rating"] is None, r["rating"] or 0))
    return rows[:limit]


def search_local(keyword, bank, limit=20):
    keyword = keyword.strip().lower()
    result = []
    for p in bank["problems"]:
        haystack = " ".join([p["title"], p["statement"], " ".join(p["topics"])]).lower()
        if keyword in haystack:
            result.append({
                "id": p["id"],
                "title": p["title"],
                "tags": p["topics"],
                "rating": p["difficulty"],
                "passes": None,
                "url": f"local://{p['id']}",
            })
    result.sort(key=lambda r: r["rating"] or 0)
    return result[:limit]


BAD_OUTPUT_MARKERS = (
    "多个答案", "任意一种", "任意一个", "不唯一", "自动判断",
    "special judge", "spj", "输出任意",
)


def is_bad_problem(problem):
    """过滤本地判题不可靠的题：无样例、空输出、特殊评测、核心代码模式。"""
    samples = problem.get("samples") or []
    if not samples:
        return True
    if any(not (s.get("output") or "").strip() for s in samples):
        return True
    text = (problem.get("output", "") + " " + problem.get("statement", "")).lower()
    if any(marker.lower() in text for marker in BAD_OUTPUT_MARKERS):
        return True
    if "核心代码" in problem.get("statement", ""):
        return True
    for s in samples:
        stdin = (s.get("input") or "").strip()
        if stdin.startswith("{") or '"' in stdin:
            return True
    return False


def pick_problem(topic, cap, exclude, data_dir, refresh=False, source="auto", prefer_tags=None, min_rating=None):
    """按主题挑一道有样例的牛客题；失败返回 None。"""
    tried = 0
    try:
        rows = search_nowcoder(topic, data_dir, max_rating=cap, limit=30, refresh=refresh, min_rating=min_rating)
    except TutorError as exc:
        if source == "nowcoder":
            raise
        print(f"[提示] 牛客搜索失败（{exc}），改用本地题库。", file=sys.stderr)
        return None

    if prefer_tags:
        rows = [r for r in rows if set(r["tags"]) & prefer_tags] or rows

    for row in rows:
        if row["id"] in exclude:
            continue
        tried += 1
        if tried > 12:
            break
        try:
            problem = fetch_problem(row["id"], data_dir, refresh=refresh)
        except TutorError as exc:
            print(f"[提示] 跳过 {row['id']}：{exc}", file=sys.stderr)
            continue
        if is_bad_problem(problem):
            continue
        problem["topics"] = list(dict.fromkeys(row["tags"] + detect_topics(problem)))
        problem["difficulty"] = row["rating"] or cap
        return problem
    return None


def detect_topics(problem):
    text = problem.get("title", "") + " " + problem.get("statement", "")
    mapping = [
        ("输入输出", "输入"), ("循环", "循环"), ("数组", "数组"), ("字符串", "字符串"),
        ("函数", "函数"), ("指针", "指针"), ("结构体", "结构体"), ("排序", "排序"),
        ("递归", "递归"), ("二分", "二分"), ("链表", "链表"), ("动态规划", "动态规划"),
    ]
    return [name for name, kw in mapping if kw in text]


def pick_local(topic, cap, exclude, bank, progress=None):
    learned = set(progress) if progress else None
    candidates = []
    for p in bank["problems"]:
        if p["id"] in exclude:
            continue
        if p["difficulty"] and cap and p["difficulty"] > cap:
            continue
        if learned is not None:
            missing = [t for t in p["topics"] if t in LEARNABLE_TOPICS and t not in learned]
            if missing:
                continue
        haystack = " ".join([p["title"], p["statement"], " ".join(p["topics"])])
        if topic and topic not in haystack:
            continue
        candidates.append(p)
    if not candidates:
        for p in bank["problems"]:
            if p["id"] in exclude or (cap and p["difficulty"] > cap):
                continue
            if learned is not None:
                missing = [t for t in p["topics"] if t in LEARNABLE_TOPICS and t not in learned]
                if missing:
                    continue
            candidates.append(p)
    if not candidates:
        return None
    candidates.sort(key=lambda p: p["difficulty"])
    p = dict(candidates[0])
    p["source"] = "local"
    p["url"] = f"local://{p['id']}"
    p["samples"] = p["samples"]
    p["topics"] = p["topics"]
    return p


# ---------------------------------------------------------------------------
# 练习生成
# ---------------------------------------------------------------------------

def _local_copy(problem):
    item = dict(problem)
    item["source"] = "local"
    item["url"] = f"local://{problem['id']}"
    item["topics"] = item.get("topics") or list(item.get("syntax", []))[:3]
    return item


def greedy_cover(candidates, syntax):
    """贪心选最少题目覆盖全部语法点；返回 (题目, 未覆盖语法)。"""
    uncovered = set(syntax)
    chosen = []
    chosen_ids = set()
    while uncovered:
        best, best_cover = None, set()
        for problem in candidates:
            if problem["id"] in chosen_ids:
                continue
            cover = set(problem.get("syntax", [])) & uncovered
            if len(cover) > len(best_cover):
                best, best_cover = problem, cover
            elif len(cover) == len(best_cover) and cover and best is not None:
                if problem["difficulty"] < best["difficulty"]:
                    best, best_cover = problem, cover
        if best is None or not best_cover:
            break
        chosen.append(best)
        chosen_ids.add(best["id"])
        uncovered -= best_cover
    return chosen, uncovered


def build_chapter_problems(ch, mode, count, data_dir, refresh, source, order):
    chapters = load_chapters()["chapters"]
    chapter_index = {c["id"]: i for i, c in enumerate(chapters)}
    chapter_pos = chapter_index[ch["id"]]
    bank = load_local_bank()
    candidates = [
        p for p in bank["problems"]
        if ch["id"] in p.get("chapters", [p.get("chapter")])
    ]
    if not candidates:
        raise TutorError(f"{ch['title']} 还没有本地题目，请换一章或用 --topic 组卷。")

    chosen, uncovered = greedy_cover(candidates, ch["syntax"])
    basics = []
    used = set()
    for p in chosen:
        item = _local_copy(p)
        item["role"] = "基础"
        basics.append(item)
        used.add(p["id"])

    target = max(5, count - 1, len(basics))
    primary = [p for p in candidates if p.get("chapter") == ch["id"]]

    # 只有明显比基础题更难的本章题，才算挑战题。
    max_basic = max((p["difficulty"] for p in basics), default=0)
    challenge = None
    remaining = sorted([p for p in primary if p["id"] not in used], key=lambda p: p["difficulty"], reverse=True)
    if remaining:
        candidate = _local_copy(remaining[0])
        if candidate["difficulty"] >= max_basic or candidate.get("level") == "算法":
            candidate["role"] = "挑战"
            challenge = candidate
        else:
            candidate["role"] = "基础" if candidate.get("level") == "基础" else "综合"
            basics.append(candidate)
        used.add(candidate["id"])
    elif source != "local":
        keyword = (ch.get("keywords") or [ch["title"]])[0]
        try:
            challenge = pick_problem(
                keyword, 1900, set(), data_dir, refresh, source,
                min_rating=max_basic or 1,
            )
            if challenge and challenge.get("difficulty", 0) >= max_basic:
                challenge["role"] = "挑战"
            else:
                challenge = None
        except TutorError:
            challenge = None

    same_chapter = sorted(
        [p for p in primary if p["id"] not in used],
        key=lambda p: p["difficulty"],
    )
    for p in same_chapter:
        if len(basics) >= target:
            break
        item = _local_copy(p)
        item["role"] = "基础" if p.get("level") == "基础" else "综合"
        basics.append(item)
        used.add(p["id"])

    if len(basics) < target:
        prev_start = max(0, chapter_pos - 2)
        prev_end = chapter_pos - 1
        earlier = [
            p for p in bank["problems"]
            if p["id"] not in used
            and prev_start <= chapter_index.get(p.get("chapter"), 99) <= prev_end
        ]
        earlier.sort(key=lambda p: p["difficulty"])
        for p in earlier:
            if len(basics) >= target:
                break
            item = _local_copy(p)
            item["role"] = "复习"
            basics.append(item)
            used.add(p["id"])

    if challenge:
        basics.append(challenge)

    challenge_id = challenge["id"] if challenge else None
    if order == "hard":
        basics.sort(key=lambda p: (p["id"] != challenge_id, -p["difficulty"]))
    else:
        basics.sort(key=lambda p: (p["id"] == challenge_id, p["difficulty"]))

    coverage = {}
    for p in basics:
        for syn in p.get("syntax", []):
            if syn in ch["syntax"] and syn not in coverage:
                coverage[syn] = p["id"]
    missing = [s for s in ch["syntax"] if s not in coverage]
    return basics, coverage, missing


def finalize_set(mode, topic, problems, notes, data_dir, extra=None):
    if not problems:
        raise TutorError("没有组出任何题目。请检查网络，或使用 --source local。")
    set_id = stamp()
    run_dir = os.path.join(data_dir, "runs", set_id)
    os.makedirs(run_dir, exist_ok=True)
    for idx, p in enumerate(problems, 1):
        p["index"] = idx
        p["answer_path"] = os.path.join(run_dir, f"{idx:02d}-{p['id']}.c")
        p["attempts"] = []
        p["last_result"] = None
        p["note"] = ""

    set_obj = {
        "id": set_id,
        "mode": mode,
        "topic": topic,
        "created_at": now(),
        "problems": problems,
        "attempts": [],
        "notes": notes,
    }
    if extra:
        set_obj.update(extra)
    with open(os.path.join(data_dir, "runs", set_id + ".json"), "w", encoding="utf-8") as f:
        json.dump(set_obj, f, ensure_ascii=False, indent=2)

    session = load_session(data_dir)
    session["mode"] = mode
    session["sets"].append(set_id)
    for p in problems:
        if p["id"] not in session["used"]:
            session["used"].append(p["id"])
    save_session(data_dir, session)
    return set_obj


def make_chapter_set(mode, chapter_query, count, data_dir, refresh, source, order):
    ch = resolve_chapter(chapter_query)
    problems, coverage, missing = build_chapter_problems(
        ch, mode, count, data_dir, refresh, source, order
    )
    notes = [f"按《{ch['title']}》组卷，语法覆盖见下。"]
    if missing:
        notes.append("以下语法点本地题库没有覆盖到，需要现场补一道：" + "、".join(missing))
    if not any(p.get("role") in ("算法", "挑战") for p in problems):
        notes.append("本章没有额外的挑战题；需要时加 --source auto 从牛客补一道。")
    if len(problems) < 6:
        notes.append(f"本次共 {len(problems)} 道（含复习题），没有硬凑到 6 道。")
    return finalize_set(
        mode, None, problems, notes, data_dir,
        extra={"chapter": ch, "coverage": coverage, "missing": missing},
    )


def make_set(mode, topic, count, data_dir, refresh=False, source="auto", progress=None,
             chapter=None, order="easy"):
    if chapter:
        return make_chapter_set(mode, chapter, count, data_dir, refresh, source, order)
    mode = mode or "中登"
    if mode not in MODE_TOPICS:
        raise TutorError(f"未知模式：{mode}（可选：小登 / 中登 / 老登）")
    count = max(1, count)
    cap = MODE_RATING[mode]
    bank = load_local_bank()
    exclude = set()
    problems = []
    notes = []
    if progress:
        source = "local"
        notes.append("已按你的学习进度只从本地题库出题，避免超纲。")

    basic_count = count - 1 if count >= 2 else count
    topics = list(MODE_TOPICS[mode])
    if topic:
        topics = [topic] + [t for t in topics if t != topic]

    # 小登的基础题优先用本地题库，保证不超纲；牛客题用于算法题和进阶模式。
    local_first = (mode == "小登" and source != "nowcoder")
    prefer = BASIC_TAGS if mode == "小登" else None
    for i in range(basic_count):
        wanted = topics[i % len(topics)]
        picked = None
        if local_first:
            picked = pick_local(wanted, cap, exclude, bank, progress)
            if picked:
                notes.append(f"第 {i + 1} 题使用本地题库（{wanted}），保证不超纲。")
        if picked is None and source != "local":
            picked = pick_problem(wanted, cap, exclude, data_dir, refresh, source, prefer)
            if picked is None and prefer:
                picked = pick_problem(wanted, cap, exclude, data_dir, refresh, source)
        if picked is None:
            picked = pick_local(wanted, cap, exclude, bank, progress)
            if picked:
                notes.append(f"第 {i + 1} 题使用本地题库（{wanted}）。")
        if picked is None:
            for fallback in FALLBACK_TOPICS:
                if source != "local":
                    picked = pick_problem(fallback, cap, exclude, data_dir, refresh, source, prefer)
                if picked is None:
                    picked = pick_local(fallback, cap, exclude, bank, progress)
                if picked:
                    notes.append(f"第 {i + 1} 题改用「{fallback}」。")
                    break
        if picked is None:
            notes.append(f"第 {i + 1} 题没有找到合适题目，已跳过。")
            continue
        exclude.add(picked["id"])
        problems.append(picked)

    if count >= 2:
        algo_topic = MODE_ALGO[mode]
        picked = None
        if source != "local":
            picked = pick_problem(algo_topic, cap + 200, exclude, data_dir, refresh, source)
        if picked is None:
            picked = pick_local(algo_topic, cap + 200, exclude, bank, progress)
            if picked:
                notes.append("算法题使用本地题库。")
        if picked:
            exclude.add(picked["id"])
            problems.append(picked)
        else:
            notes.append("没有找到合适的算法题，已跳过。")

    return finalize_set(mode, topic, problems, notes, data_dir)


def load_set(set_id, data_dir):
    path = os.path.join(data_dir, "runs", set_id + ".json")
    if not os.path.exists(path):
        raise TutorError(f"找不到练习 {set_id}。先用 practice 生成一套题。")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_set(set_obj, data_dir):
    path = os.path.join(data_dir, "runs", set_obj["id"] + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(set_obj, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# 判题
# ---------------------------------------------------------------------------

def find_compiler():
    for name in ("gcc", "clang", "cc"):
        path = shutil.which(name)
        if path:
            return path
    raise TutorError("没有找到 C 编译器。请安装 gcc（Windows 可用 MSYS2/MinGW），或改用静态分析。")


def compile_c(code_path, work_dir):
    if not os.path.exists(code_path):
        raise TutorError(f"代码文件不存在：{code_path}")
    compiler = find_compiler()
    exe = os.path.join(work_dir, "a.exe" if os.name == "nt" else "a.out")
    cmd = [compiler, "-std=c11", "-O2", "-Wall", "-Wextra", code_path, "-o", exe]
    if os.name != "nt":
        cmd.append("-lm")
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=60,
        )
    except subprocess.TimeoutExpired:
        raise TutorError("编译超时（60 秒）。")
    if proc.returncode != 0:
        raise TutorError("编译失败：\n" + (proc.stderr or proc.stdout).strip())
    return exe, proc


def normalize_output(text):
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


def _numeric_close(a, b, tol=1e-6):
    try:
        fa, fb = float(a), float(b)
    except (TypeError, ValueError):
        return False
    if fa == fb:
        return True
    return abs(fa - fb) <= tol * max(1.0, abs(fa), abs(fb))


def outputs_match(expected, actual):
    exp = normalize_output(expected)
    act = normalize_output(actual)
    if exp == act:
        return True
    exp_lines = exp.split("\n")
    act_lines = act.split("\n")
    if len(exp_lines) != len(act_lines):
        return False
    for e, a in zip(exp_lines, act_lines):
        if e == a:
            continue
        e_tokens, a_tokens = e.split(), a.split()
        if len(e_tokens) != len(a_tokens):
            return False
        for et, at in zip(e_tokens, a_tokens):
            if et == at:
                continue
            if not _numeric_close(et, at):
                return False
    return True


def run_program(exe, stdin_text, timeout=5):
    started = time.time()
    try:
        proc = subprocess.run(
            [exe], input=stdin_text, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
            cwd=os.path.dirname(exe),
        )
        return {
            "status": "ok",
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "returncode": proc.returncode,
            "seconds": round(time.time() - started, 3),
        }
    except subprocess.TimeoutExpired:
        return {
            "status": "timeout",
            "stdout": "",
            "stderr": f"运行超过 {timeout} 秒。",
            "returncode": None,
            "seconds": timeout,
        }


def judge(set_obj, problem, code_path, data_dir, timeout=5):
    work_dir = tempfile.mkdtemp(prefix="c-tutor-", dir=os.path.join(data_dir, "tmp"))
    try:
        exe, _ = compile_c(code_path, work_dir)
    except TutorError as exc:
        record_attempt(set_obj, problem, "compile_error", None, str(exc), data_dir)
        raise

    results = []
    for idx, sample in enumerate(problem["samples"], 1):
        stdin_text = sample["input"]
        if stdin_text and not stdin_text.endswith("\n"):
            stdin_text += "\n"
        run = run_program(exe, stdin_text, timeout=timeout)
        if run["status"] == "ok":
            passed = outputs_match(sample["output"], run["stdout"])
        else:
            passed = False
        results.append({
            "index": idx,
            "input": sample["input"],
            "expected": sample["output"],
            "actual": run["stdout"],
            "stderr": run["stderr"],
            "status": run["status"],
            "passed": passed,
            "seconds": run["seconds"],
        })

    passed_all = all(r["passed"] for r in results)
    record_attempt(
        set_obj, problem,
        "pass" if passed_all else "fail",
        [r["index"] for r in results if not r["passed"]],
        "", data_dir,
    )
    return results, passed_all


def record_attempt(set_obj, problem, result, failed_samples, note, data_dir):
    entry = {
        "problem_id": problem["id"],
        "title": problem["title"],
        "at": now(),
        "result": result,
        "failed_samples": failed_samples or [],
        "note": (note or "")[:800],
    }
    set_obj.setdefault("attempts", []).append(entry)
    for p in set_obj["problems"]:
        if p["id"] == problem["id"]:
            p["attempts"].append(entry)
            p["last_result"] = result
    save_set(set_obj, data_dir)


# ---------------------------------------------------------------------------
# 输出格式
# ---------------------------------------------------------------------------

def difficulty_label(rating):
    if rating is None:
        return "-"
    if rating <= 800:
        return "入门"
    if rating <= 1200:
        return "简单"
    if rating <= 1600:
        return "中等"
    if rating <= 2000:
        return "较难"
    return "困难"


def print_problem(problem, show_answer=True):
    print(f"### {problem['title']}")
    diff = problem.get("difficulty")
    label = difficulty_label(diff) if isinstance(diff, int) else diff
    role = f"   类型：{problem['role']}" if problem.get("role") else ""
    print(f"- 题号：{problem['id']}   来源：{problem.get('source', '')}   难度：{label}{role}")
    print(f"- 链接：{problem.get('url', '')}")
    if problem.get("syntax"):
        print(f"- 语法点：{'、'.join(problem['syntax'])}")
    if problem.get("statement"):
        print("\n**题目**\n")
        print(problem["statement"])
    if problem.get("input"):
        print("\n**输入**\n")
        print(problem["input"])
    if problem.get("output"):
        print("\n**输出**\n")
        print(problem["output"])
    if problem.get("samples"):
        print("\n**样例**\n")
        for i, sample in enumerate(problem["samples"], 1):
            print(f"样例 {i} 输入：\n```\n{sample['input']}\n```")
            print(f"样例 {i} 输出：\n```\n{sample['output']}\n```")
    if problem.get("hint"):
        print(f"\n**提示**：{problem['hint']}")
    if show_answer and problem.get("answer_path"):
        print(f"\n**作答文件**：`{problem['answer_path']}`")


def render_result(results, passed_all):
    lines = []
    for r in results:
        if r["passed"]:
            lines.append(f"[PASS] 样例 {r['index']}（{r['seconds']}s）")
        elif r["status"] == "timeout":
            lines.append(f"[FAIL] 样例 {r['index']}：运行超时")
        else:
            lines.append(f"[FAIL] 样例 {r['index']}（{r['seconds']}s）")
            lines.append(f"  输入:\n{indent(r['input'], '    ')}")
            lines.append(f"  期望:\n{indent(r['expected'], '    ')}")
            lines.append(f"  实际:\n{indent(r['actual'] or '(无输出)', '    ')}")
            if r["stderr"]:
                lines.append(f"  错误输出:\n{indent(r['stderr'], '    ')}")
    lines.append("")
    lines.append("结果：全部样例通过。" if passed_all else "结果：存在未通过的样例，需要修改。")
    return "\n".join(lines)


def indent(text, prefix):
    return "\n".join(prefix + line for line in (text or "").split("\n"))


# ---------------------------------------------------------------------------
# 子命令
# ---------------------------------------------------------------------------

def cmd_search(args, data_dir):
    keyword = args.keyword
    if not keyword:
        raise TutorError("search 需要 --keyword。")
    if args.source == "local":
        bank = load_local_bank()
        rows = search_local(keyword, bank, args.limit)
        source = "local"
    else:
        try:
            rows = search_nowcoder(keyword, data_dir, args.max_rating, args.limit, args.refresh)
            source = "nowcoder"
        except TutorError as exc:
            if args.source == "nowcoder":
                raise
            print(f"[提示] 牛客不可用（{exc}），改用本地题库。", file=sys.stderr)
            rows = search_local(keyword, load_local_bank(), args.limit)
            source = "local"

    if args.json:
        print(json.dumps({"ok": True, "source": source, "results": rows}, ensure_ascii=False, indent=2))
        return 0

    if not rows:
        print("没有搜到题目。换个关键词，或用 --source local。")
        return 0
    print(f"搜索「{keyword}」（来源：{source}），共 {len(rows)} 条：\n")
    for i, row in enumerate(rows, 1):
        rating = difficulty_label(row["rating"])
        tags = " / ".join(row["tags"]) if row["tags"] else "-"
        print(f"{i:>2}. [{row['id']}] {row['title']}  难度:{rating}  标签:{tags}")
        print(f"    {row['url']}")
    return 0


def cmd_fetch(args, data_dir):
    if args.id.startswith("local-"):
        bank = load_local_bank()
        problem = next((p for p in bank["problems"] if p["id"] == args.id), None)
        if not problem:
            raise TutorError(f"本地题库没有 {args.id}")
    else:
        problem = fetch_problem(args.id, data_dir, refresh=args.refresh)
    if args.json:
        print(json.dumps(problem, ensure_ascii=False, indent=2))
    else:
        print_problem(problem, show_answer=False)
    return 0


def cmd_practice(args, data_dir):
    if not args.mode:
        raise TutorError(
            "还没有选择模式。请先介绍小登/中登/老登的区别并让用户选择，"
            "再用 --mode 小登|中登|老登 组卷（可先运行 modes 查看介绍）。"
        )
    progress = None
    if args.progress:
        progress = expand_progress([x.strip() for x in args.progress.split(",") if x.strip()])
    set_obj = make_set(
        args.mode, args.topic, args.count, data_dir,
        refresh=args.refresh, source=args.source, progress=progress,
        chapter=args.chapter, order=args.order,
    )
    if args.json:
        print(json.dumps(set_obj, ensure_ascii=False, indent=2))
        return 0

    chapter = set_obj.get("chapter")
    intro = f"练习已生成：{set_obj['id']}（模式：{set_obj['mode']}，共 {len(set_obj['problems'])} 题"
    intro += f"，章节：{chapter['title']}）" if chapter else "）"
    print(intro + "\n")
    if chapter and set_obj.get("coverage"):
        print("语法覆盖：")
        for syn in chapter["syntax"]:
            pid = set_obj["coverage"].get(syn)
            status = pid if pid else "未覆盖（需要现场补题）"
            print(f"- {syn} → {status}")
        print()
    print("=" * 60)
    for p in set_obj["problems"]:
        print_problem(p)
        print("-" * 60)
    if set_obj["notes"]:
        print("说明：")
        for note in set_obj["notes"]:
            print(f"- {note}")
    print("\n下一步：")
    print("1. 把每题解答写到对应「作答文件」；")
    print(f"2. 运行：python scripts/c_tutor.py judge --set {set_obj['id']} --problem <题号> --code <作答文件>")
    print(f"3. 全部完成后运行：python scripts/c_tutor.py summary --set {set_obj['id']}")
    return 0


def cmd_judge(args, data_dir):
    set_obj = load_set(args.set, data_dir)
    problem = next((p for p in set_obj["problems"] if p["id"] == args.problem), None)
    if problem is None:
        ids = ", ".join(p["id"] for p in set_obj["problems"])
        raise TutorError(f"练习 {args.set} 里没有题目 {args.problem}。可选：{ids}")

    try:
        results, passed_all = judge(set_obj, problem, args.code, data_dir, timeout=args.timeout)
    except TutorError:
        raise

    if args.json:
        print(json.dumps({"ok": True, "passed": passed_all, "results": results}, ensure_ascii=False, indent=2))
    else:
        print(f"判题：{problem['title']}（{problem['id']}）\n")
        print(render_result(results, passed_all))
    return 0 if passed_all else 1


def cmd_run(args, data_dir):
    work_dir = tempfile.mkdtemp(prefix="c-tutor-", dir=os.path.join(data_dir, "tmp"))
    exe, _ = compile_c(args.code, work_dir)
    stdin_text = ""
    if args.input:
        if os.path.exists(args.input):
            with open(args.input, encoding="utf-8") as f:
                stdin_text = f.read()
        else:
            stdin_text = args.input
    run = run_program(exe, stdin_text, timeout=args.timeout)
    print(f"运行状态：{run['status']}（{run['seconds']}s）")
    if run["stdout"]:
        print("标准输出：")
        print(run["stdout"])
    if run["stderr"]:
        print("标准错误：")
        print(run["stderr"])
    if run["returncode"] not in (0, None):
        print(f"退出码：{run['returncode']}")
    return 0


def cmd_record(args, data_dir):
    set_obj = load_set(args.set, data_dir)
    problem = next((p for p in set_obj["problems"] if p["id"] == args.problem), None)
    if problem is None:
        raise TutorError(f"练习 {args.set} 里没有题目 {args.problem}。")
    entry = {
        "problem_id": problem["id"],
        "title": problem["title"],
        "at": now(),
        "result": args.result or problem.get("last_result") or "note",
        "failed_samples": [],
        "note": args.note or "",
    }
    set_obj["attempts"].append(entry)
    problem["attempts"].append(entry)
    if args.result:
        problem["last_result"] = args.result
    if args.note:
        problem["note"] = args.note
    save_set(set_obj, data_dir)
    print(f"已记录：{problem['title']}（{entry['result']}）{entry['note']}")
    return 0


def cmd_glossary(args, data_dir):
    terms = load_glossary()["terms"]
    if args.list:
        for t in terms:
            print(f"{t['term']:<12} {t.get('chapter', ''):<6} {t['definition']}")
        return 0
    if not args.term:
        raise TutorError("glossary 需要术语，或加 --list 查看全部。")
    matches = find_glossary_terms(args.term)
    if not matches:
        raise TutorError(
            f"术语表里没有「{args.term}」。请按 SKILL.md 的六段式现场解释："
            "定义、为什么、语法、示例、常见错误、与已学知识的关系。"
        )
    if args.json:
        data = matches[0] if len(matches) == 1 else matches
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    for t in matches:
        print(f"## {t['term']}")
        if t.get("aliases"):
            print("- 别名：" + "、".join(t["aliases"]))
        print(f"- 章节：{t.get('chapter', '')}")
        print(f"- 定义：{t['definition']}")
        print(f"- 为什么需要：{t['why']}")
        print(f"- 语法：{t['syntax']}")
        print(f"- 示例：\n```c\n{t['example']}\n```")
        if t.get("pitfalls"):
            print("- 常见错误：" + "；".join(t["pitfalls"]))
        if t.get("related"):
            print("- 关联：" + "、".join(t["related"]))
        print()
    return 0


def build_summary(set_obj):
    problems = set_obj["problems"]
    attempts = set_obj.get("attempts", [])
    last = {}
    for a in attempts:
        last[a["problem_id"]] = a

    lines = [
        f"# C 语言学习总结（{set_obj['created_at']}）",
        "",
        "## 一、练习概况",
        "",
        f"- 模式：{set_obj['mode']}",
        f"- 题量：{len(problems)} 题",
        f"- 提交次数：{len(attempts)}",
    ]
    if set_obj.get("chapter"):
        lines.append(f"- 章节：{set_obj['chapter']['title']}")
    lines += [
        "",
        "## 二、题目明细",
        "",
        "| # | 题目 | 知识点 | 结果 |",
        "|---|---|---|---|",
    ]
    for p in problems:
        raw_result = (last.get(p["id"]) or {}).get("result")
        result = RESULT_LABELS.get(raw_result, raw_result) if raw_result else "未提交"
        topics = "、".join(p.get("topics", [])[:4]) or "-"
        lines.append(f"| {p['index']} | {p['title']} | {topics} | {result} |")

    section = 2
    if set_obj.get("chapter"):
        chapter = set_obj["chapter"]
        coverage = set_obj.get("coverage", {})
        lines += ["", f"## {CN_NUM[section]}、语法覆盖", "", "| 语法点 | 题目 | 状态 |", "|---|---|---|"]
        for syn in chapter["syntax"]:
            pid = coverage.get(syn)
            lines.append(f"| {syn} | {pid or '-'} | {'已覆盖' if pid else '缺题'} |")
        section += 1

    lines += ["", f"## {CN_NUM[section]}、错误与薄弱点", ""]
    section += 1
    failure_lines = []
    for p in problems:
        entry = last.get(p["id"])
        if not entry:
            continue
        if entry["result"] in ("fail", "compile_error"):
            failed = entry.get("failed_samples") or []
            if entry["result"] == "compile_error":
                failure_lines.append(f"- **{p['title']}**：编译错误，需要检查语法与类型。")
            else:
                failure_lines.append(
                    f"- **{p['title']}**：样例 {', '.join(map(str, failed)) or '未知'} 未通过。"
                )
        if entry.get("note"):
            failure_lines.append(f"- **{p['title']}** 备注：{entry['note'][:300]}")
    lines += failure_lines or ["- 暂时没有记录到错误。"]
    lines += ["", f"## {CN_NUM[section]}、知识点清单", ""]
    section += 1
    topics = []
    for p in problems:
        for t in p.get("topics", []):
            if t not in topics:
                topics.append(t)
    lines += [f"- {t}" for t in topics] or ["- 暂无"]

    lines += [
        "",
        f"## {CN_NUM[section]}、下一步建议",
        "",
        "- 把本表中「失败 / 未提交」的题重做一遍，先自己写，再看解析。",
        "- 针对上述薄弱点，各找 1–2 道同类型题练手。",
        "- 下次练习时告诉我想重点练哪些知识点。",
        "",
    ]
    return "\n".join(lines)


def cmd_summary(args, data_dir):
    set_obj = load_set(args.set, data_dir)
    markdown = build_summary(set_obj)
    os.makedirs(os.path.join(data_dir, "summaries"), exist_ok=True)
    base = os.path.join(data_dir, "summaries", f"C学习总结-{set_obj['id']}")
    md_path = base + ".md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(markdown)

    if args.format == "docx":
        try:
            from docx import Document
            from docx.shared import Pt
        except ImportError:
            print("[错误] 当前 Python 没有 python-docx，已生成 Markdown 版本：", md_path)
            print("可运行 pip install python-docx 后重试，或用办公文档工具转换。")
            return 2
        doc = Document()
        style = doc.styles["Normal"]
        style.font.name = "Microsoft YaHei"
        style.font.size = Pt(10.5)
        lines = markdown.split("\n")
        i = 0
        while i < len(lines):
            line = lines[i]
            if line.startswith("|"):
                block = []
                while i < len(lines) and lines[i].startswith("|"):
                    cells = [c.strip() for c in lines[i].strip("|").split("|")]
                    if not all(set(c) <= set("-: ") for c in cells):
                        block.append(cells)
                    i += 1
                if block:
                    table = doc.add_table(rows=len(block), cols=len(block[0]))
                    table.style = "Table Grid"
                    for r, row in enumerate(block):
                        for c, value in enumerate(row):
                            table.cell(r, c).text = value
                continue
            if line.startswith("# "):
                doc.add_heading(line[2:], level=1)
            elif line.startswith("## "):
                doc.add_heading(line[3:], level=2)
            elif line.strip():
                doc.add_paragraph(line)
            i += 1
        docx_path = base + ".docx"
        doc.save(docx_path)
        print(f"已生成：{docx_path}")
        return 0

    print(f"已生成：{md_path}\n")
    print(markdown)
    return 0


def cmd_modes(args, data_dir):
    print("先选个模式，区别主要在讲解深度、代码注释和知识范围：\n")
    for i, item in enumerate(MODE_INTRO, 1):
        print(f"{i}. **{item['name']}（{item['for']}）**：{item['explain']}；代码{item['code']}；{item['scope']}。")
    print("\n你选哪个？之后随时可以换。")
    return 0


def cmd_state(args, data_dir):
    session = load_session(data_dir)
    print("当前会话：")
    print(f"- 模式：{session.get('mode')}")
    print(f"- 已用题目：{len(session.get('used', []))} 道")
    print(f"- 练习记录：{', '.join(session.get('sets', [])) or '无'}")
    sets = []
    for set_id in session.get("sets", []):
        try:
            s = load_set(set_id, data_dir)
            done = sum(1 for p in s["problems"] if p.get("last_result") == "pass")
            sets.append(f"  {set_id}: {done}/{len(s['problems'])} 通过")
        except TutorError:
            continue
    if sets:
        print("历史练习：")
        print("\n".join(sets))
    return 0


def cmd_selftest(args, data_dir):
    ok = True
    try:
        compiler = find_compiler()
        print(f"[OK] 编译器：{compiler}")
    except TutorError as exc:
        print(f"[FAIL] {exc}")
        ok = False

    try:
        bank = load_local_bank()
        print(f"[OK] 本地题库：{len(bank['problems'])} 道题")
    except TutorError as exc:
        print(f"[FAIL] {exc}")
        ok = False

    try:
        chapters = load_chapters()["chapters"]
        print(f"[OK] 章节数据：{len(chapters)} 章")
    except TutorError as exc:
        print(f"[FAIL] {exc}")
        ok = False

    try:
        terms = load_glossary()["terms"]
        print(f"[OK] 术语表：{len(terms)} 条")
    except TutorError as exc:
        print(f"[FAIL] {exc}")
        ok = False

    try:
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "hello.c")
            with open(src, "w", encoding="utf-8") as f:
                f.write('#include <stdio.h>\nint main(void){printf("ok\\n");return 0;}\n')
            exe, _ = compile_c(src, tmp)
            run = run_program(exe, "")
            if run["stdout"].strip() == "ok":
                print("[OK] 编译与运行测试通过")
            else:
                print(f"[FAIL] 运行测试输出异常：{run['stdout']!r}")
                ok = False
    except TutorError as exc:
        print(f"[FAIL] 编译测试失败：{exc}")
        ok = False

    if args.online:
        try:
            rows = search_nowcoder("数组", data_dir, limit=3, refresh=True)
            print(f"[OK] 牛客搜索可用，返回 {len(rows)} 条")
        except TutorError as exc:
            print(f"[WARN] 牛客搜索不可用：{exc}")
    else:
        print("[跳过] 联网测试（加 --online 开启）")
    return 0 if ok else 2


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(
        prog="c_tutor.py",
        description="dsh-dl-c 配套脚本：牛客搜题、组卷、判题、总结。",
    )
    parser.add_argument("--data-dir", default=None, help="数据目录，默认 <当前目录>/.c-tutor")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("search", help="在牛客或本地题库搜题")
    p.add_argument("keyword")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--max-rating", type=int, default=None)
    p.add_argument("--source", choices=["auto", "nowcoder", "local"], default="auto")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("fetch", help="拉取一道题的题面与样例")
    p.add_argument("id")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("practice", help="生成一套练习")
    p.add_argument("--mode", default=None, choices=list(MODE_TOPICS), help="必填：先介绍模式并让用户选择")
    p.add_argument("--topic", default=None)
    p.add_argument("--count", type=int, default=6)
    p.add_argument("--chapter", default=None, help="按章节组卷，如：第10章 / ch10 / 数组和指针")
    p.add_argument("--order", choices=["easy", "hard"], default="easy", help="easy=由易到难（默认），hard=由难到易")
    p.add_argument("--progress", default=None, help="已学知识点，逗号分隔，如：变量,分支,循环,数组")
    p.add_argument("--source", choices=["auto", "nowcoder", "local"], default="auto")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_practice)

    p = sub.add_parser("judge", help="编译并逐样例判题")
    p.add_argument("--set", required=True)
    p.add_argument("--problem", required=True)
    p.add_argument("--code", required=True)
    p.add_argument("--timeout", type=int, default=5)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_judge)

    p = sub.add_parser("run", help="运行一段 C 代码")
    p.add_argument("--code", required=True)
    p.add_argument("--input", default="")
    p.add_argument("--timeout", type=int, default=5)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("record", help="记录练习结果或备注")
    p.add_argument("--set", required=True)
    p.add_argument("--problem", required=True)
    p.add_argument("--result", choices=["pass", "fail", "skip"], default=None)
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_record)

    p = sub.add_parser("summary", help="生成学习总结")
    p.add_argument("--set", required=True)
    p.add_argument("--format", choices=["md", "docx"], default="md")
    p.set_defaults(func=cmd_summary)

    p = sub.add_parser("modes", help="介绍三种讲题模式并请用户选择")
    p.set_defaults(func=cmd_modes)

    p = sub.add_parser("glossary", help="查术语解释（名称/函数/算法）")
    p.add_argument("term", nargs="?", default=None)
    p.add_argument("--list", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_glossary)

    p = sub.add_parser("state", help="查看会话状态")
    p.set_defaults(func=cmd_state)

    p = sub.add_parser("selftest", help="自检")
    p.add_argument("--online", action="store_true")
    p.set_defaults(func=cmd_selftest)

    # 允许 --data-dir 写在子命令之后（默认 SUPPRESS，不覆盖全局值）
    for child in sub.choices.values():
        child.add_argument("--data-dir", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    data_dir = args.data_dir or os.environ.get("C_TUTOR_DATA") or os.path.join(os.getcwd(), ".c-tutor")
    prepare_data_dir(data_dir)
    try:
        return args.func(args, data_dir)
    except TutorError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已中断。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
