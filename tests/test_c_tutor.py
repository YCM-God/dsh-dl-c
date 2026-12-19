# -*- coding: utf-8 -*-
"""dsh-dl-c 回归测试：只用 Python 标准库 unittest。

运行（插件仓库根目录）：
    python -m unittest discover -s tests -v
判题相关用例需要本机有 gcc/clang，否则自动跳过。
"""
import builtins
import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "assets" / "scripts" / "c_tutor.py"

_spec = importlib.util.spec_from_file_location("c_tutor_under_test", SCRIPT)
ct = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ct)

HAS_COMPILER = ct.shutil.which("gcc") or ct.shutil.which("clang") or ct.shutil.which("cc")
HAS_DOCX = importlib.util.find_spec("docx") is not None


def cli(args, data_dir, timeout=60):
    return subprocess.run(
        [sys.executable, str(SCRIPT)] + list(args) + ["--data-dir", str(data_dir)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def local_problem(pid):
    bank = ct.load_local_bank()
    return ct._local_copy(next(p for p in bank["problems"] if p["id"] == pid))


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="dlc-test-")
        self.data_dir = os.path.join(self._tmp.name, "data")
        ct.prepare_data_dir(self.data_dir)

    def tearDown(self):
        self._tmp.cleanup()


class ProgressTests(unittest.TestCase):
    def test_literal_topics_do_not_expand(self):
        self.assertEqual(ct.expand_progress(["变量", "函数"]), ["变量", "函数"])
        self.assertEqual(ct.expand_progress(["分支"]), ["分支"])

    def test_learn_until_topic(self):
        self.assertEqual(ct.expand_progress(["学到数组"]),
                         ["输入输出", "变量", "分支", "循环", "数组"])
        self.assertIn("排序", ct.expand_progress(["学到排序"]))
        self.assertNotIn("结构体", ct.expand_progress(["学到指针"]))

    def test_chapter_forms_expand_equally(self):
        forms = ["学到第10章", "第10章", "第十章", "ch10", "学到ch10", "第10章"]
        expected = ct.expand_progress([forms[0]])
        self.assertIn("数组", expected)
        self.assertIn("指针", expected)
        self.assertIn("函数", expected)
        self.assertNotIn("结构体", expected)
        for form in forms:
            self.assertEqual(ct.expand_progress([form]), expected, form)

    def test_unknown_topic_or_chapter_raises(self):
        with self.assertRaises(ct.TutorError):
            ct.expand_progress(["动态规划"])
        with self.assertRaises(ct.TutorError):
            ct.expand_progress(["第99章"])
        with self.assertRaises(ct.TutorError):
            ct.expand_progress(["ch01"])


class DataIntegrityTests(unittest.TestCase):
    def test_bundled_data_is_valid(self):
        bank = ct.load_local_bank()
        chapters = ct.load_chapters()["chapters"]
        terms = ct.load_glossary()["terms"]
        self.assertEqual(ct.validate_data(bank, chapters, terms), [])
        self.assertEqual(len(bank["problems"]), 25)
        self.assertEqual(len(chapters), 16)
        self.assertEqual(len(terms), 26)

    def test_local_001_hint_is_corrected(self):
        p = ct.load_local_bank()["problems"][0]
        self.assertNotIn("装不下", p["hint"])
        self.assertIn("long long", p["hint"])
        self.assertIn("2×10^9", p["hint"])

    def test_ch03_lists_printf_format(self):
        ch = next(c for c in ct.load_chapters()["chapters"] if c["id"] == "ch03")
        self.assertIn("printf格式", ch["syntax"])

    def test_validate_data_catches_broken_entries(self):
        bank = copy.deepcopy(ct.load_local_bank())
        chapters = ct.load_chapters()["chapters"]
        terms = ct.load_glossary()["terms"]
        bank["problems"][0]["syntax"] = ["不存在的语法"]
        bank["problems"][0].pop("hint")
        errors = ct.validate_data(bank, chapters, terms)
        self.assertTrue(any("不存在的语法" in e for e in errors))
        self.assertTrue(any("hint" in e for e in errors))

    def test_problem_hints_supports_list_and_legacy(self):
        self.assertEqual(ct.problem_hints({"hints": ["一级", "二级"]}), ["一级", "二级"])
        self.assertEqual(ct.problem_hints({"hint": "旧提示"}), ["旧提示"])
        self.assertEqual(ct.problem_hints({"hints": [], "hint": "回退"}), ["回退"])
        self.assertEqual(ct.problem_hints({}), [])


class ParserTests(unittest.TestCase):
    def test_parse_problem_html_fixture(self):
        html = """<html><head><title>小月的数组_牛客</title></head><body>
        <div class="subject-question">给定 a,b 求 a+b <img alt="a+b"/></div>
        <h2>输入描述</h2><div class="io"><pre>一行两个整数</pre></div>
        <h2>输出描述</h2><div class="io"><pre>输出它们的和</pre></div>
        <div class="question-oi"><pre>1 2</pre><pre>3</pre></div>
        <div>时间限制：C/C++ 1秒</div>
        </body></html>"""
        p = ct.parse_problem_html(html, "327571")
        self.assertEqual(p["id"], "327571")
        self.assertEqual(p["title"], "小月的数组")
        self.assertIn("求 a+b", p["statement"])
        self.assertIn("一行两个整数", p["input"])
        self.assertIn("输出它们的和", p["output"])
        self.assertEqual(p["samples"][0]["input"], "1 2")
        self.assertEqual(p["samples"][0]["output"], "3")
        self.assertIn("C/C++ 1秒", p["limits"]["time"])

    def test_parse_list_html_fixture(self):
        html = """<table><tr data-problemId="327571">
        <td class="title-cell"><a class="title" href="/acm/problem/327571">小月的数组</a></td>
        <td><a class="tag-label">语言题</a></td><td>300</td><td>1,234</td>
        </tr></table>"""
        rows = ct.parse_list_html(html)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["id"], "327571")
        self.assertEqual(row["title"], "小月的数组")
        self.assertEqual(row["tags"], ["语言题"])
        self.assertEqual(row["rating"], 300)
        self.assertEqual(row["passes"], 1234)
        self.assertEqual(row["url"], "https://ac.nowcoder.com/acm/problem/327571")

    def test_outputs_match_numeric_tolerance(self):
        self.assertTrue(ct.outputs_match("3.1415926\n", "3.1415927"))
        self.assertTrue(ct.outputs_match("1.0000000", "1"))
        self.assertTrue(ct.outputs_match("1 2\r\n", "1 2\n\n"))
        self.assertFalse(ct.outputs_match("1 2", "1 3"))
        self.assertFalse(ct.outputs_match("yes", "no"))
        self.assertFalse(ct.outputs_match("1\n2", "1 2"))


class PlacementTests(TempDirCase):
    def test_same_second_ids_do_not_collide(self):
        with mock.patch.object(ct, "stamp", return_value="20261219-114050"):
            s1 = ct.finalize_set("中登", None, [local_problem("local-001")], [], self.data_dir)
            s2 = ct.finalize_set("小登", None, [local_problem("local-002")], [], self.data_dir)
        self.assertEqual(s1["id"], "20261219-114050")
        self.assertEqual(s2["id"], "20261219-114050-2")
        names = sorted(n for n in os.listdir(os.path.join(self.data_dir, "runs")) if n.endswith(".json"))
        self.assertEqual(names, ["20261219-114050-2.json", "20261219-114050.json"])
        session = ct.load_session(self.data_dir)
        self.assertEqual(session["sets"], [s1["id"], s2["id"]])
        self.assertEqual(ct.load_set(s1["id"], self.data_dir)["problems"][0]["id"], "local-001")

    def test_invalid_set_id_rejected(self):
        with self.assertRaises(ct.TutorError):
            ct.load_set("../evil", self.data_dir)
        with self.assertRaises(ct.TutorError):
            ct.save_set({"id": "a/b"}, self.data_dir)

    def test_fresh_session_mode_is_unselected(self):
        session = ct.load_session(self.data_dir)
        self.assertIsNone(session["mode"])
        rc = ct.cmd_state(SimpleNamespace(), self.data_dir)
        self.assertEqual(rc, 0)

    def test_make_set_requires_mode(self):
        with self.assertRaises(ct.TutorError):
            ct.make_set(None, None, 6, self.data_dir, source="local")

    def test_pick_local_marks_fallback_truthfully(self):
        bank = ct.load_local_bank()
        picked = ct.pick_local("动态规划", 1900, set(), bank)
        self.assertIsNotNone(picked)
        self.assertFalse(picked["_pick"]["matched"])
        self.assertTrue(picked["_pick"]["fallback"])
        self.assertEqual(picked["_pick"]["requested"], "动态规划")
        picked2 = ct.pick_local("排序", 1900, set(), bank)
        self.assertTrue(picked2["_pick"]["matched"])

    def test_old_topic_notes_match_real_problems(self):
        set_obj = ct.make_set("老登", None, 6, self.data_dir, source="local")
        notes = "\n".join(set_obj["notes"])
        self.assertIn("本地题库没有匹配「二分」", notes)
        self.assertIn("改用《", notes)
        self.assertNotIn("第 3 题使用本地题库（二分）", notes)
        for p in set_obj["problems"]:
            self.assertFalse(any(k.startswith("_") for k in p))
            self.assertTrue(p["answer_path"].startswith(os.path.join(self.data_dir, "runs")))

    def test_progress_filters_advanced_topics_and_notes_are_honest(self):
        progress = ct.expand_progress(["变量", "分支"])
        set_obj = ct.make_set("小登", None, 6, self.data_dir, source="local", progress=progress)
        ids = [p["id"] for p in set_obj["problems"]]
        self.assertTrue(set(ids) <= {"local-001", "local-002", "local-011", "local-012", "local-013", "local-014"})
        for p in set_obj["problems"]:
            topics = set(p.get("topics", []))
            self.assertFalse(topics & {"宏", "预处理", "位运算", "二进制", "文件", "内存", "指针", "数组", "循环", "字符串", "函数"})
        # “使用本地题库（X）” 的 X 必须真的出现在该题内容里
        for note in set_obj["notes"]:
            if note.startswith("第 ") and "使用本地题库（" in note:
                idx = int(note.split("第 ")[1].split(" 题")[0])
                topic = note.split("使用本地题库（")[1].split("）")[0]
                p = set_obj["problems"][idx - 1]
                hay = " ".join([p["title"], p["statement"], " ".join(p.get("topics", []))])
                self.assertIn(topic, hay, note)

    def test_progress_blocks_advanced_pick(self):
        bank = ct.load_local_bank()
        progress = ct.expand_progress(["变量", "分支"])  # 只学到变量、分支
        picked = ct.pick_local("宏", 1900, set(), bank, progress)
        self.assertNotEqual(picked["id"], "local-023")
        self.assertFalse(set(picked.get("topics", [])) & {"宏", "预处理"})

    def test_chapter_small_mode_cap_note_and_coverage(self):
        ch = ct.resolve_chapter("第17章")
        problems, coverage, missing, notes = ct.build_chapter_problems(
            ch, "小登", 6, self.data_dir, False, "local", "easy")
        self.assertEqual(missing, [])
        self.assertTrue(any("建议难度上限" in n for n in notes))
        self.assertIn("local-024", [p["id"] for p in problems])
        ch3 = ct.resolve_chapter("第3章")
        problems3, coverage3, missing3, notes3 = ct.build_chapter_problems(
            ch3, "中登", 6, self.data_dir, False, "local", "easy")
        self.assertEqual(missing3, [])
        self.assertIn("printf格式", coverage3)


@unittest.skipUnless(HAS_COMPILER, "需要本机 gcc/clang")
class JudgeTests(TempDirCase):
    def make_set(self, pids=("local-001", "local-003"), mode="中登"):
        problems = [local_problem(pid) for pid in pids]
        return ct.finalize_set(mode, None, problems, [], self.data_dir)

    def test_judge_pass_with_warning_records_and_cleans_tmp(self):
        set_obj = self.make_set(("local-001",))
        problem = set_obj["problems"][0]
        code = write(Path(self.data_dir) / "ok.c",
                     '#include <stdio.h>\nint main(void){int unused=1;long long a,b;if(scanf("%lld%lld",&a,&b)==2)printf("%lld\\n",a+b);return 0;}\n')
        results, passed, warnings = ct.judge(set_obj, problem, str(code), self.data_dir)
        self.assertTrue(passed)
        self.assertTrue(all(r["passed"] for r in results))
        self.assertIn("unused", warnings)
        saved = ct.load_set(set_obj["id"], self.data_dir)
        self.assertEqual(saved["problems"][0]["last_result"], "pass")
        self.assertEqual(os.listdir(os.path.join(self.data_dir, "tmp")), [])

    def test_judge_fail_stores_expected_and_actual(self):
        set_obj = self.make_set(("local-001",))
        problem = set_obj["problems"][0]
        code = write(Path(self.data_dir) / "wrong.c",
                     '#include <stdio.h>\nint main(void){int a,b;if(scanf("%d%d",&a,&b)==2)printf("0\\n");return 0;}\n')
        results, passed, _ = ct.judge(set_obj, problem, str(code), self.data_dir)
        self.assertFalse(passed)
        self.assertTrue(results[0]["passed"] is False)
        saved = ct.load_set(set_obj["id"], self.data_dir)
        p = saved["problems"][0]
        self.assertEqual(p["last_result"], "fail")
        self.assertEqual(p["attempts"][-1]["failed_samples"], [1, 2])
        f = p["attempts"][-1]["failures"][0]
        self.assertEqual(f["expected"], "3")
        self.assertEqual(f["actual"].strip(), "0")
        self.assertEqual(os.listdir(os.path.join(self.data_dir, "tmp")), [])

    def test_judge_compile_error_json(self):
        set_obj = self.make_set(("local-001",))
        bad = write(Path(self.data_dir) / "bad.c", "int main(void){ oops }\n")
        proc = cli(["judge", "--set", set_obj["id"], "--problem", "local-001",
                    "--code", str(bad), "--json"], self.data_dir)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertIn("编译失败", payload["error"])
        saved = ct.load_set(set_obj["id"], self.data_dir)
        self.assertEqual(saved["problems"][0]["last_result"], "compile_error")
        self.assertEqual(os.listdir(os.path.join(self.data_dir, "tmp")), [])

    def test_judge_all_cli_skips_unanswered(self):
        set_obj = self.make_set(("local-001", "local-003"))
        ap1 = set_obj["problems"][0]["answer_path"]
        write(ap1, '#include <stdio.h>\nint main(void){long long a,b;if(scanf("%lld%lld",&a,&b)==2)printf("%lld\\n",a+b);return 0;}\n')
        proc = cli(["judge", "--set", set_obj["id"], "--all", "--json"], self.data_dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["attempted"], 1)
        self.assertEqual(payload["total"], 2)
        self.assertEqual([x["status"] for x in payload["results"]], ["passed", "not_attempted"])
        self.assertEqual(os.listdir(os.path.join(self.data_dir, "tmp")), [])

    def test_judge_all_cli_reports_failure(self):
        set_obj = self.make_set(("local-001",))
        write(set_obj["problems"][0]["answer_path"], '#include <stdio.h>\nint main(void){printf("0\\n");return 0;}\n')
        proc = cli(["judge", "--set", set_obj["id"], "--all", "--json"], self.data_dir)
        self.assertEqual(proc.returncode, 1)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["results"][0]["status"], "failed")

    def test_run_exit_codes_and_cleanup(self):
        good = write(Path(self.data_dir) / "good.c", '#include <stdio.h>\nint main(void){printf("ok\\n");return 0;}\n')
        crash = write(Path(self.data_dir) / "crash.c", "int main(void){return 3;}\n")
        spin = write(Path(self.data_dir) / "spin.c", "int main(void){for(;;);}\n")
        bad = write(Path(self.data_dir) / "bad.c", "int main(void){ oops }\n")
        self.assertEqual(cli(["run", "--code", str(good)], self.data_dir).returncode, 0)
        r = cli(["run", "--code", str(crash)], self.data_dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("退出码：3", r.stdout)
        r = cli(["run", "--code", str(spin), "--timeout", "1"], self.data_dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("timeout", r.stdout)
        r = cli(["run", "--code", str(bad)], self.data_dir)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(os.listdir(os.path.join(self.data_dir, "tmp")), [])

    def test_sanitize_either_runs_or_gives_clear_hint(self):
        src = write(Path(self.data_dir) / "san.c",
                    '#include <stdio.h>\nint main(void){int a[3]={1,2,3};printf("%d\\n",a[1]);return 0;}\n')
        try:
            exe, _ = ct.compile_c(str(src), self.data_dir, sanitize=True)
        except ct.TutorError as exc:
            self.assertIn("--sanitize", str(exc))
        else:
            self.assertTrue(os.path.exists(exe))


class WrongAndSummaryTests(TempDirCase):
    def test_wrong_review_takes_latest_failed_and_pass_removes(self):
        set_obj = ct.finalize_set("中登", None, [local_problem("local-001"), local_problem("local-002")], [], self.data_dir)
        p1, p2 = set_obj["problems"]
        ct.record_attempt(set_obj, p1, "fail", [1], "", self.data_dir, failures=[{"index": 1, "expected": "3", "actual": "0"}])
        ct.record_attempt(set_obj, p1, "pass", [], "", self.data_dir)
        ct.record_attempt(set_obj, p2, "compile_error", None, "编译失败：测试", self.data_dir)
        wrong = ct.collect_wrong_problems(self.data_dir)
        self.assertEqual([w["problem"]["id"] for w in wrong], ["local-002"])
        ws = ct.make_wrong_set("小登", 6, self.data_dir)
        self.assertTrue(ws["wrong_review"])
        self.assertEqual([p["id"] for p in ws["problems"]], ["local-002"])
        self.assertEqual(ws["problems"][0]["role"], "错题重练")
        ct.record_attempt(ws, ws["problems"][0], "pass", [], "", self.data_dir)
        self.assertEqual(ct.collect_wrong_problems(self.data_dir), [])
        with self.assertRaises(ct.TutorError):
            ct.make_wrong_set("小登", 6, self.data_dir)

    def test_wrong_review_respects_count(self):
        set_obj = ct.finalize_set("中登", None, [local_problem("local-001"), local_problem("local-002")], [], self.data_dir)
        for p in set_obj["problems"]:
            ct.record_attempt(set_obj, p, "fail", [1], "", self.data_dir)
        ws = ct.make_wrong_set("中登", 1, self.data_dir)
        self.assertEqual(len(ws["problems"]), 1)
        self.assertTrue(any("还有 1 道错题未纳入本次" in n for n in ws["notes"]))

    def test_weak_points_and_summary_failure_details(self):
        set_obj = ct.finalize_set("中登", None, [local_problem("local-001")], [], self.data_dir)
        p = set_obj["problems"][0]
        failure = {"index": 1, "input": "1 2", "expected": "3", "actual": "0", "stderr": "", "status": "ok", "returncode": 0}
        ct.record_attempt(set_obj, p, "fail", [1], "", self.data_dir, failures=[failure])
        stats = ct.collect_weak_points(self.data_dir)
        row = next(r for r in stats if r["topic"] == "输入输出")
        self.assertEqual((row["attempts"], row["failed"]), (1, 1))
        self.assertEqual(row["rate"], 1.0)
        saved = ct.load_set(set_obj["id"], self.data_dir)
        md = ct.build_summary(saved, weak_stats=stats)
        self.assertIn("跨套题薄弱点", md)
        self.assertIn("失败率", md)
        self.assertIn("期望 `3`", md)
        self.assertIn("实际 `0`", md)
        self.assertIn("最近一次首个失败样例 1", md)
        ct.record_attempt(saved, saved["problems"][0], "pass", [], "", self.data_dir)
        stats2 = ct.collect_weak_points(self.data_dir)
        row2 = next(r for r in stats2 if r["topic"] == "输入输出")
        self.assertEqual((row2["attempts"], row2["failed"]), (2, 1))
        self.assertEqual(row2["rate"], 0.5)

    def test_summary_docx_missing_dependency_returns_zero(self):
        set_obj = ct.finalize_set("中登", None, [local_problem("local-001")], [], self.data_dir)
        args = SimpleNamespace(set=set_obj["id"], format="docx")
        with mock.patch.dict(sys.modules, {"docx": None}):
            rc = ct.cmd_summary(args, self.data_dir)
        self.assertEqual(rc, 0)
        md = Path(self.data_dir) / "summaries" / f"C学习总结-{set_obj['id']}.md"
        self.assertTrue(md.exists())

    @unittest.skipUnless(HAS_DOCX, "需要 python-docx")
    def test_summary_docx_styles_and_tables(self):
        from docx import Document
        set_obj = ct.finalize_set("中登", None, [local_problem("local-001")], [], self.data_dir)
        p = set_obj["problems"][0]
        failure = {"index": 1, "input": "1 2", "expected": "3", "actual": "0"}
        ct.record_attempt(set_obj, p, "fail", [1], "", self.data_dir, failures=[failure])
        proc = cli(["summary", "--set", set_obj["id"], "--format", "docx"], self.data_dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        path = Path(self.data_dir) / "summaries" / f"C学习总结-{set_obj['id']}.docx"
        self.assertTrue(path.exists())
        doc = Document(str(path))
        headings = [x.text for x in doc.paragraphs if x.style.name.startswith("Heading")]
        self.assertTrue(any("跨套题薄弱点" in h for h in headings))
        self.assertGreaterEqual(len(doc.tables), 2)  # 题目明细、跨套题薄弱点
        all_runs = [r for x in doc.paragraphs for r in x.runs]
        self.assertTrue(any(r.bold for r in all_runs))
        self.assertTrue(any(r.font.name == "Consolas" for r in all_runs))
        self.assertTrue(any(x.style.name == "List Bullet" for x in doc.paragraphs))


class HintTests(TempDirCase):
    def test_hint_cli_json_highest_available(self):
        proc = cli(["hint", "--problem", "local-001", "--level", "2", "--json"], self.data_dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["level_requested"], 2)
        self.assertEqual(data["level_returned"], 1)
        self.assertEqual(data["total_levels"], 1)
        self.assertIn("暂无第 2 级", data["note"])
        self.assertIn("long long", data["hint"])

    def test_hint_with_set(self):
        set_obj = ct.finalize_set("中登", None, [local_problem("local-002")], [], self.data_dir)
        proc = cli(["hint", "--set", set_obj["id"], "--problem", "local-002", "--json"], self.data_dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["level_returned"], 1)
        self.assertIn("-1", data["hint"])

    def test_hint_level_validation(self):
        proc = cli(["hint", "--problem", "local-001", "--level", "0"], self.data_dir)
        self.assertEqual(proc.returncode, 2)

    def test_future_three_level_hints(self):
        p = {"hints": ["思路提示", "数据结构提示", "边界提示"], "hint": "旧提示"}
        self.assertEqual(ct.problem_hints(p), ["思路提示", "数据结构提示", "边界提示"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
