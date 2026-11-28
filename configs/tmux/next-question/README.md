# Next question

tmux 加载 [next-question.conf](next-question.conf) 后默认启用「下一个问题（Next question）」：每当 TMA 回合进入 idle，后台根据历史提问与最新回答猜测最多三条下一句可能追问的问题。

## 模块文件

| 文件 | 职责 |
| --- | --- |
| [next-question.conf](next-question.conf) | 默认开关 `@tma_next_question_enabled`、状态栏 ` ? ` 切换宏 `@tma-next-question-toggle`、点击左下角预览浮窗跳转面板的鼠标绑定 |
| [generate.py](generate.py) | 由 `script/track_ai_agent_state.sh` 在 TMA 空闲时后台调用，通过 `wrapper/dispatch.sh`（支持原生 fork 或 `history.sh` 摘录）生成候选并写入 `@tma_next_question` |
| [preview.py](preview.py) | 候选就绪后在窗口左下角展示不抢焦点的预览浮窗（`@tma_next_question_preview`），随窗口缩放或右侧 `@english_correction` 浮窗自动并排/叠放，下次键盘输入时自动收起 |
| [panel.py](panel.py) | 零外部依赖（`python3 -S`）的触屏友好交互面板（`@tma_next_question_picker`），展示当前 TMA 的候选问题与 `vim-fast-sentences` 常用句 |

## 入口与交互

1. **状态栏 ` ? ` 按钮（`sb_nq`）或点击左下角预览浮窗**：打开/关闭交互面板 [panel.py](panel.py)。
   - 点击任意候选问题或常用句（或按 `1`–`3`、`s1`–`s9`）：关闭面板并将文本以 bracketed paste 填入目标 TMA 的输入框，**不自动提交、不发送 Ctrl+C 中断**，方便继续补充。
   - `↻ 重新生成`（`r`）：对当前 TMA 重新触发一轮候选生成。
   - `✕ 关闭`（`q` / `Esc`）或切走焦点（点外部 pane、切窗口、切 session）：自动关闭面板。
2. **Vim 快速输入浮窗（`Ctrl+G`）**：在草稿区或候选区的普通模式下按 `g1`、`g2`、`g3` 将对应候选逐行追加到草稿末尾，`q` 返回输入框。
3. **状态栏标记**：左下角当前 TMA 旁的灰蓝 `?` 表示已启用，黄色 `…` 表示正在猜测，绿色 `?` 表示候选就绪，红色 `!` 表示生成失败；关闭功能时隐藏标记。

## 配置项

`prefix + Ctrl+S` 后按 `t` 打开 `conf-tma`：

- **Next question**（页 `6`）：开关候选生成，命令行对应 `conf-tma --set next-question on|off`（tmux 选项 `@tma_next_question_enabled`）。
- **Prefer native fork when supported**：支持原生 fork 的后端用临时 fork 生成候选，其余用近期对话摘录；命令行对应 `conf-tma --set next-question-fork on|off`。
- **Bottom previews**（页 `7`）：调整左下角候选预览与右下角英文纠错的宽度比例，例如 `conf-tma --set bottom-float-split 55`（tmux 选项 `@tma_bottom_float_left_percent`）。
