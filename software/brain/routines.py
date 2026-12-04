"""Cancik'in günlük rutinleri:

1. Oda bekçisi (guard): Çağan açınca, odaya giren birini kamerada görürse fotoğrafını
   Telegram'dan Çağan'a gönderir. Sadece Çağan açtığında çalışır.
2. Ders molası (study): 25 dk ders / 5 dk mola gibi turlar. Mola zamanı ve dönüş zamanı
   sesli hatırlatılır, yüz ve ışık da değişir.
3. Sabah alarmı (wake): alarmdan birkaç dakika önce sıcak ışık yavaşça açılır (gün doğumu gibi),
   saati gelince Cancik Çağan'ı uyandırır. "Uyandım" denene kadar birkaç kez tekrar eder.

Hepsi tek bir arka plan iş parçacığında, saniyede bir tick() ile ilerler.
tick() içine zaman verilebildiği için testler beklemeden çalışır.
"""

from __future__ import annotations

import json
import random
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from brain import config
from brain.memory import save_json
from brain.robot import RobotError
from brain.tasks import DAY_KEYS, days_text, normalize_days, normalize_time

BREAK_LINES = [
    "Mola zamanı! Biraz kalk, su iç, gözlerini dinlendir.",
    "Süre doldu, harika çalıştın. Şimdi mola!",
    "Mola! Ekrandan uzaklaş, biraz esne.",
]
BACK_LINES = [
    "Mola bitti, hadi devam edelim!",
    "Tekrar başlıyoruz. Sen yaparsın!",
    "Mola bitti. Bir tur daha, odaklan!",
]
DONE_LINES = [
    "Bütün turları bitirdin, tebrikler! Bugünlük harika iş çıkardın.",
]
INTRUDER_LINE = "Merhaba! Bu oda Cancik tarafından korunuyor. Fotoğrafını Çağan'a gönderdim."


class Routines:
    def __init__(self, robot, vision=None, voice=None, telegram=None,
                 on_wake: Callable[[dict, int], None] | None = None, path: Path | None = None):
        self.robot = robot
        self.vision = vision
        self.voice = voice
        self.telegram = telegram
        self.on_wake = on_wake  # (alarm, kaçıncı tekrar) -> genelde ajana "uyandır" der
        self.path = Path(path or config.ROUTINES_FILE)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

        self.data = {"guard": False, "alarms": []}
        self.guard_since: datetime | None = None
        self.last_alert: datetime | None = None
        self.study: dict | None = None
        self.ringing: dict | None = None  # çalan alarm: {"alarm", "count", "next"}
        self.sunrise_level = -1
        self.load()

    # ------------------------------------------------------------------ dosya
    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            self.data.update({k: loaded[k] for k in ("guard", "alarms") if k in loaded})
        except (ValueError, OSError) as exc:
            print(f"[Rutinler] {self.path} okunamadı: {exc}")
        if self.data["guard"]:
            # program yeniden açıldıysa bekçi açık kalsın, ama Çağan'a çıkış süresi ver
            self.guard_since = datetime.now()

    def _save(self) -> None:
        save_json(self.path, self.data)

    # ------------------------------------------------------------------ yardımcılar
    def _say(self, text: str) -> None:
        if self.voice is not None:
            try:
                self.voice.speak(text)
            except Exception as exc:
                print(f"[Rutinler] Konuşamadım: {exc}")

    def _face(self, mood: str) -> None:
        try:
            self.robot.face(mood)
        except (RobotError, ValueError):
            pass

    def _light(self, mode: str, brightness: int | None = None) -> None:
        if brightness is not None:
            brightness = min(brightness, config.LIGHT_MAX_BRIGHTNESS)
        try:
            self.robot.light(mode, brightness)
        except (RobotError, ValueError):
            pass

    def _notify(self, text: str) -> None:
        if self.telegram is not None and self.telegram.enabled:
            try:
                self.telegram.send_message(text)
            except Exception as exc:
                print(f"[Rutinler] Telegram mesajı gitmedi: {exc}")

    def _photo(self) -> bytes | None:
        if self.vision is not None:
            jpeg = self.vision.latest_jpeg(config.GUARD_PHOTO_WIDTH)
            if jpeg:
                return jpeg
        try:
            return self.robot.capture_jpeg()
        except (RobotError, AttributeError):
            return None

    # ------------------------------------------------------------------ 1) oda bekçisi
    def set_guard(self, on: bool, now: datetime | None = None) -> str:
        now = now or datetime.now()
        with self._lock:
            self.data["guard"] = bool(on)
            self.guard_since = now if on else None
            self.last_alert = None
            self._save()
        if not on:
            return "Oda bekçisi kapandı."
        warn = "" if (self.telegram is not None and self.telegram.enabled) else (
            " UYARI: Telegram ayarlı değil, fotoğraf gönderemem (.env dosyasına bak).")
        if self.vision is None:
            warn += " UYARI: kamera kapalı, kimseyi göremem."
        return (f"Oda bekçisi açıldı. {config.GUARD_ARM_DELAY_S} saniye sonra izlemeye başlıyorum, "
                f"bu sürede odadan çık.{warn}")

    def guard_active(self, now: datetime | None = None) -> bool:
        now = now or datetime.now()
        return bool(self.data["guard"] and self.guard_since
                    and now >= self.guard_since + timedelta(seconds=config.GUARD_ARM_DELAY_S))

    def _tick_guard(self, now: datetime) -> None:
        if not self.guard_active(now) or self.vision is None:
            return
        if self.last_alert and now - self.last_alert < timedelta(seconds=config.GUARD_COOLDOWN_S):
            return
        scene = self.vision.latest_scene()
        if not (scene.is_fresh() and scene.has_label("person", config.GUARD_MIN_CONFIDENCE)):
            return
        self.last_alert = now
        print(f"[Bekçi] {now:%H:%M:%S} odada biri var!")
        self._face("surprised")
        jpeg = self._photo()
        caption = f"Cancik: odanda biri var! ({now:%d.%m.%Y %H:%M:%S})"
        sent = False
        if self.telegram is not None and self.telegram.enabled:
            try:
                if jpeg:
                    self.telegram.send_photo(jpeg, caption)
                else:
                    self.telegram.send_message(caption + " (fotoğraf alınamadı)")
                sent = True
            except Exception as exc:
                print(f"[Bekçi] Telegram'a gönderilemedi: {exc}")
        if config.GUARD_SPEAK and sent:
            self._say(INTRUDER_LINE)

    # ------------------------------------------------------------------ 2) ders molası
    def start_study(self, study_minutes: float = 25, break_minutes: float = 5, rounds: int = 4,
                    now: datetime | None = None) -> str:
        now = now or datetime.now()
        study_minutes = max(1.0, min(180.0, float(study_minutes)))
        break_minutes = max(1.0, min(60.0, float(break_minutes)))
        rounds = max(1, min(12, int(rounds)))
        with self._lock:
            self.study = {
                "study_min": study_minutes, "break_min": break_minutes, "rounds": rounds,
                "round": 1, "phase": "study", "ends": now + timedelta(minutes=study_minutes),
            }
        self._face("thinking")
        return (f"Ders zamanlayıcısı başladı: {rounds} tur, {study_minutes:g} dk ders + "
                f"{break_minutes:g} dk mola. İlk mola {self.study['ends']:%H:%M}'de.")

    def stop_study(self) -> str:
        with self._lock:
            was = self.study is not None
            self.study = None
        if was:
            self._face("neutral")
            self._light("signature")
            return "Ders zamanlayıcısı durduruldu."
        return "Zaten çalışan bir ders zamanlayıcısı yok."

    def study_status(self, now: datetime | None = None) -> str:
        now = now or datetime.now()
        s = self.study
        if not s:
            return "Ders zamanlayıcısı kapalı."
        left = max(0, int((s["ends"] - now).total_seconds() // 60))
        phase = "ders" if s["phase"] == "study" else "mola"
        return f"Tur {s['round']}/{s['rounds']}, şu an {phase}, yaklaşık {left} dk kaldı ({s['ends']:%H:%M})."

    def _tick_study(self, now: datetime) -> None:
        with self._lock:
            s = self.study
            if not s or now < s["ends"]:
                return
            if s["phase"] == "study":
                if s["round"] >= s["rounds"]:
                    self.study = None
                    event = "done"
                else:
                    s["phase"] = "break"
                    s["ends"] = now + timedelta(minutes=s["break_min"])
                    event = "break"
            else:
                s["phase"] = "study"
                s["round"] += 1
                s["ends"] = now + timedelta(minutes=s["study_min"])
                event = "back"
        if event == "break":
            self._face("happy")
            self._light("warm", 80)
            self._say(random.choice(BREAK_LINES))
        elif event == "back":
            self._face("thinking")
            self._light("signature")
            self._say(random.choice(BACK_LINES))
        else:
            self._face("happy")
            self._light("signature")
            self._say(random.choice(DONE_LINES))
            self._notify("Cancik: bugünkü ders turlarını bitirdin, tebrikler!")

    # ------------------------------------------------------------------ 3) sabah alarmı
    def add_alarm(self, time: str, days="all") -> dict:
        alarm = {"id": 0, "time": normalize_time(time), "days": normalize_days(days), "last_date": None}
        with self._lock:
            alarm["id"] = max((a["id"] for a in self.data["alarms"]), default=0) + 1
            self.data["alarms"].append(alarm)
            self._save()
        return alarm

    def delete_alarm(self, alarm_id: int) -> bool:
        with self._lock:
            before = len(self.data["alarms"])
            self.data["alarms"] = [a for a in self.data["alarms"] if a["id"] != int(alarm_id)]
            changed = len(self.data["alarms"]) != before
            if changed:
                self._save()
        return changed

    def alarms_text(self) -> str:
        alarms = self.data["alarms"]
        if not alarms:
            return "Kurulu alarm yok."
        return "\n".join(f"#{a['id']} {a['time']} ({days_text(a['days'])})" for a in alarms)

    def stop_alarm(self) -> str:
        with self._lock:
            was = self.ringing is not None
            self.ringing = None
            self.sunrise_level = -1
        if was:
            self._face("happy")
            self._light("signature")
            return "Alarm durdu. Günaydın!"
        return "Şu an çalan bir alarm yok."

    @staticmethod
    def _today_at(alarm: dict, now: datetime) -> datetime:
        hh, mm = map(int, alarm["time"].split(":"))
        return now.replace(hour=hh, minute=mm, second=0, microsecond=0)

    def _alarm_today(self, alarm: dict, now: datetime) -> bool:
        return alarm["days"] == "all" or DAY_KEYS[now.weekday()] in alarm["days"]

    def _tick_alarms(self, now: datetime) -> None:
        fire = None
        sunrise = None
        with self._lock:
            if self.ringing is None:
                for a in self.data["alarms"]:
                    if a.get("last_date") == now.date().isoformat() or not self._alarm_today(a, now):
                        continue
                    at = self._today_at(a, now)
                    lead = timedelta(minutes=config.WAKE_SUNRISE_MINUTES)
                    if at <= now <= at + timedelta(minutes=config.TASK_GRACE_MINUTES):
                        a["last_date"] = now.date().isoformat()
                        self._save()
                        self.ringing = {"alarm": dict(a), "count": 1,
                                        "next": now + timedelta(minutes=config.WAKE_REPEAT_MINUTES)}
                        fire = (dict(a), 1)
                        break
                    if config.WAKE_SUNRISE_MINUTES > 0 and at - lead <= now < at:
                        # gün doğumu: 0'dan maksimuma doğru 5 adımda artan sıcak ışık
                        progress = (now - (at - lead)) / lead
                        sunrise = min(4, int(progress * 5))
                        break
            else:
                r = self.ringing
                if now >= r["next"]:
                    if r["count"] >= config.WAKE_REPEAT_COUNT:
                        self.ringing = None
                        self.sunrise_level = -1
                    else:
                        r["count"] += 1
                        r["next"] = now + timedelta(minutes=config.WAKE_REPEAT_MINUTES)
                        fire = (dict(r["alarm"]), r["count"])
        if sunrise is not None and sunrise != self.sunrise_level:
            self.sunrise_level = sunrise
            self._light("warm", int(config.LIGHT_MAX_BRIGHTNESS * (sunrise + 1) / 5))
        if fire is not None:
            alarm, count = fire
            self._face("happy")
            self._light("warm", config.LIGHT_MAX_BRIGHTNESS)
            if self.on_wake is not None:
                self.on_wake(alarm, count)
            else:
                self._say("Günaydın! Uyanma zamanı.")

    # ------------------------------------------------------------------ durum + döngü
    def status_text(self, now: datetime | None = None) -> str:
        now = now or datetime.now()
        guard = "kapalı"
        if self.data["guard"]:
            guard = "açık, izliyor" if self.guard_active(now) else "açık, birazdan izlemeye başlayacak"
        lines = [f"Oda bekçisi: {guard}.", self.study_status(now),
                 f"Alarmlar: {self.alarms_text()}"]
        if self.ringing:
            lines.append("Şu an bir alarm çalıyor (Çağan 'uyandım' diyene kadar tekrar eder).")
        return " ".join(lines)

    def tick(self, now: datetime | None = None) -> None:
        now = now or datetime.now()
        for step in (self._tick_guard, self._tick_study, self._tick_alarms):
            try:
                step(now)
            except Exception as exc:
                print(f"[Rutinler] {step.__name__} hata: {exc}")

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="routines", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(1.0):
            self.tick()
