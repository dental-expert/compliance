#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
compliance_orchestrator.py — оркестратор проверки НПА.

Запускается каждые 30 минут (--no-agent режим cron).
Сам решает, нужно ли запускать legislation_check.py:
  - Сегодня ещё не проверяли и сейчас >= 09:00 → запустить
  - Сегодня уже проверяли → silent (stdout = пусто)
  - Найдены изменения → вывести текст (доставляется cron-ом в чат)

Идемпотентность: флаг .last_check_date хранится в файле,
даже если cron запустится дважды подряд — дубля не будет.
"""
from __future__ import annotations
import os, sys, json, time, subprocess
from pathlib import Path
from datetime import datetime, timedelta

# Корень проекта — задаётся явно (не зависит от того, откуда запущен скрипт)
# Приоритет: переменная среды > относительный путь от текущего cwd > по расположению файла
ENV_ROOT = os.environ.get("DENEXP_ROOT")
if ENV_ROOT:
    ROOT = Path(ENV_ROOT)
else:
    # По умолчанию — папка denexp в OneDrive
    ROOT = Path(r"C:\Users\varsm\OneDrive\Desktop\projects\dental_expert\denexp")

TOOLS = ROOT / "99_tools" / "_tools"
STATE_FILE = TOOLS / "compliance_state.json"
LEGISLATION_SCRIPT = TOOLS / "legislation_check.py"
REPORT_DIR = ROOT / "99_tools" / "reports"

# Настройки: проверяем не раньше 9:00 и не чаще раза в день
DAILY_CHECK_HOUR = 9
MIN_INTERVAL_HOURS = 20  # защита от случайных дублей


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "last_check_date": None,    # ISO дата последней проверки
        "last_check_status": None,  # "ok" | "changes_found"
        "last_change_date": None,
    }


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def should_check_today(state: dict, now: datetime) -> bool:
    """Решаем, нужно ли проверять сегодня."""
    last = state.get("last_check_date")
    if last:
        last_dt = datetime.fromisoformat(last)
        # Если последняя проверка была сегодня — пропускаем
        if last_dt.date() == now.date():
            return False
        # Если последняя проверка была менее MIN_INTERVAL_HOURS назад — пропускаем
        if (now - last_dt) < timedelta(hours=MIN_INTERVAL_HOURS):
            return False
    # Проверяем только в дневное время (после 9:00)
    if now.hour < DAILY_CHECK_HOUR:
        return False
    return True


def run_check() -> tuple[str, int]:
    """Запустить legislation_check.py, вернуть (stdout, returncode)."""
    try:
        result = subprocess.run(
            [sys.executable, str(LEGISLATION_SCRIPT)],
            capture_output=True, text=True, timeout=300,
            cwd=str(TOOLS),
        )
        return result.stdout + result.stderr, result.returncode
    except subprocess.TimeoutExpired:
        return "⚠️ legislation_check.py превысил таймаут (5 минут)", 124
    except Exception as e:
        return f"❌ Ошибка запуска: {e}", 1


def main():
    now = datetime.now()
    state = load_state()

    # Решение 1: уже проверяли сегодня — молчим
    if not should_check_today(state, now):
        # stdout = пусто → cron не доставляет ничего → silent
        return 0

    # Решение 2: проверяем сейчас
    output, returncode = run_check()

    # Сохраняем состояние
    state["last_check_date"] = now.isoformat()
    if returncode == 0:
        state["last_check_status"] = "ok"
    elif returncode == 1:
        state["last_check_status"] = "changes_found"
        state["last_change_date"] = now.isoformat()
    else:
        state["last_check_status"] = f"error_{returncode}"

    save_state(state)

    # Если есть изменения — выводим текст (cron доставит в чат)
    if returncode == 1:
        # Ищем последний отчёт
        if REPORT_DIR.exists():
            reports = sorted(REPORT_DIR.glob("legislation_changes_*.md"))
            if reports:
                latest = reports[-1]
                print(f"⚠️ ОБНАРУЖЕНЫ ИЗМЕНЕНИЯ В НПА\n")
                print(f"Дата проверки: {now.strftime('%Y-%m-%d %H:%M')}\n")
                print(f"Подробности: {latest}\n")
                print(f"---\n")
                print(latest.read_text(encoding="utf-8"))
                return 0

    # Если нет изменений — SILENT (stdout пустой → cron не доставляет ничего)
    if returncode == 0:
        # Ничего не печатаем — пустой stdout = silent
        return 0

    # Ошибка
    print(f"⚠️ Ошибка проверки:\n{output}")
    return returncode


if __name__ == "__main__":
    sys.exit(main())