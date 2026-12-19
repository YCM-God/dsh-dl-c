#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""c_tutor.py — 配对 dsh-dl-c skill 的 C 语言学习脚本。

能力：
  search    在牛客网（ac.nowcoder.com）按关键词搜索题目，失败时回退本地题库
  fetch     拉取并缓存一道题的题面与样例
  practice  生成一套练习（默认 5 道基础 + 1 道算法）；支持章节、进度、--wrong 错题重练
  hint      查看逐级提示（兼容单条 hint 与 hints 数组）
  judge     编译并运行用户的 C 代码，逐样例对比输出；--all 批量判题
  run       只运行一段 C 代码，不做判题
  record    记录一次练习结果或备注
  summary   生成 Markdown / DOCX 学习总结（含失败详情与跨套题薄弱点）
  glossary  查询术语解释
  modes     介绍三种模式
  state     查看当前会话状态
  selftest  自检：gcc、本地题库、可选联网

设计原则：
  - 只用 Python 标准库；gcc/clang 由系统提供。
  - 所有网络请求带缓存与限速；牛客反爬时自动回退本地题库。
  - 判题在本地完成，不上传用户代码。
  - 判题/运行使用独立临时目录并在结束时清理；超时不是安全沙箱。
"""

import argparse
import copy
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
# 每个可学知识点最早出现的章节，用于「学到第 X 章」的累计展开。
TOPIC_CHAPTER = {
    "输入输出": "ch02",
    "变量": "ch03",
    "字符串": "ch04",
    "循环": "ch06",
    "分支": "ch07",
    "函数": "ch09",
    "递归": "ch09",
    "数组": "ch10",
    "指针": "ch10",
    "排序": "ch10",
    "结构体": "ch14",
}
# 题库 topics 里的进阶/细分标签需要哪些已学知识点；未列出的标签默认必须本身已学。
# "__advanced__" 永远不在 learned 中，用于保守地拦截 小登 进度模式下的高阶章节题。
TOPIC_REQUIRES = {
    "数组": ["数组"], "矩阵": ["数组"],
    "指针": ["指针"], "字符串": ["字符串"], "结构体": ["结构体"],
    "递归": ["递归"], "排序": ["排序"],
    "字符": ["变量"], "浮点数": ["变量"], "long long": ["变量"],
    "运算": ["变量"], "取余": ["变量"], "数学": ["变量"],
    "switch": ["分支"], "二进制": ["循环"],
    "内存": ["指针"], "动态内存": ["指针"], "链表": ["指针", "结构体"],
    "位运算": ["__advanced__"], "宏": ["__advanced__"], "预处理": ["__advanced__"],
    "文件": ["__advanced__"],
}
CN_DIGITS = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
SET_ID_RE = re.compile(r"^\d{8}-\d{6}(?:-\d+)?$")


def _cn_to_int(text):
    """把 0–99 的简单中文数字转成整数；无法识别时返回 None。"""
    if not text:
        return None
    if "十" not in text:
        return CN_DIGITS.get(text) if len(text) == 1 else None
    left, _, right = text.partition("十")
    tens = CN_DIGITS.get(left, 1) if left else 1
    ones = CN_DIGITS.get(right, 0) if right else 0
    return tens * 10 + ones


def expand_progress(progress):
    """解析已学知识点。

    - 普通词（如「变量」「数组」）表示**确切**学过这些点，不再悄悄补全前面的内容。
    - 「学到X」按课程顺序展开成 X 及之前的内容。
    - 「第10章」「第十章」「ch10」「学到第10章」按章节累计展开。
    - 未知词或越界章节抛出 TutorError，而不是静默忽略。
    """
    if not progress:
        return None
    learned = set()
    valid_chapters = {c["id"] for c in load_chapters()["chapters"]}
    for item in progress:
        raw = (item or "").strip()
        if not raw:
            continue
        token = raw
        cumulative = False
        if token.startswith("学到"):
            cumulative = True
            token = token[2:].strip(" \t:：,，")
        m = re.fullmatch(r"第\s*([0-9]+|[零一二三四五六七八九十]+)\s*章", token)
        ch_num = None
        if m:
            ch_num = int(m.group(1)) if m.group(1).isdigit() else _cn_to_int(m.group(1))
        else:
            m2 = re.fullmatch(r"ch\s*0*(\d+)", token, re.I)
            if m2:
                ch_num = int(m2.group(1))
        if ch_num is not None:
            cid = "ch%02d" % ch_num
            if cid not in valid_chapters:
                raise TutorError(f"未知章节「{raw}」。可选章节：{', '.join(sorted(valid_chapters))}")
            for topic in LEARNABLE_TOPICS:
                mapped = TOPIC_CHAPTER.get(topic)
                if mapped and int(mapped[2:]) <= ch_num:
                    learned.add(topic)
            continue
        if token not in LEARNABLE_TOPICS:
            raise TutorError(
                f"未知进度项「{raw}」。可写知识点：{'、'.join(LEARNABLE_TOPICS)}；"
                "或写「学到X」「第10章」「ch10」表示累计进度。"
            )
        if cumulative:
            learned.update(LEARNABLE_TOPICS[: LEARNABLE_TOPICS.index(token) + 1])
        else:
            learned.add(token)
    return sorted(learned, key=LEARNABLE_TOPICS.index)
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
        "version": 2,
        "mode": None,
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
    """从本地题库挑一道题。

    找不到匹配 topic 的题时允许回退到任意合适难度的题，但会在返回值的
    ``_pick`` 字段里如实记录 requested / matched，供组卷说明使用。
    """
    learned = set(progress) if progress else None

    def allowed(p):
        if p["id"] in exclude:
            return False
        if p.get("difficulty") and cap and p["difficulty"] > cap:
            return False
        if learned is not None:
            for t in p.get("topics", []):
                if t in learned:
                    continue
                requires = TOPIC_REQUIRES.get(t, [t])
                if any(req not in learned for req in requires):
                    return False
        return True

    pool = [p for p in bank["problems"] if allowed(p)]
    candidates = []
    if topic:
        for p in pool:
            haystack = " ".join([p["title"], p["statement"], " ".join(p["topics"])])
            if topic in haystack:
                candidates.append(p)
    else:
        candidates = list(pool)
    matched = bool(candidates) or not topic
    fallback_used = False
    if not candidates:
        candidates = pool
        fallback_used = True
    if not candidates:
        return None
    candidates.sort(key=lambda p: p["difficulty"])
    p = dict(candidates[0])
    p["source"] = "local"
    p["url"] = f"local://{p['id']}"
    p["samples"] = p["samples"]
    p["topics"] = p["topics"]
    p["_pick"] = {
        "requested": topic,
        "matched": matched and not fallback_used,
        "fallback": fallback_used,
    }
    return p


def _topics_text(problem, limit=3):
    topics = problem.get("topics") or problem.get("syntax") or []
    return "、".join(topics[:limit]) or "综合"


def _local_pick_note(index, picked, requested, algo=False):
    """生成与实际选中题一致的组卷说明，避免「说明写循环、实际给分支」。"""
    info = picked.get("_pick") or {}
    label = "算法题" if algo else f"第 {index} 题"
    if requested and not info.get("matched", True):
        return (
            f"{label}：本地题库没有匹配「{requested}」的题目，"
            f"改用《{picked['title']}》（{_topics_text(picked)}）替代。"
        )
    if requested:
        return f"{label}使用本地题库（{requested}）。"
    return f"{label}使用本地题库。"


def _strip_internal_fields(problem):
    for key in [k for k in problem if k.startswith("_")]:
        problem.pop(key, None)
    return problem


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
    all_candidates = [
        p for p in bank["problems"]
        if ch["id"] in p.get("chapters", [p.get("chapter")])
    ]
    if not all_candidates:
        raise TutorError(f"{ch['title']} 还没有本地题目，请换一章或用 --topic 组卷。")

    build_notes = []
    cap = MODE_RATING.get(mode, 1900)
    candidates = [p for p in all_candidates if not p.get("difficulty") or p["difficulty"] <= cap]
    if not candidates:
        candidates = all_candidates
        build_notes.append(
            f"{mode}模式的建议难度上限是 {cap}，但《{ch['title']}》在题库里的题都高于该上限；"
            "为保证语法覆盖，已保留这些题目。"
        )
    elif len(candidates) < len(all_candidates):
        build_notes.append(
            f"已按{mode}模式难度上限 {cap} 过滤掉 {len(all_candidates) - len(candidates)} 道更难的本章题。"
        )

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
            and (not cap or not p.get("difficulty") or p["difficulty"] <= cap)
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
    return basics, coverage, missing, build_notes


def finalize_set(mode, topic, problems, notes, data_dir, extra=None, progress=None):
    if not problems:
        raise TutorError("没有组出任何题目。请检查网络，或使用 --source local。")
    base_id = stamp()
    set_id = base_id
    suffix = 1
    while (os.path.exists(os.path.join(data_dir, "runs", set_id + ".json"))
           or os.path.exists(os.path.join(data_dir, "runs", set_id))):
        suffix += 1
        set_id = f"{base_id}-{suffix}"
    run_dir = os.path.join(data_dir, "runs", set_id)
    os.makedirs(run_dir, exist_ok=True)
    for idx, p in enumerate(problems, 1):
        _strip_internal_fields(p)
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
    save_set(set_obj, data_dir)

    session = load_session(data_dir)
    session["mode"] = mode
    session.setdefault("sets", []).append(set_id)
    if progress is not None:
        session["progress"] = list(progress)
    session.setdefault("used", [])
    for p in problems:
        if p["id"] not in session["used"]:
            session["used"].append(p["id"])
    save_session(data_dir, session)
    return set_obj


def make_chapter_set(mode, chapter_query, count, data_dir, refresh, source, order, progress=None):
    ch = resolve_chapter(chapter_query)
    problems, coverage, missing, build_notes = build_chapter_problems(
        ch, mode, count, data_dir, refresh, source, order
    )
    notes = [f"按《{ch['title']}》组卷，语法覆盖见下。"] + list(build_notes)
    if missing:
        notes.append("以下语法点本地题库没有覆盖到，需要现场补一道：" + "、".join(missing))
    if not any(p.get("role") in ("算法", "挑战") for p in problems):
        if source == "local":
            notes.append("本章没有额外的挑战题；需要时可加 --source auto 尝试从牛客补一道。")
        else:
            notes.append("本次没有找到额外的挑战题（本地题库与在线源均无合适结果）。")
    if len(problems) < 6:
        notes.append(f"本次共 {len(problems)} 道；题量以语法覆盖为准，没有硬凑到 6 道。")
    if progress:
        notes.append("章节组卷按章节范围出题；--progress 只记录到会话，不参与本章筛选。")
    return finalize_set(
        mode, None, problems, notes, data_dir,
        extra={"chapter": ch, "coverage": coverage, "missing": missing},
        progress=progress,
    )


def make_set(mode, topic, count, data_dir, refresh=False, source="auto", progress=None,
             chapter=None, order="easy", wrong=False):
    if not mode:
        raise TutorError(
            "还没有选择模式。请先介绍小登/中登/老登的区别并让用户选择，"
            "再用 --mode 小登|中登|老登 组卷（可先运行 modes 查看介绍）。"
        )
    if mode not in MODE_TOPICS:
        raise TutorError(f"未知模式：{mode}（可选：小登 / 中登 / 老登）")
    if wrong:
        if chapter:
            raise TutorError("--wrong 错题重练不能和 --chapter 同时使用。")
        return make_wrong_set(mode, count, data_dir)
    if chapter:
        return make_chapter_set(mode, chapter, count, data_dir, refresh, source, order, progress)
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
    if progress:
        learned_order = [t for t in LEARNABLE_TOPICS if t in set(progress)]
        if learned_order:
            topics = learned_order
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
                notes.append(_local_pick_note(i + 1, picked, wanted))
        if picked is None and source != "local":
            picked = pick_problem(wanted, cap, exclude, data_dir, refresh, source, prefer)
            if picked is None and prefer:
                picked = pick_problem(wanted, cap, exclude, data_dir, refresh, source)
        if picked is None and not local_first:
            picked = pick_local(wanted, cap, exclude, bank, progress)
            if picked:
                notes.append(_local_pick_note(i + 1, picked, wanted))
        if picked is None:
            for fallback in FALLBACK_TOPICS:
                if source != "local":
                    picked = pick_problem(fallback, cap, exclude, data_dir, refresh, source, prefer)
                    if picked:
                        notes.append(f"第 {i + 1} 题改用「{fallback}」（牛客）。")
                        break
                if picked is None:
                    picked = pick_local(fallback, cap, exclude, bank, progress)
                    if picked:
                        notes.append(_local_pick_note(i + 1, picked, fallback))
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
                notes.append(_local_pick_note(None, picked, algo_topic, algo=True))
        if picked:
            exclude.add(picked["id"])
            problems.append(picked)
        else:
            notes.append("没有找到合适的算法题，已跳过。")

    return finalize_set(mode, topic, problems, notes, data_dir, progress=progress)


def collect_wrong_problems(data_dir):
    """汇总所有套题，按题目最新一次结果找出仍未通过的题（去重）。"""
    latest = {}
    for set_obj in iter_sets(data_dir):
        for p in set_obj.get("problems", []):
            attempts = p.get("attempts") or []
            if attempts:
                last = attempts[-1]
                at = last.get("at") or set_obj.get("created_at", "")
                result = last.get("result")
            elif p.get("last_result"):
                at = set_obj.get("created_at", "")
                result = p.get("last_result")
            else:
                continue
            key = p["id"]
            if key not in latest or at >= latest[key]["at"]:
                latest[key] = {"at": at, "result": result, "problem": p, "set_id": set_obj["id"]}
    wrong = [v for v in latest.values() if v["result"] in ("fail", "compile_error")]
    wrong.sort(key=lambda v: (v["problem"].get("difficulty") or 0, v["problem"]["id"]))
    return wrong


def make_wrong_set(mode, count, data_dir):
    wrong = collect_wrong_problems(data_dir)
    if not wrong:
        raise TutorError("还没有错题记录（最近一次结果为未通过或编译错误的题）。先做几道题再来重练。")
    total = len(wrong)
    picked = wrong[: max(1, count)]
    problems = []
    for entry in picked:
        item = copy.deepcopy(entry["problem"])
        _strip_internal_fields(item)
        item["role"] = "错题重练"
        item["wrong_from_set"] = entry["set_id"]
        item["wrong_last_result"] = entry["result"]
        problems.append(item)
    notes = [f"从历史记录中找出 {total} 道最近仍未通过的题，本次取 {len(problems)} 道重练（由易到难）。"]
    if total > len(problems):
        notes.append(f"还有 {total - len(problems)} 道错题未纳入本次；可用 --count {total} 全部重练。")
    notes.append("重练不限制模式难度上限；模式只影响讲解深度与代码注释要求。")
    return finalize_set(mode, "错题重练", problems, notes, data_dir, extra={"wrong_review": True})


def collect_weak_points(data_dir):
    """跨套题统计各知识点的尝试次数与失败率；只统计 pass/fail/compile_error。"""
    stats = {}
    for set_obj in iter_sets(data_dir):
        pmap = {p["id"]: p for p in set_obj.get("problems", [])}
        for attempt in set_obj.get("attempts", []):
            result = attempt.get("result")
            if result not in ("pass", "fail", "compile_error"):
                continue
            problem = pmap.get(attempt.get("problem_id"))
            if not problem:
                continue
            topics = list(dict.fromkeys((problem.get("topics") or [])[:4]))
            for topic in topics:
                d = stats.setdefault(topic, {"attempts": 0, "failed": 0})
                d["attempts"] += 1
                if result != "pass":
                    d["failed"] += 1
    rows = []
    for topic, d in stats.items():
        rows.append({
            "topic": topic,
            "attempts": d["attempts"],
            "failed": d["failed"],
            "rate": d["failed"] / d["attempts"] if d["attempts"] else 0.0,
        })
    rows.sort(key=lambda r: (-r["rate"], -r["attempts"], r["topic"]))
    return rows


def load_set(set_id, data_dir):
    if not isinstance(set_id, str) or not SET_ID_RE.match(set_id):
        raise TutorError(f"套题 ID 格式不合法：{set_id!r}（应形如 20261219-114050 或 20261219-114050-2）。")
    path = os.path.join(data_dir, "runs", set_id + ".json")
    if not os.path.exists(path):
        raise TutorError(f"找不到练习 {set_id}。先用 practice 生成一套题。")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_set(set_obj, data_dir):
    if not isinstance(set_obj.get("id"), str) or not SET_ID_RE.match(set_obj["id"]):
        raise TutorError(f"套题 ID 格式不合法：{set_obj.get('id')!r}")
    path = os.path.join(data_dir, "runs", set_obj["id"] + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(set_obj, f, ensure_ascii=False, indent=2)


def iter_sets(data_dir):
    """按生成顺序遍历 runs/ 下所有合法的套题 JSON。"""
    runs_dir = os.path.join(data_dir, "runs")
    if not os.path.isdir(runs_dir):
        return
    set_ids = []
    for name in os.listdir(runs_dir):
        if name.endswith(".json") and SET_ID_RE.match(name[:-5]):
            set_ids.append(name[:-5])
    # 同秒冲突生成的 -2/-10 后缀必须按数值排序，否则 "-10" 会排在 "-2" 前面。
    set_ids.sort(key=lambda sid: ("-".join(sid.split("-")[:2]),
                                  int(sid.split("-")[2]) if len(sid.split("-")) > 2 else 1))
    for set_id in set_ids:
        name = set_id + ".json"
        try:
            with open(os.path.join(runs_dir, name), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("id") == set_id and isinstance(data.get("problems"), list):
            yield data


# ---------------------------------------------------------------------------
# 判题
# ---------------------------------------------------------------------------

def find_compiler():
    for name in ("gcc", "clang", "cc"):
        path = shutil.which(name)
        if path:
            return path
    raise TutorError("没有找到 C 编译器。请安装 gcc（Windows 可用 MSYS2/MinGW），或改用静态分析。")


def compile_c(code_path, work_dir, sanitize=False):
    if not os.path.exists(code_path):
        raise TutorError(f"代码文件不存在：{code_path}")
    compiler = find_compiler()
    exe = os.path.join(work_dir, "a.exe" if os.name == "nt" else "a.out")
    cmd = [compiler, "-std=c11", "-O2", "-Wall", "-Wextra"]
    if sanitize:
        cmd += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-g"]
    cmd += [code_path, "-o", exe]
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
        message = "编译失败：\n" + (proc.stderr or proc.stdout).strip()
        if sanitize:
            message += "\n提示：--sanitize 需要编译器带 ASan/UBSan 运行库；若当前编译器不支持，请去掉该参数重试。"
        raise TutorError(message)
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


def _clip(text, limit=600):
    text = "" if text is None else str(text)
    if len(text) <= limit:
        return text
    return text[:limit] + "…（已截断）"


def _cleanup_work_dir(path, attempts=20, delay=0.1):
    """Windows 上进程刚退出时可执行文件可能仍被短暂占用，重试删除直到释放。"""
    for _ in range(attempts):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return True
        time.sleep(delay)
    return not os.path.exists(path)


def judge(set_obj, problem, code_path, data_dir, timeout=5, sanitize=False):
    if timeout is None or timeout <= 0:
        raise TutorError("--timeout 必须是正数（秒）。")
    work_dir = tempfile.mkdtemp(prefix="c-tutor-", dir=os.path.join(data_dir, "tmp"))
    try:
        try:
            exe, proc = compile_c(code_path, work_dir, sanitize=sanitize)
        except TutorError as exc:
            record_attempt(set_obj, problem, "compile_error", None, str(exc), data_dir)
            raise
        warnings = (proc.stderr or "").strip()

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
                "returncode": run["returncode"],
            })

        passed_all = all(r["passed"] for r in results)
        failures = [
            {
                "index": r["index"],
                "input": _clip(r["input"], 300),
                "expected": _clip(r["expected"], 400),
                "actual": _clip(r["actual"], 400),
                "stderr": _clip(r["stderr"], 300),
                "status": r["status"],
                "returncode": r["returncode"],
            }
            for r in results if not r["passed"]
        ][:3]
        record_attempt(
            set_obj, problem,
            "pass" if passed_all else "fail",
            [r["index"] for r in results if not r["passed"]],
            "", data_dir, failures=failures,
        )
        return results, passed_all, warnings
    finally:
        _cleanup_work_dir(work_dir)


def record_attempt(set_obj, problem, result, failed_samples, note, data_dir, failures=None):
    entry = {
        "problem_id": problem["id"],
        "title": problem["title"],
        "at": now(),
        "result": result,
        "failed_samples": failed_samples or [],
        "note": (note or "")[:800],
        "failures": failures or [],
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
    hints = problem_hints(problem)
    if hints:
        label = "提示（第 1 级）" if len(hints) > 1 else "提示"
        print(f"\n**{label}**：{hints[0]}")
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
            if r.get("returncode") not in (0, None):
                lines.append(f"  退出码：{r['returncode']}")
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
        chapter=args.chapter, order=args.order, wrong=args.wrong,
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
    print(f"   或全部写完后一次运行：python scripts/c_tutor.py judge --set {set_obj['id']} --all")
    print(f"3. 全部完成后运行：python scripts/c_tutor.py summary --set {set_obj['id']}")
    return 0


def _one_line(text, limit=90):
    line = " ↵ ".join((text or "").splitlines()) or "(空)"
    return line if len(line) <= limit else line[:limit] + "…"


def _judge_all(args, set_obj, data_dir):
    """批量判题：遍历套题里已有非空作答文件的题目，未作答的跳过。"""
    batch = []
    for p in set_obj["problems"]:
        path = p.get("answer_path") or ""
        base = {"index": p["index"], "problem": p["id"], "title": p["title"]}
        if not path or not os.path.exists(path) or os.path.getsize(path) == 0:
            batch.append(dict(base, status="not_attempted", passed=False, results=[], warnings=""))
            continue
        try:
            results, passed_all, warnings = judge(
                set_obj, p, path, data_dir, timeout=args.timeout, sanitize=args.sanitize,
            )
            batch.append(dict(
                base,
                status="passed" if passed_all else "failed",
                passed=passed_all,
                results=results,
                warnings=warnings,
            ))
        except TutorError as exc:
            batch.append(dict(base, status="compile_error", passed=False, results=[],
                              warnings="", error=str(exc)))

    attempted = [x for x in batch if x["status"] != "not_attempted"]
    all_passed = bool(attempted) and all(x["passed"] for x in attempted)
    if args.json:
        print(json.dumps({
            "ok": all_passed,
            "passed": all_passed,
            "attempted": len(attempted),
            "total": len(batch),
            "results": batch,
        }, ensure_ascii=False, indent=2))
        return 0 if all_passed else 1

    print(f"批量判题：{set_obj['id']}（已作答 {len(attempted)}/{len(batch)} 题）\n")
    for item in batch:
        label = f"{item['index']}. {item['title']}（{item['problem']}）"
        if item["status"] == "not_attempted":
            print(f"[未作答] {label}")
        elif item["status"] == "passed":
            print(f"[PASS] {label}")
        elif item["status"] == "compile_error":
            print(f"[编译错误] {label}")
            print(indent(_clip(item.get("error") or "", 500), "    "))
        else:
            failed = [r for r in item["results"] if not r["passed"]]
            nums = ", ".join(str(r["index"]) for r in failed)
            print(f"[FAIL] {label}：样例 {nums} 未通过")
            if failed:
                r = failed[0]
                print(f"    首个失败样例 {r['index']}：期望 {_one_line(r['expected'])} ｜ 实际 {_one_line(r['actual'])}")
        if item.get("warnings"):
            print(f"    [编译警告] {_clip(item['warnings'], 300)}")
    print("")
    if not attempted:
        print("结果：还没有任何非空的作答文件。请先把代码写到各题的作答文件。")
    elif all_passed:
        print(f"结果：已作答的 {len(attempted)} 题全部通过（共 {len(batch)} 题）。")
    else:
        passed_n = sum(1 for x in attempted if x["passed"])
        print(f"结果：通过 {passed_n}/{len(attempted)} 题（已作答）；共 {len(batch)} 题，未作答 {len(batch) - len(attempted)} 题。")
    return 0 if all_passed else 1


def cmd_judge(args, data_dir):
    set_obj = load_set(args.set, data_dir)
    if args.all:
        return _judge_all(args, set_obj, data_dir)
    if not args.problem or not args.code:
        raise TutorError("judge 需要 --problem 与 --code；或用 --all 批量判题（需先写各题的作答文件）。")
    problem = next((p for p in set_obj["problems"] if p["id"] == args.problem), None)
    if problem is None:
        ids = ", ".join(p["id"] for p in set_obj["problems"])
        raise TutorError(f"练习 {args.set} 里没有题目 {args.problem}。可选：{ids}")
    try:
        results, passed_all, warnings = judge(
            set_obj, problem, args.code, data_dir, timeout=args.timeout, sanitize=args.sanitize,
        )
    except TutorError as exc:
        if args.json:
            print(json.dumps({"ok": False, "passed": False, "error": str(exc), "results": []},
                             ensure_ascii=False, indent=2))
            return 2
        raise

    if args.json:
        print(json.dumps({"ok": True, "passed": passed_all, "warnings": warnings, "results": results},
                         ensure_ascii=False, indent=2))
    else:
        print(f"判题：{problem['title']}（{problem['id']}）\n")
        if warnings:
            print("[编译警告]\n" + warnings + "\n")
        print(render_result(results, passed_all))
    return 0 if passed_all else 1


def cmd_run(args, data_dir):
    if args.timeout is None or args.timeout <= 0:
        raise TutorError("--timeout 必须是正数（秒）。")
    work_dir = tempfile.mkdtemp(prefix="c-tutor-", dir=os.path.join(data_dir, "tmp"))
    try:
        exe, proc = compile_c(args.code, work_dir, sanitize=args.sanitize)
        warnings = (proc.stderr or "").strip()
        stdin_text = ""
        if args.input:
            if os.path.exists(args.input):
                with open(args.input, encoding="utf-8") as f:
                    stdin_text = f.read()
            else:
                stdin_text = args.input
        run = run_program(exe, stdin_text, timeout=args.timeout)
        print(f"运行状态：{run['status']}（{run['seconds']}s）")
        if warnings:
            print("编译警告：")
            print(warnings)
        if run["stdout"]:
            print("标准输出：")
            print(run["stdout"])
        if run["stderr"]:
            print("标准错误：")
            print(run["stderr"])
        if run["returncode"] not in (0, None):
            print(f"退出码：{run['returncode']}")
        return 0 if run["status"] == "ok" and run["returncode"] == 0 else 1
    finally:
        _cleanup_work_dir(work_dir)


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
        "note": (args.note or "")[:800],
        "failures": [],
    }
    set_obj["attempts"].append(entry)
    problem["attempts"].append(entry)
    if args.result:
        problem["last_result"] = args.result
    if args.note:
        problem["note"] = args.note[:800]
    save_set(set_obj, data_dir)
    print(f"已记录：{problem['title']}（{entry['result']}）{entry['note']}")
    return 0


def problem_hints(problem):
    """返回题目的分级提示列表；优先读 hints 数组，兼容旧的单条 hint。"""
    raw = problem.get("hints")
    if isinstance(raw, list):
        hints = [str(x).strip() for x in raw if str(x).strip()]
        if hints:
            return hints
    hint = (problem.get("hint") or "").strip()
    return [hint] if hint else []


def cmd_hint(args, data_dir):
    if args.set:
        set_obj = load_set(args.set, data_dir)
        problem = next((p for p in set_obj["problems"] if p["id"] == args.problem), None)
        if problem is None:
            ids = ", ".join(p["id"] for p in set_obj["problems"])
            raise TutorError(f"练习 {args.set} 里没有题目 {args.problem}。可选：{ids}")
    elif args.problem.startswith("local-"):
        problem = next((p for p in load_local_bank()["problems"] if p["id"] == args.problem), None)
        if problem is None:
            raise TutorError(f"本地题库没有 {args.problem}")
        problem = _local_copy(problem)
    else:
        problem = fetch_problem(args.problem, data_dir)

    hints = problem_hints(problem)
    if not hints:
        raise TutorError(f"《{problem['title']}》还没有提示。可按六段式先讲相关概念，或让我现场补一条提示。")
    total = len(hints)
    requested = 1 if args.level is None else args.level
    if requested < 1:
        raise TutorError("--level 从 1 开始。")
    note = ""
    level = requested
    if level > total:
        note = f"本题目前只有 {total} 级提示，暂无第 {level} 级；已给出最高级（第 {total} 级）。更多级别待题库补充。"
        level = total
    if args.json:
        print(json.dumps({
            "problem_id": problem["id"],
            "title": problem["title"],
            "level_requested": requested,
            "level_returned": level,
            "total_levels": total,
            "hint": hints[level - 1],
            "note": note,
        }, ensure_ascii=False, indent=2))
        return 0
    print(f"《{problem['title']}》（{problem['id']}）第 {level}/{total} 级提示：\n")
    print(hints[level - 1])
    if note:
        print("\n说明：" + note)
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


def _md_cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def _md_inline(text, limit=70):
    value = _one_line(text, limit).replace("`", "'")
    return "`" + value + "`"


def build_summary(set_obj, weak_stats=None):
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
    if set_obj.get("wrong_review"):
        lines.append("- 类型：错题重练")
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
        lines.append(f"| {p['index']} | {_md_cell(p['title'])} | {_md_cell(topics)} | {result} |")

    section = 2
    if set_obj.get("chapter"):
        chapter = set_obj["chapter"]
        coverage = set_obj.get("coverage", {})
        lines += ["", f"## {CN_NUM[section]}、语法覆盖", "", "| 语法点 | 题目 | 状态 |", "|---|---|---|"]
        for syn in chapter["syntax"]:
            pid = coverage.get(syn)
            lines.append(f"| {_md_cell(syn)} | {pid or '-'} | {'已覆盖' if pid else '缺题'} |")
        section += 1

    lines += ["", f"## {CN_NUM[section]}、错误与薄弱点", ""]
    section += 1
    failure_lines = []
    for p in problems:
        entry = last.get(p["id"])
        if not entry:
            continue
        if entry["result"] == "compile_error":
            detail = entry.get("note") or ""
            tail = f"最近一次报错：{_md_inline(detail, 160)}" if detail else "需要检查语法与类型。"
            failure_lines.append(f"- **{p['title']}**：编译错误，{tail}")
        elif entry["result"] == "fail":
            failed = entry.get("failed_samples") or []
            line = f"- **{p['title']}**：样例 {', '.join(map(str, failed)) or '未知'} 未通过。"
            fails = entry.get("failures") or []
            if fails:
                f = fails[0]
                line += (
                    f" 最近一次首个失败样例 {f.get('index')}："
                    f"输入 {_md_inline(f.get('input', ''), 70)}，"
                    f"期望 {_md_inline(f.get('expected', ''), 60)}，"
                    f"实际 {_md_inline(f.get('actual') or '(无输出)', 60)}。"
                )
            failure_lines.append(line)
        if entry.get("note"):
            failure_lines.append(f"- **{p['title']}** 备注：{entry['note'][:300]}")
    lines += failure_lines or ["- 暂时没有记录到错误。"]

    if weak_stats is not None:
        lines += [
            "",
            f"## {CN_NUM[section]}、跨套题薄弱点（全部练习累计）",
            "",
            "| 知识点 | 累计尝试 | 失败 | 失败率 |",
            "|---|---:|---:|---:|",
        ]
        if weak_stats:
            for row in weak_stats:
                lines.append(
                    f"| {_md_cell(row['topic'])} | {row['attempts']} | {row['failed']} | {row['rate'] * 100:.0f}% |"
                )
        else:
            lines.append("| - | 0 | 0 | - |")
        section += 1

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
        "- 可用 `practice --mode <模式> --wrong` 把历史错题重新组卷。",
        "",
    ]
    return "\n".join(lines)


def _markdown_to_docx(markdown, docx_path):
    """把学习总结 Markdown 转成带标题层级、粗体/行内代码和表格的 DOCX。"""
    from docx import Document
    from docx.shared import Pt
    from docx.oxml.ns import qn

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Microsoft YaHei"
    style.font.size = Pt(10.5)
    rpr = style.element.get_or_add_rPr()
    rpr.get_or_add_rFonts().set(qn("w:eastAsia"), "Microsoft YaHei")

    def add_runs(paragraph, text, base_bold=False):
        parts = re.split(r"(\*\*.+?\*\*|`[^`]+`)", text)
        for part in parts:
            if not part:
                continue
            if part.startswith("**") and part.endswith("**") and len(part) > 4:
                run = paragraph.add_run(part[2:-2])
                run.bold = True
            elif part.startswith("`") and part.endswith("`") and len(part) > 2:
                run = paragraph.add_run(part[1:-1])
                run.font.name = "Consolas"
                run.font.size = Pt(9.5)
                run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Consolas")
            else:
                run = paragraph.add_run(part)
                run.bold = base_bold

    lines = markdown.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("|"):
            block = []
            while i < len(lines) and lines[i].startswith("|"):
                raw = lines[i].strip()
                cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", raw.strip("|"))]
                if not all(c and set(c) <= set("-: ") for c in cells):
                    block.append(cells)
                i += 1
            if block:
                cols = max(len(r) for r in block)
                table = doc.add_table(rows=len(block), cols=cols)
                table.style = "Table Grid"
                for r, row in enumerate(block):
                    for c in range(cols):
                        cell = table.cell(r, c)
                        add_runs(cell.paragraphs[0], row[c] if c < len(row) else "", base_bold=(r == 0))
            continue
        if line.startswith("# "):
            doc.add_heading(line[2:], level=1)
        elif line.startswith("## "):
            doc.add_heading(line[3:], level=2)
        elif line.startswith("### "):
            doc.add_heading(line[4:], level=3)
        elif line.startswith("- "):
            p = doc.add_paragraph(style="List Bullet")
            add_runs(p, line[2:])
        elif line.strip():
            p = doc.add_paragraph()
            add_runs(p, line)
        i += 1
    doc.save(docx_path)


def cmd_summary(args, data_dir):
    set_obj = load_set(args.set, data_dir)
    weak_stats = collect_weak_points(data_dir)
    markdown = build_summary(set_obj, weak_stats=weak_stats)
    os.makedirs(os.path.join(data_dir, "summaries"), exist_ok=True)
    base = os.path.join(data_dir, "summaries", f"C学习总结-{set_obj['id']}")
    md_path = base + ".md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(markdown)

    if args.format == "docx":
        try:
            _markdown_to_docx(markdown, base + ".docx")
        except ImportError:
            print("[提示] 当前 Python 没有 python-docx，已生成 Markdown 版本：", md_path)
            print("安装 python-docx 后可重试 --format docx。")
            return 0
        print(f"已生成：{base + '.docx'}")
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
    print(f"- 模式：{session.get('mode') or '未选择'}")
    progress = session.get("progress") or []
    print(f"- 已学知识点：{'、'.join(progress) if progress else '未记录'}")
    print(f"- 已用题目：{len(session.get('used', []))} 道")
    print(f"- 练习记录：{', '.join(session.get('sets', [])) or '无'}")
    sets = []
    for set_id in session.get("sets", []):
        try:
            s = load_set(set_id, data_dir)
            done = sum(1 for p in s["problems"] if p.get("last_result") == "pass")
            total = len(s["problems"]) or 1
            sets.append(f"  {set_id}: {done}/{len(s['problems'])} 通过（{done / total * 100:.0f}%）")
        except TutorError:
            continue
    if sets:
        print("历史练习：")
        print("\n".join(sets))
    return 0


def validate_data(bank, chapters, terms):
    """静态校验题库、章节、术语表的结构与交叉引用，返回错误列表。"""
    errors = []
    if not isinstance(bank, dict) or not isinstance(bank.get("problems"), list) or not bank["problems"]:
        return ["本地题库 problems 为空或格式错误"]
    chapter_map = {}
    for c in chapters if isinstance(chapters, list) else []:
        if not isinstance(c, dict) or not c.get("id") or not c.get("title") or not c.get("syntax"):
            errors.append(f"章节数据不完整：{str(c)[:60]}")
            continue
        if c["id"] in chapter_map:
            errors.append(f"章节 id 重复：{c['id']}")
        chapter_map[c["id"]] = c
    if not chapter_map:
        errors.append("章节数据为空")

    required = ("id", "title", "chapter", "chapters", "syntax", "topics",
                "difficulty", "level", "statement", "input", "output", "samples", "hint")
    seen = set()
    for idx, p in enumerate(bank["problems"], 1):
        if not isinstance(p, dict):
            errors.append(f"题库第 {idx} 项不是对象")
            continue
        label = p.get("id") or f"第{idx}题"
        missing = [k for k in required if k not in p or p[k] in (None, "", [])]
        if missing:
            errors.append(f"{label} 缺字段：{'、'.join(missing)}")
        if p.get("id") in seen:
            errors.append(f"题目 id 重复：{p.get('id')}")
        seen.add(p.get("id"))
        if not isinstance(p.get("difficulty"), int) or p.get("difficulty", 0) <= 0:
            errors.append(f"{label} difficulty 不是正整数")
        if p.get("chapter") not in chapter_map:
            errors.append(f"{label} chapter 无效：{p.get('chapter')}")
        allowed = set()
        for cid in p.get("chapters") or []:
            if cid not in chapter_map:
                errors.append(f"{label} chapters 含未知章节：{cid}")
            else:
                allowed.update(chapter_map[cid].get("syntax", []))
        for syn in p.get("syntax") or []:
            if syn not in allowed:
                errors.append(f"{label} 语法标签「{syn}」不在其章节清单中")
        samples = p.get("samples") or []
        if not isinstance(samples, list) or not samples:
            errors.append(f"{label} 没有样例")
        else:
            for i, s in enumerate(samples, 1):
                if not isinstance(s, dict) or "input" not in s or "output" not in s:
                    errors.append(f"{label} 样例 {i} 缺 input/output")
                elif not str(s.get("output", "")).strip():
                    errors.append(f"{label} 样例 {i} 输出为空")
        if not isinstance(p.get("topics"), list) or not p.get("topics"):
            errors.append(f"{label} 缺 topics 列表")
        if not problem_hints(p):
            errors.append(f"{label} 缺提示")

    term_required = ("term", "definition", "why", "syntax", "example", "pitfalls", "related")
    seen_terms = set()
    for idx, t in enumerate(terms if isinstance(terms, list) else [], 1):
        if not isinstance(t, dict):
            errors.append(f"术语表第 {idx} 项不是对象")
            continue
        label = t.get("term") or f"术语第{idx}条"
        missing = [k for k in term_required if not t.get(k)]
        if missing:
            errors.append(f"术语「{label}」缺字段：{'、'.join(missing)}")
        if label in seen_terms:
            errors.append(f"术语重复：{label}")
        seen_terms.add(label)
        if t.get("chapter") and t["chapter"] not in chapter_map:
            errors.append(f"术语「{label}」章节无效：{t['chapter']}")
    return errors


def cmd_selftest(args, data_dir):
    ok = True
    bank = chapters = terms = None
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

    if bank is not None and chapters is not None and terms is not None:
        errors = validate_data(bank, chapters, terms)
        if errors:
            print(f"[FAIL] 数据校验发现 {len(errors)} 个问题：")
            for err in errors[:12]:
                print(f"       - {err}")
            ok = False
        else:
            print("[OK] 数据校验：题目字段/章节引用/语法标签/样例/提示/术语表全部通过")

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
    p.add_argument("--progress", default=None,
                   help="已学知识点，逗号分隔且按字面意思生效，如：变量,分支；累计进度写 学到数组 / 学到第10章 / ch10")
    p.add_argument("--wrong", action="store_true", help="从历史记录中取出最近仍未通过的错题重新组卷")
    p.add_argument("--source", choices=["auto", "nowcoder", "local"], default="auto")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_practice)

    p = sub.add_parser("judge", help="编译并逐样例判题")
    p.add_argument("--set", required=True)
    p.add_argument("--problem", default=None)
    p.add_argument("--code", default=None)
    p.add_argument("--all", action="store_true", help="批量判题：遍历套题里已写好的作答文件，未作答的跳过")
    p.add_argument("--timeout", type=int, default=5)
    p.add_argument("--sanitize", action="store_true", help="编译时启用 AddressSanitizer/UBSan（需编译器支持）")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_judge)

    p = sub.add_parser("run", help="运行一段 C 代码")
    p.add_argument("--code", required=True)
    p.add_argument("--input", default="")
    p.add_argument("--timeout", type=int, default=5)
    p.add_argument("--sanitize", action="store_true", help="编译时启用 AddressSanitizer/UBSan（需编译器支持）")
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

    p = sub.add_parser("hint", help="查看逐级提示（默认先给第 1 级）")
    p.add_argument("--set", default=None)
    p.add_argument("--problem", required=True)
    p.add_argument("--level", type=int, default=None)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_hint)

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
