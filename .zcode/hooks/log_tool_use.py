"""Хук PostToolUse (Agent|Skill): журнал запусков субагентов и навыков в .tasks/agent-log.md.

Исторического аудита в ZCode нет: cli\\rollout хранит только файлы текущего дня,
поэтому журнал ведется этим хуком с 09.12.2026. Журнал не должен ломать работу
инструмента, поэтому любые ошибки пишутся в stderr, а хук всегда выходит с кодом 0.
"""
import json
import os
import sys
from datetime import datetime


def main():
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        event = json.load(sys.stdin)
    except Exception as err:
        print(f"log_tool_use: не разобрал событие: {err}", file=sys.stderr)
        return 0
    tool = str(event.get("tool_name") or event.get("toolName") or "?")
    tool_input = event.get("tool_input") or event.get("toolInput") or {}
    detail = ""
    if tool == "Agent":
        agent_type = tool_input.get("subagent_type") or tool_input.get("agentType") or "?"
        task = str(tool_input.get("description") or tool_input.get("prompt") or "")[:80]
        detail = f"{agent_type}: {task}"
    elif tool == "Skill":
        detail = str(tool_input.get("skill") or tool_input.get("command") or "?")
    project = os.environ.get("ZCODE_PROJECT_DIR") or r"C:\ZCodePCHelper"
    log_path = os.path.join(project, ".tasks", "agent-log.md")
    line = f"- {datetime.now():%d.%m.%Y %H:%M} | {tool} | {detail}\n"
    try:
        with open(log_path, "a", encoding="utf-8") as log_file:
            log_file.write(line)
    except OSError as err:
        print(f"log_tool_use: не записал журнал: {err}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
