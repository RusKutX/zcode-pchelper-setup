# -*- coding: utf-8 -*-
"""Однопроходный сканер занятого места на диске C:.

Замена медленных tmp\\diskscan.ps1, topdirs.ps1 и userscan.ps1: те запускали
robocopy /L /S /BYTES отдельным процессом на каждую папку (порядка 200-300
запусков, каждый файл обходился по 2-4 раза). Здесь всё дерево обходится
ровно один раз стековым os.scandir, а размер файла берётся из данных
перечисления без повторных обращений к диску.

Только стандартная библиотека. Запуск:
  uv run --no-project --python 3.12 python diskscan.py [флаги]

Флаги:
  --fresh              полный пересчёт с перезаписью кеша
  --no-reference       не печатать справочные цели в таблице stdout; их байты
                       остаются в бакете C:\\Windows, это флаг вывода
  --roots "путь;путь"  тестовый режим: сканировать только эти корни
  --json               вывести результат в stdout как JSON

stdout: верх-15 целей, число пропущенных файлов, время работы. Полный отчёт
всегда пишется в tmp\\diskscan_result.txt, кеш на сутки - в
tmp\\diskscan-cache.json.
"""

import argparse
import json
import os
import stat
import sys
import time

BASE_TMP = r"C:\ZCodePCHelper\tmp"
CACHE_PATH = os.path.join(BASE_TMP, "diskscan-cache.json")
REPORT_PATH = os.path.join(BASE_TMP, "diskscan_result.txt")
CACHE_TTL_SEC = 24 * 3600  # кеш считается свежим сутки, потом нужен пересчёт

PROFILE_ROOT = r"C:\Users\stalk"
STANDARD_ROOTS = [
    PROFILE_ROOT,
    r"C:\Windows",
    r"C:\ProgramData",
    r"C:\Program Files",
    r"C:\Program Files (x86)",
]
DRIVE_BASE = "C:\\"

# Файлы, лежащие прямо в базе разбивки, складываются в псевдо-бакеты:
# заводить отдельную строку на каждый такой файл было бы шумом
PSEUDO_DISK = "(файлы в корне C:\\)"
PSEUDO_PROFILE = "(файлы в корне профиля)"

GB = 1024 ** 3
PROGRESS_INTERVAL_SEC = 30  # строка прогресса идёт в stderr, stdout не засоряем
TOP_ROWS = 15               # сколько целей печатать в stdout

# --- Цели атрибуции ------------------------------------------------------
# Пути реальные, для текущего пользователя. Telegram берём папкой целиком:
# точное имя его кеш-подпапки заранее не известно, а выдумывать пути нельзя.

SAFE_TARGETS = [
    (PROFILE_ROOT + r"\AppData\Local\Temp", "Temp пользователя"),
    (r"C:\Windows\Temp", "Temp Windows"),
    (PROFILE_ROOT + r"\AppData\Local\Google\Chrome\User Data\Default\Cache", "Кэш Chrome"),
    (PROFILE_ROOT + r"\AppData\Local\Google\Chrome\User Data\Default\Code Cache", "Кэш Chrome (Code Cache)"),
    (PROFILE_ROOT + r"\AppData\Local\Microsoft\Edge\User Data\Default\Cache", "Кэш Edge"),
    (PROFILE_ROOT + r"\AppData\Local\Microsoft\Edge\User Data\Default\Code Cache", "Кэш Edge (Code Cache)"),
    (r"C:\Windows\SoftwareDistribution\Download", "Загрузка обновлений Windows"),
    (r"C:\ProgramData\Microsoft\Windows\WER", "Отчёты об ошибках (WER)"),
    (PROFILE_ROOT + r"\AppData\Local\CrashDumps", "Дампы приложений (CrashDumps)"),
    (r"C:\Windows\LiveKernelReports", "Дампы ядра (LiveKernelReports)"),
    (r"C:\Windows\Minidump", "Мини-дампы BSOD (Minidump)"),
    (PROFILE_ROOT + r"\AppData\Local\npm-cache", "Кэш npm"),
    (PROFILE_ROOT + r"\AppData\Local\pip\cache", "Кэш pip"),
    (PROFILE_ROOT + r"\AppData\Local\uv\cache", "Кэш uv"),
    (PROFILE_ROOT + r"\AppData\Local\NuGet", "Кэш NuGet"),
    (PROFILE_ROOT + r"\AppData\Local\Microsoft\Windows\INetCache", "INetCache (системный веб-кэш)"),
    (PROFILE_ROOT + r"\AppData\Local\Microsoft\Windows\Explorer", "Кэш миниатюр (Explorer)"),
    (PROFILE_ROOT + r"\AppData\Local\NVIDIA\DXCache", "Шейдерный кэш NVIDIA (DXCache)"),
    (PROFILE_ROOT + r"\AppData\Local\D3DSCache", "Шейдерный кэш (D3DSCache)"),
    (PROFILE_ROOT + r"\AppData\Local\Discord\Cache", "Кэш Discord"),
    (PROFILE_ROOT + r"\AppData\Roaming\Telegram Desktop", "Telegram Desktop (кэши внутри)"),
]

# Справочные цели руками не чистят: WinSxS и Installer обслуживает система,
# pagefile и hiberfil управляются настройками Windows
REFERENCE_TARGETS = [
    (r"C:\Windows\WinSxS", "Хранилище компонентов (WinSxS)"),
    (r"C:\Windows\Installer", "Кэш MSI-пакетов (Installer)"),
    (r"C:\pagefile.sys", "Файл подкачки (pagefile.sys)"),
    (r"C:\hiberfil.sys", "Файл гибернации (hiberfil.sys)"),
]


def force_utf8_output() -> None:
    """Ручной UTF-8: без него cmd и конвейеры дают кодировку ANSI (cp1251)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass  # замещённые потоки (IDE, странный редирект) не умеют reconfigure


def with_long_prefix(path: str) -> str:
    """Префикс \\?\\ снимает лимит Windows API в 260 символов (MAX_PATH).

    Корни и пути всегда на диске C:, поэтому упрощённый вариант без
    UNC-формы \\?\\UNC\\ достаточен.
    """
    if path.startswith("\\\\?\\"):
        return path
    return "\\\\?\\" + os.path.abspath(path)


def build_targets() -> list:
    """Единый список целей: safe - кандидаты на чистку, reference - справочно."""
    targets = []
    for path, name in SAFE_TARGETS:
        targets.append({"name": name, "path": path, "cls": "safe", "bytes": 0, "files": 0})
    for path, name in REFERENCE_TARGETS:
        targets.append({"name": name, "path": path, "cls": "reference", "bytes": 0, "files": 0})
    for target in targets:
        target["path_lower"] = target["path"].lower()
    return targets


def resolve_target(path_lower: str, exact_map: dict, targets: list):
    """Индекс цели с самым длинным совпавшим префиксом либо None.

    Точное равенство пути цели - частный случай совпадения и всегда самый
    длинный, поэтому проверяется первым; иначе ищем среди префиксов-предков.
    Совпадение считаем только по границе компонента пути: цель ...\\Temp
    не должна поймать соседнюю папку ...\\TempX.
    """
    idx = exact_map.get(path_lower)
    if idx is not None:
        return idx
    best_len = -1
    best = None
    for i, target in enumerate(targets):
        prefix = target["path_lower"]
        if len(prefix) > best_len and path_lower.startswith(prefix + "\\"):
            best_len = len(prefix)
            best = i
    return best


def bucket_for_dir(dir_path: str, base_lower: str, pseudo: str):
    """Имя бакета разбивки для каталога относительно базы, None - вне базы.

    base_lower - путь базы в нижнем регистре. Для самой базы (её собственных
    файлов) возвращаем псевдо-бакет; у детей берём первый компонент пути,
    глубже он не меняется, поэтому наследование имени не нужно.
    """
    dir_lower = dir_path.lower()
    if dir_lower == base_lower or dir_lower == base_lower.rstrip("\\"):
        return pseudo
    if not dir_lower.startswith(base_lower):
        return None
    return dir_path[len(base_lower):].split("\\", 1)[0]


def bucket_for_file(path: str, base_lower: str, pseudo: str):
    """Бакет для одиночного файла: прямо в базе - псевдо-бакет, глубже - первый компонент."""
    if not path.lower().startswith(base_lower):
        return None
    if path.lower().rsplit("\\", 1)[0] == base_lower.rstrip("\\"):
        return pseudo
    return path[len(base_lower):].split("\\", 1)[0]


def enumerate_drive_root(targets: list, exact_map: dict, totals: dict, disk_children: dict) -> None:
    """Файлы в корне C: (pagefile.sys, hiberfil.sys) учитываются вне обхода корней.

    Папки корня, не входящие в список корней скана, попадают в разбивку с
    bytes=None: их размер не измерялся, а выдумывать цифры нельзя.
    """
    try:
        entries = os.scandir(with_long_prefix(DRIVE_BASE))
    except OSError:
        totals["skipped_dirs"] += 1  # сам корень диска не читается - редкий случай
        return
    try:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                # бакет уже мог быть создан сканом корней - не перетираем его
                disk_children.setdefault(entry.name, {"bytes": None, "files": None})
                continue
            if entry.is_symlink():
                continue
            try:
                size = entry.stat(follow_symlinks=False).st_size
            except OSError:
                totals["skipped_files"] += 1
                continue
            totals["bytes"] += size
            totals["files"] += 1
            target_idx = resolve_target((DRIVE_BASE + entry.name).lower(), exact_map, targets)
            if target_idx is not None:
                target = targets[target_idx]
                target["bytes"] += size
                target["files"] += 1
            bucket = disk_children.setdefault(PSEUDO_DISK, {"bytes": 0, "files": 0})
            bucket["bytes"] += size
            bucket["files"] += 1
    except OSError:
        # перечисление оборвалось: недосчитанное корректнее записать в пропуски
        totals["skipped_dirs"] += 1
    finally:
        entries.close()


def scan_roots(roots: list, include_drive_root: bool) -> tuple:
    """Один обход корней: байты по целям, детям корня C: и детям профиля.

    Возвращает (targets, disk_children, profile_children, totals).
    """
    targets = build_targets()
    exact_map = {target["path_lower"]: i for i, target in enumerate(targets)}
    profile_base = (PROFILE_ROOT + "\\").lower()
    drive_base_lower = DRIVE_BASE.lower()

    disk_children = {}     # имя ребёнка C:\ -> {"bytes": int | None, "files": int | None}
    profile_children = {}  # имя ребёнка профиля -> {"bytes": int, "files": int}
    totals = {"bytes": 0, "files": 0, "skipped_files": 0, "skipped_dirs": 0, "dirs": 0}
    started = time.perf_counter()
    last_progress = started

    def account_file(size: int, target_idx, disk_bucket, profile_bucket) -> None:
        totals["bytes"] += size
        totals["files"] += 1
        if target_idx is not None:
            target = targets[target_idx]
            target["bytes"] += size
            target["files"] += 1
        if disk_bucket is not None:
            bucket = disk_children[disk_bucket]
            bucket["bytes"] += size
            bucket["files"] += 1
        if profile_bucket is not None:
            bucket = profile_children[profile_bucket]
            bucket["bytes"] += size
            bucket["files"] += 1

    def process_single_file(path: str) -> None:
        """Корень-файл в тестовом режиме: считаем одним stat, без обхода."""
        try:
            size = os.stat(with_long_prefix(path)).st_size
        except OSError:
            totals["skipped_files"] += 1  # файл мог исчезнуть или требовать прав
            return
        disk_bucket = bucket_for_file(path, drive_base_lower, PSEUDO_DISK)
        profile_bucket = bucket_for_file(path, profile_base, PSEUDO_PROFILE)
        if disk_bucket is not None:
            disk_children.setdefault(disk_bucket, {"bytes": 0, "files": 0})
        if profile_bucket is not None:
            profile_children.setdefault(profile_bucket, {"bytes": 0, "files": 0})
        account_file(size, resolve_target(path.lower(), exact_map, targets), disk_bucket, profile_bucket)

    stack = []
    accepted = []  # (normpath, lower): вложенный корень посчитал бы поддерево дважды
    for root in roots:
        root_norm = os.path.normpath(root)
        root_lower = root_norm.lower()
        if any(root_lower == low for _, low in accepted):
            continue
        nested = next((norm for norm, low in accepted
                       if root_lower.startswith(low + os.sep) or low.startswith(root_lower + os.sep)),
                      None)
        if nested is not None:
            print(f"[diskscan] корень {root_norm} вложен в {nested}: пропускаю,"
                  f" чтобы не считать одно поддерево дважды", file=sys.stderr)
            continue
        accepted.append((root_norm, root_lower))
        if os.path.isfile(with_long_prefix(root_norm)):
            process_single_file(root_norm)
            continue
        if not os.path.isdir(with_long_prefix(root_norm)):
            print(f"[diskscan] корень не найден, пропускаю: {root_norm}", file=sys.stderr)
            continue
        stack.append((root_norm, resolve_target(root_lower, exact_map, targets)))

    while stack:
        dir_path, inherited_target = stack.pop()
        totals["dirs"] += 1
        dir_lower = dir_path.lower()
        # точное совпадение каталога с целью всегда длиннее унаследованного префикса
        target_idx = exact_map.get(dir_lower, inherited_target)
        disk_bucket = bucket_for_dir(dir_path, drive_base_lower, PSEUDO_DISK)
        profile_bucket = bucket_for_dir(dir_path, profile_base, PSEUDO_PROFILE)
        if disk_bucket is not None:
            disk_children.setdefault(disk_bucket, {"bytes": 0, "files": 0})
        if profile_bucket is not None:
            profile_children.setdefault(profile_bucket, {"bytes": 0, "files": 0})

        try:
            entries = os.scandir(with_long_prefix(dir_path))
        except OSError:
            # нет доступа или папка исчезла между итерациями: осознанный пропуск
            totals["skipped_dirs"] += 1
            continue
        try:
            for entry in entries:
                try:
                    if entry.is_symlink():
                        # симлинк не раскрываем: его содержимое учитывается там,
                        # где цель лежит по настоящему пути, второй раз нельзя
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        entry_attrs = entry.stat(follow_symlinks=False).st_file_attributes
                        if entry_attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                            # junction - тоже репарс-точка, но is_symlink() её не
                            # видит; заход внутрь задваивает байты и может зациклить
                            continue
                        stack.append((os.path.join(dir_path, entry.name), target_idx))
                        continue
                    account_file(entry.stat(follow_symlinks=False).st_size,
                                 target_idx, disk_bucket, profile_bucket)
                except OSError:
                    # страховка на случай исчезнувшей или нечитаемой записи
                    totals["skipped_files"] += 1
        except OSError:
            # перечисление оборвалось посреди папки: остаток идёт в пропуски
            totals["skipped_dirs"] += 1
        finally:
            entries.close()

        if time.perf_counter() - last_progress >= PROGRESS_INTERVAL_SEC:
            last_progress = time.perf_counter()
            print(f"[diskscan] папок: {totals['dirs']}, файлов: {totals['files']}, "
                  f"пропущено: {totals['skipped_files']}", file=sys.stderr)

    if include_drive_root:
        enumerate_drive_root(targets, exact_map, totals, disk_children)

    totals["elapsed_sec"] = round(time.perf_counter() - started, 1)
    return targets, disk_children, profile_children, totals


def sorted_targets(targets: list) -> list:
    """Цели для отчёта и кеша: по убыванию байт, при равенстве - по имени.

    Служебный ключ path_lower в вывод не попадает, чтобы кеш был стабильным.
    """
    rows = [{key: target[key] for key in ("name", "path", "cls", "bytes", "files")}
            for target in targets]
    rows.sort(key=lambda row: (-row["bytes"], row["name"]))
    return rows


def sorted_buckets(buckets: dict) -> list:
    """Разбивка по детям: с байтами по убыванию, не сканированные - в конец по имени."""
    counted = [{"name": name, "bytes": value["bytes"], "files": value["files"]}
               for name, value in buckets.items() if value["bytes"] is not None]
    unscanned = [{"name": name, "bytes": None, "files": None}
                 for name, value in buckets.items() if value["bytes"] is None]
    counted.sort(key=lambda row: (-row["bytes"], row["name"]))
    unscanned.sort(key=lambda row: row["name"].lower())
    return counted + unscanned


def build_result(roots: list, targets: list, disk_children: dict,
                 profile_children: dict, totals: dict) -> dict:
    """Структура результата: она же уходит в кеш и печатается как JSON."""
    return {
        "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "from_cache": False,
        "roots": list(roots),
        "totals": totals,
        "targets": sorted_targets(targets),
        "root_children": {
            "disk": sorted_buckets(disk_children),
            "profile": sorted_buckets(profile_children),
        },
    }


def save_cache(result: dict) -> None:
    os.makedirs(BASE_TMP, exist_ok=True)  # tmp может не существовать при первом запуске
    with open(CACHE_PATH, "w", encoding="utf-8") as file_out:
        json.dump(result, file_out, ensure_ascii=False, indent=1)


def load_fresh_cache():
    """Свежий (моложе суток) и целый кеш, иначе None - битый файл не должен ломать запуск."""
    try:
        with open(CACHE_PATH, "r", encoding="utf-8") as file_in:
            data = json.load(file_in)
        scanned_at = time.mktime(time.strptime(data["scanned_at"], "%Y-%m-%d %H:%M:%S"))
        if time.time() - scanned_at > CACHE_TTL_SEC:
            return None
        if not (isinstance(data.get("targets"), list)
                and isinstance(data.get("root_children"), dict)
                and isinstance(data.get("totals"), dict)):
            return None  # структура не та, на которую рассчитывает печать отчёта
        data["from_cache"] = True
        return data
    except (OSError, ValueError, KeyError, TypeError):
        # нет файла, протух, битый JSON или не те поля - идём в полный скан
        return None


def render_targets_table(rows: list, with_files: bool) -> list:
    """Строки таблицы целей; колонка "файлов" нужна только в полном отчёте."""
    if not rows:
        return ["(нет данных)"]
    # пометка прямо в имени: в stdout и отчёте видно сразу, что reference не чистят
    names = [row["name"] + (" (не удалять руками)" if row["cls"] == "reference" else "")
             for row in rows]
    name_width = max([len("цель")] + [len(name) for name in names])
    files_width = max([len("файлов")] + [len(str(row["files"])) for row in rows])
    header = f"{'GB':>8}  {'класс':<9}  {'цель':<{name_width}}"
    if with_files:
        header += f"  {'файлов':>{files_width}}"
    header += "  путь"
    lines = [header, "-" * len(header)]
    for row, name in zip(rows, names):
        line = f"{row['bytes'] / GB:8.2f}  {row['cls']:<9}  {name:<{name_width}}"
        if with_files:
            line += f"  {row['files']:>{files_width}}"
        lines.append(line + f"  {row['path']}")
    return lines


def render_buckets_table(rows: list) -> list:
    """Строки разбивки по детям; прочерк означает, что размер не измерялся."""
    if not rows:
        return ["(нет данных)"]
    name_width = max([len("путь")] + [len(row["name"]) for row in rows])
    files_width = max([len("файлов")]
                      + [len(str(row["files"])) for row in rows if row["files"] is not None])
    lines = [f"{'GB':>8}  {'файлов':>{files_width}}  путь", "-" * (12 + files_width + name_width)]
    for row in rows:
        if row["bytes"] is None:
            gb, files = "—", "—"
        else:
            gb, files = f"{row['bytes'] / GB:.2f}", str(row["files"])
        note = "" if row["bytes"] is not None else "не сканировался"
        lines.append(f"{gb:>8}  {files:>{files_width}}  {row['name']:<{name_width}}  {note}".rstrip())
    return lines


def print_stdout(result: dict, no_reference: bool, runtime: float, test_mode: bool) -> None:
    """Человекочитаемый вывод: верх-15 целей, пропуски, время."""
    totals = result["totals"]
    if result.get("from_cache"):
        print(f"Отчёт из кеша (скан от {result['scanned_at']}).")
    mode = " (тестовый режим --roots)" if test_mode else ""
    print(f"Корни: {'; '.join(result['roots'])}{mode}")
    print(f"Всего учтено: {totals['bytes'] / GB:.2f} GB в {totals['files']} файлах")

    rows = [row for row in result["targets"] if row["bytes"] > 0]
    if no_reference:
        rows = [row for row in rows if row["cls"] != "reference"]
    print()
    top = rows[:TOP_ROWS]
    if top:
        print("\n".join(render_targets_table(top, with_files=False)))
    else:
        print("Совпадений с целями нет: сканированные корни не содержат целевых путей.")
    print()
    print(f"пропущено файлов (нет доступа): {totals['skipped_files']}")
    if totals["skipped_dirs"]:
        print(f"пропущено папок (нет доступа): {totals['skipped_dirs']}")
    cached_note = ""
    if result.get("from_cache"):
        cached_note = f" (полный скан в кеше занял {totals['elapsed_sec']} c)"
    print(f"время: {runtime:.1f} c{cached_note}")


def write_report_file(result: dict, runtime: float) -> None:
    """Полный отчёт: все цели и обе разбивки, а не только верх-15 из stdout."""
    totals = result["totals"]
    from_cache = bool(result.get("from_cache"))
    lines = [
        "ОДНОПРОХОДНЫЙ СКАНЕР ЗАНЯТОГО МЕСТА",
        f"Скан выполнен: {result['scanned_at']} | источник: {'кеш' if from_cache else 'полный скан'}"
        f" | время работы: {runtime:.1f} c",
    ]
    if from_cache and "elapsed_sec" in totals:
        lines.append(f"Время полного скана, сохранённое в кеше: {totals['elapsed_sec']} c")
    lines.append("Корни: " + "; ".join(result["roots"]))
    lines.append(f"Всего учтено: {totals['bytes'] / GB:.2f} GB в {totals['files']} файлах"
                 f" (обойдено папок: {totals.get('dirs', 0)})")
    lines.append(f"пропущено файлов (нет доступа): {totals['skipped_files']}")
    lines.append(f"пропущено папок (нет доступа): {totals['skipped_dirs']}")
    lines.append("")
    lines.append("== ЦЕЛИ, по убыванию байт ==")
    lines.extend(render_targets_table(result["targets"], with_files=True))
    lines.append("   (0.00 - цель не найдена на диске или пуста)")
    lines.append("")
    lines.append("== ДЕТИ КОРНЯ C:\\ ==")
    lines.extend(render_buckets_table(result["root_children"]["disk"]))
    lines.append("   (прочерк - папка не входит в корни скана; C:\\Users учтён только по профилю stalk)")
    lines.append("")
    lines.append("== ДЕТИ ПРОФИЛЯ C:\\Users\\stalk ==")
    lines.extend(render_buckets_table(result["root_children"]["profile"]))
    lines.append("")
    lines.append(f"Кеш: {CACHE_PATH}")
    lines.append(f"Отчёт: {REPORT_PATH}")
    os.makedirs(BASE_TMP, exist_ok=True)
    with open(REPORT_PATH, "w", encoding="utf-8") as file_out:
        file_out.write("\n".join(lines) + "\n")


def run_full_scan(roots: list, test_mode: bool) -> dict:
    """Полный пересчёт; кеш пишут только стандартные корни.

    Тестовый запуск с --roots пишет в общий кеш нельзя: следующий обычный
    запуск взял бы объёмы маленькой тестовой папки как отчёт по всему диску.
    """
    # если корень - сам C:\, его файлы и так посчитает обход, дубль не нужен
    include_drive_root = not test_mode and DRIVE_BASE.lower() not in [r.lower() for r in roots]
    targets, disk_children, profile_children, totals = scan_roots(roots, include_drive_root)
    result = build_result(roots, targets, disk_children, profile_children, totals)
    if not test_mode:
        save_cache(result)
    return result


def main() -> int:
    force_utf8_output()
    parser = argparse.ArgumentParser(
        prog="diskscan.py",
        description="Однопроходный сканер занятого места (замена diskscan/topdirs/userscan.ps1).")
    parser.add_argument("--fresh", action="store_true", help="пересчитать всё и перезаписать кеш")
    parser.add_argument("--no-reference", action="store_true",
                        help="не печатать справочные цели в таблице stdout (на JSON не влияет)")
    parser.add_argument("--roots", default=None, metavar="СПИСОК",
                        help='тестовый режим: корни через ";" вместо стандартных')
    parser.add_argument("--json", action="store_true", help="вывести результат в stdout как JSON")
    args = parser.parse_args()

    started = time.perf_counter()
    test_mode = args.roots is not None
    roots = STANDARD_ROOTS
    if test_mode:
        roots = [part.strip() for part in args.roots.split(";") if part.strip()]
        if not roots:
            print("Список корней пуст: после разбора --roots не осталось путей.", file=sys.stderr)
            return 1

    # тестовый режим кеш не читает и не пишет: его корни другие, и объёмы
    # из кеша полного скана ввели бы в заблуждение при планировании чистки
    result = None if (args.fresh or test_mode) else load_fresh_cache()
    if result is not None:
        cached_roots = [os.path.normpath(root).lower() for root in result.get("roots", [])]
        if cached_roots != [os.path.normpath(root).lower() for root in roots]:
            # кеш мог остаться от другой версии скрипта: не рискуем, пересчитываем
            result = None
    if result is None:
        result = run_full_scan(roots, test_mode)

    runtime = time.perf_counter() - started
    if args.json:
        json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
        print()
    else:
        print_stdout(result, args.no_reference, runtime, test_mode)
    write_report_file(result, runtime)
    return 0


if __name__ == "__main__":
    sys.exit(main())
