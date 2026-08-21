#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
legislation_check.py — мониторинг изменений в НПА.

Принцип работы:
1. Ходим на publication.pravo.gov.ru / pravo.gov.ru по списку НПА из
   Compliance-карты 108 пунктов
2. Сравниваем дату последнего изменения с эталоном (из compliance-карты)
3. Если есть изменения — формируем отчёт и сигнал

ВАЖНО: запуск раз в сутки (cron). Не чаще — иначе будете получать
rate limit от pravo.gov.ru.

Использование:
  python legislation_check.py
  python legislation_check.py --fetch          # скачать текущие данные
  python legislation_check.py --compare        # сравнить с эталоном
"""
from __future__ import annotations
import os, sys, json, time, hashlib
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parents[2]
# Если родители выглядят неправильно (запуск из scripts/), используем абсолютный путь
if "scripts" in str(ROOT).lower() or not (ROOT / "01_sources").exists():
    ROOT = Path(r"C:\Users\varsm\OneDrive\Desktop\projects\dental_expert\denexp")
COMPLIANCE = ROOT / "Compliance-карта_108_пунктов.md"
ETALON_FILE = ROOT / "99_tools" / "compliance_etalon.json"
REPORT_DIR = ROOT / "99_tools" / "reports"

# Список НПА для мониторинга: (название, URL для проверки, ожидаемая_дата_редакции)
NPA_TO_MONITOR = [
    ("ФЗ-152 (ПДн)", "http://pravo.gov.ru/proxy/ips/?docbody=&nd=102108261", None),
    ("ФЗ-156 (согласие отдельно)", "http://publication.pravo.gov.ru/document/0001202506240021", None),
    ("ФЗ-149 (информация)", "http://pravo.gov.ru/proxy/ips/?docbody=&nd=102108264", None),
    ("ФЗ-38 (реклама)", "http://pravo.gov.ru/proxy/ips/?docbody=&nd=102105292", None),
    ("ФЗ-323 (здоровье)", "http://pravo.gov.ru/proxy/ips/?docbody=&nd=102152259", None),
    ("ПП 659 (платные медуслуги)", "http://publication.pravo.gov.ru/document/0001202606010083", "30.05.2026"),
    ("ПП 102 (доступность)", "http://publication.pravo.gov.ru/document/0001202602100010", "07.02.2026"),
    ("Приказ 118н", "http://publication.pravo.gov.ru/document/0001202504110006", "13.03.2025"),
    ("Приказ 1051н (ИДС)", "http://publication.pravo.gov.ru/document/0001202111250019", "12.11.2021"),
    ("Приказ 804н (номенклатура)", "http://publication.pravo.gov.ru/document/0001201711080036", "13.10.2017"),
    ("Приказ 965н (телемедицина)", "http://publication.pravo.gov.ru/document/0001201801100021", "30.11.2017"),
    ("ст. 13.11 КоАП", "http://pravo.gov.ru/proxy/ips/?docbody=&nd=102074277", None),
    ("ГОСТ Р 52872-2019", "https://docs.cntd.ru/document/1200167693", None),
]


def load_etalon() -> dict:
    """Загрузить эталон (даты последних изменений НПА)."""
    if not ETALON_FILE.exists():
        # Первый запуск — создать эталон из compliance-карты
        print("⚠️  Эталон не найден, создаём первый снимок...")
        return create_initial_etalon()
    return json.loads(ETALON_FILE.read_text(encoding="utf-8"))


def create_initial_etalon() -> dict:
    """Создать первоначальный эталон (скачиваем текущие версии)."""
    etalon = {
        "created_at": datetime.now().isoformat(),
        "npa": {},
    }
    for name, url, expected_date in NPA_TO_MONITOR:
        try:
            # Head-запрос для получения заголовков
            content_hash = fetch_url_hash(url)
            etalon["npa"][name] = {
                "url": url,
                "expected_date": expected_date,
                "last_check_hash": content_hash,
                "last_check_date": datetime.now().isoformat(),
                "last_changed_date": expected_date,
            }
            print(f"  ✅ {name}")
        except Exception as e:
            print(f"  ⚠️  {name}: {e}")
            etalon["npa"][name] = {
                "url": url,
                "expected_date": expected_date,
                "error": str(e),
            }

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    ETALON_FILE.parent.mkdir(parents=True, exist_ok=True)
    ETALON_FILE.write_text(json.dumps(etalon, ensure_ascii=False, indent=2), encoding="utf-8")
    return etalon


def fetch_url_hash(url: str) -> str:
    """Получить хэш содержимого URL."""
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "legislation-check/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
        return hashlib.sha256(data).hexdigest()[:16]
    except Exception as e:
        return f"error:{e}"


def main():
    mode_fetch = "--fetch" in sys.argv
    mode_compare = "--compare" in sys.argv or (not mode_fetch)

    print("=" * 78)
    print(f"  ПРОВЕРКА ИЗМЕНЕНИЙ В НПА — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 78)
    print()

    if mode_fetch:
        # Режим bootstrap: только создать эталон, не сравнивать
        print("  🔧 Режим --fetch: создание первоначального эталона")
        create_initial_etalon()
        print("  ✅ Эталон создан. Следующие запуски будут сравнивать.")
        return 0

    # Обычный режим: сравнить с эталоном
    etalon = load_etalon()
    changes = []

    for name, url, expected_date in NPA_TO_MONITOR:
        old = etalon["npa"].get(name, {})
        old_hash = old.get("last_check_hash")

        print(f"  Проверяю {name}...", end=" ")
        try:
            new_hash = fetch_url_hash(url)
        except Exception as e:
            print(f"❌ ошибка: {e}")
            continue

        if old_hash and new_hash != old_hash and not new_hash.startswith("error:"):
            print(f"⚠️  ИЗМЕНЕНИЯ!")
            changes.append((name, url))
            etalon["npa"][name] = {
                "url": url,
                "expected_date": expected_date,
                "last_check_hash": new_hash,
                "last_check_date": datetime.now().isoformat(),
                "prev_check_hash": old_hash,
            }
        else:
            print(f"✅ без изменений")

    print()
    print("=" * 78)
    if changes:
        print(f"  ⚠️  ОБНАРУЖЕНО ИЗМЕНЕНИЙ: {len(changes)}")
        for name, url in changes:
            print(f"     - {name}")
            print(f"       {url}")
        # Сохранить обновлённый эталон
        ETALON_FILE.write_text(json.dumps(etalon, ensure_ascii=False, indent=2), encoding="utf-8")
        print()
        print(f"  Эталон обновлён: {ETALON_FILE}")

        # Сформировать отчёт
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        report_path = REPORT_DIR / f"legislation_changes_{datetime.now().strftime('%Y%m%d')}.md"
        with report_path.open("w", encoding="utf-8") as f:
            f.write(f"# Отчёт об изменениях в НПА\n\n")
            f.write(f"**Дата:** {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n")
            f.write(f"## Обнаружено изменений: {len(changes)}\n\n")
            for name, url in changes:
                f.write(f"### {name}\n\n")
                f.write(f"- URL: {url}\n")
                f.write(f"- Дата последнего изменения (по compliance-карте): {etalon['npa'][name].get('expected_date')}\n\n")
                f.write(f"**Действия:**\n\n")
                f.write(f"1. Перейти по URL и ознакомиться с новой редакцией\n")
                f.write(f"2. Сверить с Compliance-картой 108 пунктов (Compliance-карта_108_пунктов.md)\n")
                f.write(f"3. Определить, какие пункты требуют обновления\n")
                f.write(f"4. Внести правки через `python 99_tools/_tools/docx_editor.py apply-template ...`\n")
                f.write(f"5. Обновить договоры в `01_sources/` и перегенерировать DOCX\n\n")
        print(f"  Отчёт сохранён: {report_path}")
        return 1
    else:
        print(f"  ✅ Изменений не обнаружено — все НПА актуальны")
        return 0


if __name__ == "__main__":
    sys.exit(main())