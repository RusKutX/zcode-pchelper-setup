---
name: pc-helper
description: Частые операции на этом ПК под Windows - запуск Python через uv, Node, поиск файлов, архивы, занятые порты, процессы, диск, длинный вывод, кодировка. Используй при рутинных действиях с компьютером. Не используй для чистки диска и аудита безопасности - для них есть pc-cleaner и pc-audit.
---

# Рутина на Windows

## Python

`python` в PATH нет. Запуск скрипта:

```bat
C:\Users\stalk\.local\bin\uv.exe run --python 3.12 script.py
```

Разовый вызов с пакетом:

```bat
C:\Users\stalk\.local\bin\uv.exe run --python 3.12 --with requests python -c "import requests; print(requests.get('https://example.com').status_code)"
```

Для файла, который читает недоверенные данные, добавляй `-I` к python и не запускай из его папки.

## Node.js

```bat
C:\Users\stalk\AppData\Local\nodejs\node-v26.13.1-win-x64\node.exe app.js
C:\Users\stalk\AppData\Local\nodejs\node-v26.13.1-win-x64\npm.cmd install
```

## Файлы и поиск

```bat
dir /s /b C:\path\*.log
where notepad
findstr /s /i /n "текст" C:\path\*.txt
powershell -NoProfile -Command "Get-ChildItem -Recurse -Filter *.log | Select-Object FullName,Length"
```

## Архивы

Windows 10+ содержит bsdtar:

```bat
tar -xf archive.zip -C C:\target
tar -czf backup.tgz C:\folder
powershell -NoProfile -Command "Expand-Archive -Path a.zip -DestinationPath C:\target"
```

## Диск, процессы, порты

```bat
powershell -NoProfile -Command "Get-PSDrive -PSProvider FileSystem | Select-Object Name,@{n='FreeGB';e={[math]::Round($_.Free/1GB,1)}}"
tasklist /fi "imagename eq node.exe"
netstat -ano | findstr :8080
taskkill /PID 1234 /F
```

Перед `taskkill` проверь, что процесс твой, а не системный.

## Длинный вывод

Перенаправляй в файл и читай частями:

```bat
command > "%TEMP%\out.txt" 2>&1
```

## Кодировка

Если в консоли кракозябры, начни с `chcp 65001`. В PowerShell используй `-NoProfile`, чтобы не тянуть профиль пользователя.

## Проверка результата

После изменения файла или настройки перечитай результат, а не полагайся на вывод команды. Удаление и перезапись - только после проверки пути.
