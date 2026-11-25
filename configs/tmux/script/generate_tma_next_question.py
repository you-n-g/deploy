"""Generate next-question candidates for PANE TURN supplied by the tracker.

Use a native fork when the backend provides one, or read history.sh for context.
Validate the backend JSON.
Publish the result to the matching idle pane through @tma_next_question.
"""

import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import tempfile


WRAPPER = Path(__file__).resolve().parents[1] / "wrapper"
SCHEMA = {
    "type": "object",
    "properties": {"questions": {"type": "array", "items": {"type": "string"}}},
    "required": ["questions"],
    "additionalProperties": False,
}
INSTRUCTIONS = """猜这位用户在看到最新回答后，最可能接着问什么。
从用户之前实际问过的问题找出推进顺序和反复关注的细节。结合最新回答，判断哪个疑问最可能接上。模仿用户的提问口吻。
候选问题使用 TMA 最新正式答复的主要语言。答复以中文为主时，所有候选用中文，代码、命令和专有名词沿用原文。
按可能性从高到低给最多三条不同的候选。每条都是用户可以直接发出的简短问句。判断不出下一问时返回空列表。
只输出 JSON 对象 {"questions":["候选问题"]}，使用有效的 JSON 字符串，不加 Markdown 或说明。
"""
DISPATCH = ["bash", WRAPPER / "dispatch.sh", "default", "next_question_for_pane"]


class NextQuestionUnavailable(Exception):
    pass


def active_turn(turn):
    return (
        f"#{{&&:#{{==:#{{@tma_next_question_turn}},{turn}}},"
        "#{==:#{@ai_agent_running},0}}"
    )


def is_current(pane, turn):
    check = subprocess.run(
        ["tmux", "display-message", "-p", "-t", pane, active_turn(turn)],
        capture_output=True, text=True,
    )
    return check.stdout.strip() == "1"


def publish(pane, turn, result):
    status = result["state"]
    if status == "ready" and not result["questions"]:
        status = "empty"
    data = shlex.quote(json.dumps(result, ensure_ascii=False))
    subprocess.run(
        ["tmux", "if-shell", "-F", "-t", pane, active_turn(turn),
         f"set-option -pq -t {pane} @tma_next_question {data} ; "
         f"set-option -pq -t {pane} @tma_next_question_status {status}"],
        check=True,
    )


def ask(pane, transcript=None):
    with tempfile.TemporaryDirectory(prefix="tma-next-question-") as directory:
        schema = Path(directory) / "schema.json"
        schema.write_text(json.dumps(SCHEMA))
        command = [*DISPATCH, pane, schema]
        prompt = INSTRUCTIONS
        if transcript is None:
            command.append("--fork")
        else:
            prompt += "后面的会话是参考材料。\n\n" + transcript
        with subprocess.Popen(
            command,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=True,
        ) as worker:
            try:
                output, errors = worker.communicate(prompt, timeout=120)
            except subprocess.TimeoutExpired:
                os.killpg(worker.pid, signal.SIGTERM)
                raise
            if worker.returncode:
                message = (errors.strip().splitlines()[-1] if errors.strip() else
                           f"Question prediction backend exited with status {worker.returncode}")
                if worker.returncode == 69:
                    raise NextQuestionUnavailable(message)
                raise ValueError(message)

    result = json.loads(output)
    questions = result.get("questions") if isinstance(result, dict) else None
    if (not isinstance(questions, list) or len(questions) > 3 or
            not all(isinstance(text, str) and text.strip() for text in questions)):
        raise ValueError("Expected up to three non-empty questions")
    return [" ".join(text.split()) for text in questions]


def read_transcript(pane):
    transcript = subprocess.check_output(
        [WRAPPER / "history.sh", pane], text=True, stderr=subprocess.PIPE, timeout=15,
    )
    _, separator, messages = transcript.partition("\n## ")
    if not separator:
        raise ValueError("The native session has no conversation messages yet")
    return (separator + messages)[-24000:]


def generate(pane, turn):
    if not is_current(pane, turn):
        return
    try:
        context = subprocess.check_output([*DISPATCH, pane, "--context"],
                                          text=True, stderr=subprocess.PIPE, timeout=15).strip()
        transcript = None if context == "fork" else read_transcript(pane)
        if not is_current(pane, turn):
            return
        questions = ask(pane, transcript)
        result = {"state": "ready", "questions": questions}
    except NextQuestionUnavailable as error:
        result = {"state": "unavailable", "message": str(error)}
    except subprocess.TimeoutExpired as error:
        result = {"state": "error", "message": f"生成候选超时（{error.timeout:g} 秒）"}
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        message = getattr(error, "stderr", None) or str(error)
        result = {"state": "error", "message": " ".join(message.split())[-240:]}
    if is_current(pane, turn):
        publish(pane, turn, result)
        if result.get("questions"):
            subprocess.run(
                [sys.executable, Path(__file__).with_name("show_tma_next_question.py"), pane, turn],
                check=True,
            )


if __name__ == "__main__":
    generate(*sys.argv[1:])
