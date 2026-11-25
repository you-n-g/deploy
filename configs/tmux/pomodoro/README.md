# Pomodoro

tmux 加载 [pomodoro.conf](pomodoro.conf) 后会自动启动后台计时服务。每个 tmux server 运行一个服务，关闭面板或断开客户端时照常计时。

`prefix + Ctrl+S` 打开系统设置，按 `p` 进入 Pomodoro Dashboard。面板有 **计时**、**设置** 和 **统计** 三个页签，按 `3` 打开统计，按 `q` 或 `Esc` 关闭。

| 按键 | 行为 |
| --- | --- |
| `f` | 开始专注 |
| `b` | 开始休息 |
| `p` | 暂停或继续 |
| `x` | 取消计时 |
| `r` | 重试写入待保存的番茄钟记录 |

计时页显示当前阶段、精确到秒的倒计时和提交数。倒计时固定在 tmux 第一行状态栏的最右端，例如 `🌒16:30💬2`，表示剩余 16 分 30 秒，本轮提交了 2 条 prompt。自动休息时显示上一轮专注的最终提交数。专注期间月相由新月变为满月，休息期间按 🌕 → 🌖 → 🌗 → 🌘 → 🌑 变化。空闲时隐藏。

统计页显示本轮提交数、今日完成轮数和已记录的提交总数，表格列出每轮专注的开始、结束、时长和提交数。完成专注后，提交数以 `(prompts:: 2)` 写入同一条 Daily note 记录。缺少该字段的历史记录显示「—」。

专注和休息结束时，当前 tmux 客户端会在右下角显示 5 秒的浮窗。输入仍进入原 pane。tmux 3.8 起，浮窗也能显示在 zoom 窗口上方，期间继续保持 zoom。

每次专注或休息计时结束后，在 LiveSync 库的 `Logging/Daily/YYYY-MM-DD.md` 末尾追加一条记录。自动休息和手动开始的休息都记为 `🥤 (pomodoro::BREAK)`。日期取计时结束时间，以北京时间凌晨 3 点为日界线。当日日记还没有文件时自动创建。记录包含时长、开始和结束时间，沿用 Obsidian Pomodoro Timer 的 Dataview 字段格式。暂停的时间不计入时长，提前取消的计时不写入。状态栏最右端显示 `⚠` 时，可以在计时页查看写入错误并重试。[Obsidian Pomodoro Timer](https://community.obsidian.md/plugins/pomodoro-timer#log)

设置页可以修改专注和休息时长、两个自动开始开关、Daily note 路径和时区。默认专注结束后自动休息。如果这轮专注期间在同一个 tmux server 的 TMA pane 里亲自提交过至少一条 AI prompt，休息结束并写入记录后会自动开始下一轮专注。

每轮专注单独判断。没有提交时，休息结束后回到空闲，浮窗会提示循环已停止。暂停和休息期间的提交不计入专注。番茄钟与个人 Dashboard 的 Prompts 页共用 [prompt_text.py](../script/prompt_text.py) 的规则，过滤 Agent 消息、自动提交和单独的「继续」「停」等控制回复。手动开始的休息结束后回到空闲。按 `x` 可以随时停止，关闭「自动开始下一轮专注」也可以让当前休息结束后回到空闲。

面板的设置保存在当前 tmux server。要在重启后继续使用，可以在 `~/.tmux.conf` 的项目配置加载语句后设置默认值。笔记路径支持 `strftime` 日期格式，目标父目录须已存在。

```tmux
set -g @pomodoro-focus-seconds 1500
set -g @pomodoro-break-seconds 300
set -g @pomodoro-auto-break on
set -g @pomodoro-auto-focus on
set -g @pomodoro-note "$HOME/vaults/livesync-headless/Logging/Daily/%Y-%m-%d.md"
set -g @pomodoro-timezone Asia/Shanghai
```
