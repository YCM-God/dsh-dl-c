# dsh-dl-c 插件包 · C 语言学习陪练

把 [dsh-dl-c](https://github.com/YCM-God/dsh-dl-c) 这个 C 语言学习 skill 打包成 DeepSeek Harness 插件（bundle）。装上后 **插件** 面板里会多一行「C 语言学习陪练」，会话中照常按触发词使用，不用再手动往 `~/.dsh/skills/` 里拷文件夹。

本仓库根目录就是插件包；技能本体在 `assets/`（`SKILL.md`、`scripts/c_tutor.py`、`data/*.json`）。

## 安装

### 方式一：在 DSH 里按 GitHub 地址安装（推荐）

打开 **插件 → 添加插件**，输入：

```
github:YCM-God/dsh-dl-c
```

也可以填完整仓库地址 `https://github.com/YCM-God/dsh-dl-c`。DSH 会用 pnpm 从 GitHub 拉取并安装本包，随后在组合里插入一行 `dsh-dl-c`。

> 需要能访问 GitHub。国内网络打不开时，用下面方式二（先用镜像下载 ZIP）。

### 方式二：本地目录

1. 下载本仓库（GitHub 打不开就用镜像）：
   - 镜像 ZIP：`https://gh-proxy.com/https://github.com/YCM-God/dsh-dl-c/archive/refs/heads/main.zip`
   - 或 `https://ghfast.top/https://github.com/YCM-God/dsh-dl-c/archive/refs/heads/main.zip`
2. 解压，得到 `dsh-dl-c-main/`（里面有 `package.json`）。
3. **插件 → 添加插件**，选择这个目录。
4. 确认插件行「C 语言学习陪练」已启用，新开会话即可。

### 方式三：npm / tarball

```bash
# 发布者执行一次，包名 dsh-dl-c 目前未被占用
npm publish
```

发布后，别人在 **插件 → 添加插件** 里输入 `dsh-dl-c` 即可。也可以用 `npm pack` 产出的 `dsh-dl-c-1.1.0.tgz`，按方式二选文件所在目录安装。

### 方式四：仍然手动放技能目录（不需要插件）

把 `assets/` 里的内容整个复制成 `~/.dsh/skills/dsh-dl-c/`（`SKILL.md` 必须在该目录第一层），重开会话即可。这是旧办法，和插件版互不影响。

## 使用

触发方式与普通 skill 完全一致：

- 「帮我讲这道 C 题」「解释一下指针」「第 10 章练习」「看看这段代码哪里错了」
- 首次使用先介绍小登 / 中登 / 老登三档差异，由你选择后再组卷；选择会记录在会话里，后续沿用，说“换模式”即切换
- 判题、总结的数据默认写到当前工作区的 `./.c-tutor/`，可用 `--data-dir` 改
- 支持按章节 / 按进度组卷、错题重练（`practice --wrong`）、逐级提示（`hint`）、批量判题（`judge --all`）、跨套题薄弱点总结

## v1.1 更新

- **修复**：同一秒组卷 ID 冲突导致互相覆盖；判题/运行残留临时目录；默认模式与“不要默认”冲突；文档权限边界自相矛盾；local-001 关于 `int` 范围的错误提示；ch03 章节语法清单缺 `printf格式` 导致数据校验不通过。
- **组卷诚实化**：本地题库没有匹配主题时，notes 明确写“本地题库没有匹配「X」，改用《…》替代”，不再把分支题说成循环题；三种模式的小登进度按字面筛选，进阶标签保守拦截。
- **判题增强**：展示编译警告；失败记录保存首个失败样例的输入/期望/实际；`judge --json` 编译错误也输出结构化 JSON；`run` 对非零退出/超时返回 1；可选 `--sanitize`（ASan/UBSan，需编译器运行库）。
- **进度**：`--progress 变量,分支` 按字面生效；累计写 `学到数组` / `学到第10章` / `ch10`；未知项报错并列出可选值。
- **新命令**：`hint`（兼容单条 `hint` 与 `hints` 数组）、`practice --wrong` 错题重练、`judge --all` 批量判题、`state` 显示模式/进度/完成百分比。
- **总结**：失败样例期望/实际、跨套题薄弱点（尝试/失败/失败率）；DOCX 带标题层级、粗体、行内代码、表格、列表；缺 python-docx 时退化 Markdown 并返回 0。
- **自检**：`selftest` 新增数据校验（题目字段、章节引用、语法标签、样例、提示、术语表）；仓库新增 `unittest` 回归测试。

## 运行要求

| 依赖 | 说明 |
|---|---|
| Python 3.8+ | `scripts/c_tutor.py` 只用标准库 |
| gcc 或 clang | 判题编译用；Windows 推荐 MSYS2 / MinGW（其 UCRT64 版可能无 libasan，不要加 `--sanitize`） |
| 网络（可选） | 能访问 `https://ac.nowcoder.com`；失败自动回退 `data/local_bank.json` 离线题库 |
| python-docx（可选） | `summary --format docx` 用；缺失时退化为 Markdown |

## 已知限制

- 判题是本地精确输出比对（数字允许 1e-6 误差），仍**没有隐藏测试**（计划下一批补）；多解 / 特殊评测题会被跳过；
- 本地题库仍是 25 题、术语表 26 条；逐级提示命令已就绪，但当前每题只有 1 级提示，`--level 2/3` 会说明暂无并给出最高级；
- 用户代码在本机编译运行，只设 5 秒超时，**不是安全沙箱**，不要运行不可信代码；
- `--sanitize` 需要编译器自带 ASan/UBSan 运行库，不支持时编译失败并给出提示，去掉即可；
- 牛客有反爬 / 限流，抓取可能失败，脚本会回退本地题库；
- 页面结构变化可能导致解析失效，属预期兜底范围。

## 和手动安装版的关系

如果本机 `~/.dsh/skills/dsh-dl-c/` 已有同名技能，两者并存时**以用户目录那份为准**（插件提供的技能排名 600，用户目录 400，数字小的优先），方便本地改动优先。想只用插件版本，删掉该目录即可。反过来说：插件版装好后若发现技能基目录仍指向 `~/.dsh/skills/dsh-dl-c`，就是这层优先级在起作用。

## 目录结构

```
.
├── package.json          # 包清单，声明 dsh.bundle.patch
├── cordis.patch.yml      # 插入插件行 id: dsh-dl-c
├── index.js              # 读取 assets/SKILL.md，注册技能提供者
├── icon.svg              # 插件图标（36×36）
├── locale/{en,zh}.json   # 插件标题与说明
├── assets/               # 技能本体（原样随包分发）
│   ├── SKILL.md
│   ├── scripts/c_tutor.py
│   └── data/*.json
├── tests/                # unittest 回归测试（不随 npm 包发布）
├── README.md
└── LICENSE
```

## 维护者：更新仓库

仓库从提交 `b6d3ba6` 起就是插件包布局，之后的改动直接提交推送即可：

```bash
git add -A
git commit -m "docs: ..."
git push
```

改造前的裸 skill 内容保留在历史里（`git show 038b27d:SKILL.md` 可查看），需要时也能取回。

发布后自测：

```bash
# 在一个空目录里验证包能被 pnpm 拉取
pnpm add github:YCM-God/dsh-dl-c
```

回归测试（仓库根目录，只需 Python 标准库；判题用例需要本机有 gcc/clang）：

```bash
python -m unittest discover -s tests -v
```

## 许可证

MIT，见 [LICENSE](LICENSE)。本项目为个人学习工具，与牛客网无关联。
