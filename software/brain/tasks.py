"""Zamanlanmış görevler: 'her gün 08:00'de beni uyandır' gibi. Zamanı gelince ajana iletilir."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from brain import config
from brain.memory import save_json
from brain.places import tr_lower

DAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_NAMES_TR = ["pazartesi", "salı", "çarşamba", "perşembe", "cuma", "cumartesi", "pazar"]

# Claude farklı yazımlar kullanabilir, hepsini kısa İngilizce anahtara çevir
_DAY_ALIASES = {}
for _i, _key in enumerate(DAY_KEYS):
    _DAY_ALIASES[_key] = _key
    _DAY_ALIASES[DAY_NAMES_TR[_i]] = _key
for _alias, _key in {
    "monday": "mon", "tuesday": "tue", "wednesday": "wed", "thursday": "thu",
    "friday": "fri", "saturday": "sat", "sunday": "sun",
    "pzt": "mon", "sal": "tue", "car": "wed", "çar": "wed", "per": "thu", "cum": "fri",
    "cmt": "sat", "paz": "sun", "sali": "tue", "carsamba": "wed", "persembe": "thu",
}.items():
    _DAY_ALIASES[_alias] = _key

_ALL_WORDS = {"all", "every", "everyday", "daily", "her gün", "hergün", "hepsi", "her"}


def normalize_time(value: str) -> str:
    """'8:5' -> '08:05'. Geçersizse ValueError."""
    try:
        parsed = datetime.strptime(value.strip().replace(".", ":"), "%H:%M")
    except ValueError:
        raise ValueError(f"Saat 'SS:DD' biçiminde olmalı (ör. 08:30), gelen: {value!r}") from None
    return parsed.strftime("%H:%M")


def normalize_days(days) -> str | list[str]:
    """'all' ya da ['mon', 'fri'] gibi bir listeye çevir."""
    if days is None:
        return "all"
    if isinstance(days, str):
        if tr_lower(days) in _ALL_WORDS:
            return "all"
        days = [d for d in days.replace(";", ",").split(",") if d.strip()]
    result = []
    for d in days:
        key = _DAY_ALIASES.get(tr_lower(str(d)))
        if key is None:
            raise ValueError(f"Tanınmayan gün: {d!r}. Örnek: pazartesi, salı ... veya 'all'.")
        if key not in result:
            result.append(key)
    if not result or len(result) == 7:
        return "all"
    return sorted(result, key=DAY_KEYS.index)


def days_text(days) -> str:
    if days == "all":
        return "her gün"
    return ", ".join(DAY_NAMES_TR[DAY_KEYS.index(d)] for d in days)


class TaskStore:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or config.TASKS_FILE)
        self._lock = threading.Lock()
        self.tasks: list[dict] = []
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            self.tasks = list(json.loads(self.path.read_text(encoding="utf-8")))
        except (ValueError, OSError) as exc:
            print(f"[Görevler] {self.path} okunamadı, boş listeyle başlıyorum: {exc}")

    def _save(self) -> None:
        save_json(self.path, self.tasks)

    def add(self, time: str, instruction: str, days="all") -> dict:
        if not instruction or not instruction.strip():
            raise ValueError("Görev talimatı boş olamaz.")
        task = {
            "id": 0,
            "time": normalize_time(time),
            "days": normalize_days(days),
            "instruction": instruction.strip(),
            "last_run_date": None,
        }
        with self._lock:
            task["id"] = max((t["id"] for t in self.tasks), default=0) + 1
            self.tasks.append(task)
            self._save()
        return task

    def delete(self, task_id: int) -> bool:
        with self._lock:
            before = len(self.tasks)
            self.tasks = [t for t in self.tasks if t["id"] != int(task_id)]
            changed = len(self.tasks) != before
            if changed:
                self._save()
        return changed

    def list_text(self) -> str:
        with self._lock:
            tasks = list(self.tasks)
        if not tasks:
            return "Hiç zamanlanmış görev yok."
        return "\n".join(
            f"#{t['id']} {t['time']} ({days_text(t['days'])}): {t['instruction']}" for t in tasks
        )

    def due_tasks(self, now: datetime | None = None) -> list[dict]:
        """Şu an çalışması gereken görevler: saati geçmiş, bugün çalışmamış, çok da gecikmemiş."""
        now = now or datetime.now()
        today = now.date().isoformat()
        weekday = DAY_KEYS[now.weekday()]
        due = []
        with self._lock:
            for t in self.tasks:
                if t.get("last_run_date") == today:
                    continue
                if t["days"] != "all" and weekday not in t["days"]:
                    continue
                hh, mm = map(int, t["time"].split(":"))
                scheduled = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                # program sonradan açıldıysa saatler önce kaçmış görevleri çalıştırma
                if scheduled <= now <= scheduled + timedelta(minutes=config.TASK_GRACE_MINUTES):
                    due.append(dict(t))
        return due

    def mark_run(self, task_id: int, now: datetime | None = None) -> None:
        today = (now or datetime.now()).date().isoformat()
        with self._lock:
            for t in self.tasks:
                if t["id"] == task_id:
                    t["last_run_date"] = today
            self._save()


class Scheduler:
    """Arka planda görevleri kontrol eden iş parçacığı."""

    def __init__(self, store: TaskStore, on_due: Callable[[dict], None], interval: float | None = None):
        self.store = store
        self.on_due = on_due  # zamanı gelen görevle çağrılır (genelde ajana iletir)
        self.interval = interval or config.TASK_CHECK_SECONDS
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def check_once(self, now: datetime | None = None) -> list[dict]:
        ran = []
        for task in self.store.due_tasks(now):
            # önce "çalıştı" diye işaretle; hata olsa bile görev sonsuz tekrar etmesin
            self.store.mark_run(task["id"], now)
            try:
                self.on_due(task)
            except Exception as exc:
                print(f"[Görevler] #{task['id']} çalışırken hata: {exc}")
            ran.append(task)
        return ran

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self.check_once()
