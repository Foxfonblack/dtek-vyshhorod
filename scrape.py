#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Скрейпер графіка погодинних відключень (ГПВ) ДТЕК Київські регіональні
електромережі (КРЕМ, dtek-krem.com.ua).

Сайт за WAF (Imperva) — звичайний HTTP не працює. Відкриваємо сторінку в
headless Chromium (Playwright) і читаємо вбудований у сторінку об'єкт
`DisconSchedule.fact` (той самий, що рендерить таблицю на сайті).

Нічого приватного тут немає: ГПВ — публічна інформація для всіх черг області.
Пишемо компактний schedule.json з усіма чергами (GPV1.1…GPV6.2).

Формат джерела (DisconSchedule.fact):
  { "data": { "<unix-північ Київ>": { "GPV1.2": {"1".."24": "yes|no|first|second|maybe|mfirst|msecond"} , ...} },
    "update": "dd.mm.yyyy hh:mm", "today": <unix> }
  Година k = інтервал (k-1):00–k:00; first=перші 30 хв, second=другі 30 хв.
"""
import json
import sys
import time
import os

from playwright.sync_api import sync_playwright

URL = "https://www.dtek-krem.com.ua/ua/shutdowns"
OUT = os.path.join(os.path.dirname(__file__), "schedule.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def _read_prev():
    try:
        with open(OUT, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def scrape():
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = browser.new_context(
            user_agent=UA, locale="uk-UA",
            viewport={"width": 1280, "height": 900},
            timezone_id="Europe/Kyiv",
        )
        page = ctx.new_page()
        page.goto(URL, wait_until="domcontentloaded", timeout=90000)
        # Чекаємо, поки сторінка сама завантажить розклад у DisconSchedule.fact.data
        page.wait_for_function(
            """() => typeof DisconSchedule !== 'undefined'
                    && DisconSchedule.fact
                    && DisconSchedule.fact.data
                    && Object.keys(DisconSchedule.fact.data).length > 0""",
            timeout=90000,
        )
        fact = page.evaluate("() => DisconSchedule.fact")
        note = page.evaluate(
            """() => {
                 try {
                   var el = document.querySelector('.attention-text, .modal-attention, .m-attention');
                   return el ? el.innerText.trim().slice(0, 400) : null;
                 } catch(e) { return null; }
               }"""
        )
        browser.close()
        return fact, note


def main():
    prev = _read_prev()
    ok = True
    fact = None
    note = None
    err = None
    for attempt in range(3):
        try:
            fact, note = scrape()
            if fact and fact.get("data"):
                break
        except Exception as e:  # noqa
            err = str(e)
            fact = None
        time.sleep(10)
    else:
        ok = False

    if fact and fact.get("data"):
        out = {
            "ok": True,
            "fetched_at": int(time.time()),
            "update": fact.get("update"),
            "today_ts": fact.get("today"),
            "days": fact.get("data"),
            "note": note or None,
            "source": URL,
        }
    else:
        # Невдала спроба — зберігаємо попередні дні, але позначаємо ok=false,
        # щоб споживач (Pi) бачив, що дані застаріли.
        out = {
            "ok": False,
            "fetched_at": int(time.time()),
            "update": prev.get("update"),
            "today_ts": prev.get("today_ts"),
            "days": prev.get("days", {}),
            "note": prev.get("note"),
            "source": URL,
            "error": err,
        }

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    groups = 0
    if out["days"]:
        first = next(iter(out["days"].values()))
        groups = len(first) if isinstance(first, dict) else 0
    print("ok=%s update=%s days=%d groups=%d"
          % (out["ok"], out.get("update"), len(out["days"] or {}), groups))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
