"""Хук UserPromptSubmit: короткое напоминание протокола безопасности из AGENTS.md.

Хук запускается на каждый промпт пользователя и инжектит в диалог одну строку-напоминание.
Битый ввод не должен ронять сессию, поэтому ошибки разбора проглатываются сознательно.
"""
import json
import sys


def main():
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        json.load(sys.stdin)  # событие читаем, содержимое не нужно
    except Exception:
        pass
    reminder = (
        "Протокол задачи (AGENTS.md): 1) одной строкой - сложность и класс действия: "
        "read-only / обратимое / деструктивное; 2) деструктивное - только после "
        "подтверждения человека; изменяющие задачи: план → dry-run → подтверждение → "
        "действие → верификация → отчет; 3) навык по типу: pc-cleaner (чистка), "
        "pc-audit (аудит), pc-helper (рутина)."
    )
    output = {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": reminder,
        }
    }
    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
