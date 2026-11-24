# Dsh-DL-C — C 语言学习 skill

一个给 C 语言初学者用的 skill：按“小登 / 中登 / 老登”三种模式讲题，配套脚本负责**牛客搜题、组卷、本地判题、记录、生成总结**。

> 非官方工具，与牛客网（NowCoder）无任何关联。

## 目录结构

```
dsh-dl-c/
├── SKILL.md              # skill 主文件（触发词、模式、流程）
├── README.md             # 本文件
├── LICENSE               # MIT
├── .gitignore
├── scripts/
│   └── c_tutor.py        # 配套脚本（Python 标准库）
└── data/
    └── local_bank.json   # 离线题库（10 道基础题）
```

## 安装

把整个 `dsh-dl-c` 文件夹放进本机 skills 目录：

```
C:\Users\<你的用户名>\.dsh\skills\dsh-dl-c\
```

装好后新开一个会话，在 C 语言相关提问时就会触发。

## 依赖

- Python 3.8+（只用标准库）
- gcc 或 clang（判题用；Windows 推荐 MSYS2 / MinGW）
- 可选：`python-docx`（`summary --format docx` 用）
- 联网：能访问 `https://ac.nowcoder.com`；失败会自动回退本地题库

## 快速开始

在任意工作目录（脚本把数据写到 `./.c-tutor/`）：

```bash
# 自检
python <skill目录>/scripts/c_tutor.py selftest --online

# 搜题
python <skill目录>/scripts/c_tutor.py search 数组 --limit 10

# 出题（小登：按进度过滤，避免超纲）
python <skill目录>/scripts/c_tutor.py practice --mode 小登 --progress 变量,分支,循环,数组

# 出题（中登 / 老登：默认走牛客）
python <skill目录>/scripts/c_tutor.py practice --mode 中登 --topic 排序

# 判题
python <skill目录>/scripts/c_tutor.py judge --set 20260101-120000 --problem 319811 --code ./answer.c

# 总结（DOCX；没有 python-docx 时自动退化为 Markdown）
python <skill目录>/scripts/c_tutor.py summary --set 20260101-120000 --format docx
```

`--data-dir` 可以写在子命令前或后，默认 `.c-tutor`。

## 常用参数

| 参数 | 说明 |
|---|---|
| `--data-dir` | 数据目录，默认 `./.c-tutor` |
| `--source auto\|nowcoder\|local` | 题目来源，默认 auto（先牛客，失败回退本地） |
| `--progress` | 小登模式已学知识点，逗号分隔；按课程顺序展开 |
| `--topic` | 指定练习重点，如 `数组`、`字符串` |
| `--json` | 输出 JSON，便于程序读取 |
| `--refresh` | 跳过缓存重新抓取 |

## 输出位置

```
.c-tutor/
├── cache/         # 牛客页面缓存
├── runs/          # 套题 JSON、作答文件
├── summaries/     # 学习总结
└── session.json   # 会话状态
```

## 已知限制

- 牛客有反爬/限流；脚本带 1.2 秒限速、缓存和 3 次重试，仍可能失败，此时用 `--source local`。
- 题面里的公式是图片，脚本取 `alt` 文本，复杂公式可能不完整；以样例为准。
- 特殊评测（多解）题目会被自动跳过，因为本地只做精确输出比对。
- 判题按样例精确匹配（数字允许 1e-6 误差），没有隐藏测试。
- 用户代码在本地运行，脚本只设 5 秒超时，**不是安全沙箱**。
- 页面结构变化可能导致解析失效；脚本内置本地题库作为兜底。

## 免责声明

- 本项目是非官方工具，与牛客网无关联，不代表其立场。
- 脚本只在运行时读取牛客公开题目页，不内置题面、题解；请遵守牛客用户协议与 robots 规则，不要用于批量采集。
- 题目与题解版权归牛客及原作者所有；仓库不附带抓取内容。
- 判题会在本地编译并运行用户代码，没有沙箱，请勿运行不可信代码。
- 仅用于学习。考试、测评、竞赛场景请只用思路提示，不要直接抄答案。

## 许可证

[MIT](LICENSE)
