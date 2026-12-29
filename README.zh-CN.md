# Autoresearch 中文使用说明

这是一个可以直接在 Codex 里用的 Skill。它将 [Karpathy 的多代理实验思路](https://github.com/karpathy/autoresearch/blob/2a70301/spawn.sh) 封装成独立启动器。每张 GPU 分配给一个代理，每个代理从相同的 Git 提交建立自己的分支、工作目录和 tmux 窗格。

## 安装

```bash
git clone https://github.com/limit-coding/codex-autoresearch-skill.git
cd codex-autoresearch-skill
dest="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$dest"
test ! -e "$dest/autoresearch" && cp -R skills/autoresearch "$dest/"
```

如果已有同名 Skill，上面的命令会保留旧版本。安装后，在包含已提交 `program.md` 的训练项目里打开新的 Codex 会话。也可以在对话中直接指定目标项目路径。

## 直接对 Codex 说

| 目的 | 示例 |
| --- | --- |
| 预览 | `$autoresearch 只预览 trial 组，GPU 0 用 Codex 研究优化器，GPU 1 用 Opus 研究学习率，限时 30 分钟。` |
| 启动 | `$autoresearch 在当前已分配的 0、1 号卡启动 trial 组，分别用 Codex 研究优化器和学习率，30 分钟后停止。` |
| 查看 | `$autoresearch 查看 trial 进度，区分正在训练、等待确认和已退出的代理。` |
| 汇总 | `$autoresearch 汇总 trial 的 results.tsv，列出各卡最好的有效提交，排除复制的基线和崩溃记录。` |
| 停止 | `$autoresearch 停止 trial 组，保留实验结果，检查有没有残留训练进程。` |

## 执行条件和边界

- Mac 或 Linux 上有 Git、Bash 和 Python 3.10+ 即可预览。实际运行需要获准使用的 NVIDIA GPU、`nvidia-smi`、近期版本的 tmux、已登录的代理 CLI、项目根目录的 `.venv` 和准备好的数据。仓库不附带模型、数据或账号。
- 代理读取已提交的 `program.md`。项目里的未提交改动不会进入实验。不同工作树共享 Git 对象、虚拟环境和系统账号，只在可信项目中运行。
- `--seconds 1800` 到时关闭这组 tmux 会话并保留全部目录。手动 `stop` 保留分支和有改动或额外文件的工作树。若会话已不存在，脚本不会再删除目录。计时器管不到已脱离会话的子进程，也不能限制模型账单。
- 结果汇总按每张卡分别统计。只从有效的 `keep` 行中选取较低的 `val_bpb`。复制的基线请标为 `baseline (copied)`。没有标注的旧成绩需要人工核实。
- SSH、存储目录、Slurm 分区和预约规则由使用者的运行环境提供。Skill 指导 Codex 按这些规则操作，启动器本身只在目标机器执行。详见[远程运行说明](skills/autoresearch/references/remote.md)。

[命令行示例与测试](README.md) · [MIT 许可证](LICENSE)
