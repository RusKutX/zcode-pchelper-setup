---
name: pc-audit
description: Read-only аудит безопасности Windows на этой машине - статус Defender и сигнатуры, исключения, открытые порты, SMB1, сохраненные учетные данные, устаревшие программы. Используй при "проверь безопасность", "есть ли уязвимости", "аудит машины", "проверь порты". Ничего не отключает и не меняет.
---

# Аудит безопасности (только чтение)

Аудит ничего не отключает и не меняет. Найденное оформляется списком с приоритетом; исправление - отдельная задача со своей классификацией риска по `AGENTS.md`.

## Что собирать

| Команда | Что смотреть |
|---|---|
| `powershell -NoProfile -Command "Get-MpComputerStatus"` | Реальная защита: `AMRunningMode` (Normal/Passive), `RealTimeProtectionEnabled`, `AntivirusSignatureAge` (больше суток - сигнатуры не обновляются). В этой системе модули Defender частично отключались вручную 29.11 - статус покажет фактическое состояние. |
| `powershell -NoProfile -Command "Get-MpPreference \| Select-Object Exclusion*"` | Исключения Defender: широкие пути и процессы - типичный лазейка. |
| `netstat -anobq` | Слушающие порты и их процессы; неожиданный LISTEN на 0.0.0.0 без известного процесса - повод для разбора. |
| `powershell -NoProfile -Command "Get-SmbServerConfiguration \| Select-Object EnableSMB1Protocol"` | SMB1 должен быть False - устаревший протокол, мишень червей. |
| `cmdkey /list` | Сохраненные учетные данные (риск lateral movement при заражении). |
| `winget upgrade` | Список устаревших программ; `--all` НЕ запускать - это изменение, не аудит. |
| `powershell -NoProfile -Command "Get-HotFix \| Sort-Object InstalledOn -Descending \| Select-Object -First 10"` | Свежесть обновлений ОС. |
| `powershell -NoProfile -Command "Get-ChildItem Cert:\CurrentUser\Root \| Measure-Object"` и статус bitlocker | Дополнительные проверки по запросу. |

Autoruns (Sysinternals), если установлен: `autorunsc -m -u` - сторонний автозапуск, только неизвестные записи.

## Формат результата

1. Таблица находок: приоритет (критично/важно/справочно), что, чем подтверждено (команда), что делать.
2. Отдельно: что проверено и чисто.
3. Предложение следующих шагов со классом риска каждого (обычно обратимое: включить SMB1-отключение, обновить пакеты через winget upgrade --include-pinned --all - с подтверждением).
4. Длинный вывод команд сохраняй в `tmp\audit_result.txt` и ссылайся на него.

## Границы

- Не запускать `winget upgrade --all` и любые `Set-*` команды из аудита - это отдельная изменяющая задача.
- `netstat -b` требует прав и работает медленно; если прав нет - `-anoq` с сопоставлением PID через `tasklist /svc`.
