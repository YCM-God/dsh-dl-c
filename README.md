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

发布后，别人在 **插件 → 添加插件** 里输入 `dsh-dl-c` 即可。也可以用 `npm pack` 产出的 `dsh-dl-c-1.0.0.tgz`，按方式二选文件所在目录安装。

### 方式四：仍然手动放技能目录（不需要插件）

把 `assets/` 里的内容整个复制成 `~/.dsh/skills/dsh-dl-c/`（`SKILL.md` 必须在该目录第一层），重开会话即可。这是旧办法，和插件版互不影响。

## 使用

触发方式与普通 skill 完全一致：

- 「帮我讲这道 C 题」「解释一下指针」「第 10 章练习」「看看这段代码哪里错了」
- 开始任何 C 学习任务前，先介绍小登 / 中登 / 老登三档差异，由你选择后再组卷
- 判题、总结的数据默认写到当前工作区的 `./.c-tutor/`，可用 `--data-dir` 改

## 运行要求

| 依赖 | 说明 |
|---|---|
| Python 3.8+ | `scripts/c_tutor.py` 只用标准库 |
| gcc 或 clang | 判题编译用；Windows 推荐 MSYS2 / MinGW |
| 网络（可选） | 能访问 `https://ac.nowcoder.com`；失败自动回退 `data/local_bank.json` 离线题库 |
| python-docx（可选） | `summary --format docx` 用；缺失时退化为 Markdown |

## 已知限制

- 判题是本地精确输出比对（数字允许 1e-6 误差），没有隐藏测试；多解 / 特殊评测题会被跳过；
- 用户代码在本机编译运行，只设 5 秒超时，**不是安全沙箱**，不要运行不可信代码；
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
├── README.md
└── LICENSE
```

## 维护者：发布到 GitHub

本仓库按「插件包即仓库根目录」组织，推上去即可被 `github:YCM-God/dsh-dl-c` 安装：

```bash
git init -b main            # 仓库已初始化时可跳过
git add -A
git commit -m "feat: package dsh-dl-c skill as a DSH plugin bundle"
git remote add origin https://github.com/YCM-God/dsh-dl-c.git
git push -u origin main
```

如果远端已有旧内容（旧版是裸 skill 目录），二选一：

- 保留旧提交：在能访问 GitHub 的机器上 `git clone`，把本目录文件覆盖进去，`git commit && git push`；
- 直接替换：`git push --force -u origin main`（旧历史会丢失，但 `assets/` 仍保留技能全部文件）。

发布后自测：

```bash
# 在一个空目录里验证包能被 pnpm 拉取
pnpm add github:YCM-God/dsh-dl-c
```

## 许可证

MIT，见 [LICENSE](LICENSE)。本项目为个人学习工具，与牛客网无关联。
