"""Cancik'i başlat.

Kullanım (software/ klasöründen):
    python -m brain.main               # gerçek robotla
    python -m brain.main --no-robot    # robot yokken: sahte robot + bilgisayar kamerası
    python -m brain.main --voice       # Enter'a basıp sesle konuş
    python -m brain.main --show        # kamera penceresini göster
"""

from __future__ import annotations

import argparse
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

# "python brain/main.py" şeklinde çalıştırılırsa da 'brain' paketini bulabilsin
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from brain import config  # noqa: E402
from brain.agent import CancikAgent  # noqa: E402
from brain.memory import Memory  # noqa: E402
from brain.places import Places  # noqa: E402
from brain.robot import FakeRobot, RobotClient, RobotError  # noqa: E402
from brain.routines import Routines  # noqa: E402
from brain.tasks import Scheduler, TaskStore  # noqa: E402
from brain.telegram import Telegram, TelegramError  # noqa: E402
from brain.vision import Vision  # noqa: E402
from brain.voice import Voice  # noqa: E402

HELP = """Komutlar:
  /status  robotun durumu ve kameranın gördükleri
  /places  bilinen yerler
  /ogren   odayı öğren (robot yerinde dönüp yerleri kendisi bulur)
  /tasks   zamanlanmış görevler
  /guard on|off          oda bekçisini aç/kapat
  /study [ders] [mola] [tur]   ders zamanlayıcısı (ör. /study 25 5 4), /study stop
  /alarm SS:DD           her gün sabah alarmı kur, /alarm ile listele
  /uyandim               çalan alarmı sustur
  /rutin                 bekçi, ders ve alarm durumu
  /help    bu yardım
  /quit    çıkış"""


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Cancik robotunun beyni")
    p.add_argument("--no-robot", action="store_true", help="sahte robot + bilgisayar kamerası ile test et")
    p.add_argument("--host", default=None, help=f"robot adresi (varsayılan {config.ROBOT_HOST})")
    p.add_argument("--webcam", type=int, default=None, help="--no-robot modunda kamera numarası")
    p.add_argument("--no-camera", action="store_true", help="kamerayı hiç kullanma")
    p.add_argument("--no-yolo", action="store_true", help="YOLO nesne tanımayı kapat (sadece ArUco)")
    p.add_argument("--show", action="store_true", help="kamera penceresini göster (q ile kapanır)")
    p.add_argument("--voice", action="store_true", help="boş Enter = mikrofondan dinle (faster-whisper)")
    p.add_argument("--mute", action="store_true", help="sesli konuşma, sadece yazı")
    p.add_argument("--audio", choices=["robot", "laptop"], default=None,
                   help=f"ses nereden çıksın (varsayılan {config.AUDIO_OUTPUT})")
    return p.parse_args(argv)


def checkin_message(scene) -> str | None:
    """Kamerada insan varsa ajana gidecek hal hatır mesajı; yoksa None.
    Oda karanlıksa bunu da ipucu olarak ekler, ışık açıp açmamaya Claude karar verir."""
    if not (scene.is_fresh() and scene.has_label("person", 0.5)):
        return None
    message = (
        "[Sistem] Hal hatır sorma zamanı. Kamerada bir insan görüyorum, muhtemelen Çağan. "
        "Ona çok kısa ve sevimli bir şekilde nasıl olduğunu sor ya da küçük bir öneride bulun. "
        "Dırdır etme."
    )
    if scene.is_dark():
        message += (
            f" İpucu: oda karanlık görünüyor (aydınlık {scene.brightness:.0f}/255). "
            "Gerekirse yumuşak bir sıcak ışık açmayı önerebilir ya da açabilirsin."
        )
    return message


class App:
    def __init__(self, args):
        self.args = args
        self.stop_event = threading.Event()

        # --- robot ---
        if args.no_robot:
            print("[Cancik] Sahte robot modu: hareketler sadece ekrana yazılacak.")
            self.robot = FakeRobot()
            camera_source = config.WEBCAM_INDEX if args.webcam is None else args.webcam
        else:
            self.robot = RobotClient(args.host)
            camera_source = self.robot.stream_url
            try:
                st = self.robot.status()
                print(f"[Cancik] Robota bağlandım: {st.get('ip')} (ruh hali: {st.get('mood')})")
            except RobotError as exc:
                print(f"[Cancik] UYARI: {exc}\n          Yine de başlıyorum; robot açılınca komutlar çalışır.")

        # --- yerler ve görme (YOLO-World öğrenilen yerleri arar) ---
        self.places = Places()
        self.vision = None
        if not args.no_camera:
            self.vision = Vision(camera_source, use_yolo=not args.no_yolo, show=args.show,
                                 classes_provider=self.places.queries)

        # --- hafıza, görevler, ses, ajan ---
        self.memory = Memory()
        self.tasks = TaskStore()
        self.voice = Voice(self.robot, output=args.audio, enabled=not args.mute, listen_enabled=args.voice)
        self.telegram = Telegram()
        if not self.telegram.enabled:
            print("[Cancik] Telegram ayarlı değil: bekçi fotoğraf gönderemez (brain/telegram.py'ye bak).")
        self.routines = Routines(self.robot, self.vision, self.voice, self.telegram, on_wake=self.on_wake)
        self.agent = CancikAgent(self.robot, self.vision, self.places, self.memory, self.tasks, self.voice,
                                 routines=self.routines, telegram=self.telegram)
        self.scheduler = Scheduler(self.tasks, self.on_task_due)

    # ------------------------------------------------------------------ olaylar
    def say_reply(self, reply: str) -> None:
        self.voice.speak(reply)

    def on_task_due(self, task: dict) -> None:
        print(f"\n[Görev #{task['id']}] {task['instruction']}")
        reply = self.agent.chat(
            f"[Sistem] Zamanlanmış görev #{task['id']} ({task['time']}) zamanı geldi. "
            f"Talimat: {task['instruction']}"
        )
        self.say_reply(reply)

    def on_wake(self, alarm: dict, count: int) -> None:
        print(f"\n[Alarm #{alarm['id']}] {alarm['time']} ({count}. deneme)")
        reply = self.agent.chat(
            f"[Sistem] Sabah alarmı #{alarm['id']} ({alarm['time']}) çaldı, bu {count}. deneme. "
            "Çağan'ı uyandır: kısa ve neşeli bir günaydın de, saati ve varsa bugünkü görevlerini söyle. "
            "Sonraki denemelerde biraz daha ısrarcı ol ama kibar kal. "
            "Çağan 'uyandım' derse wake_alarm action=stop kullanacaksın."
        )
        self.say_reply(reply)

    def on_telegram(self, text: str) -> None:
        """Telefondan gelen mesaj. Kısa komutlar doğrudan çalışır, gerisi Claude'a gider."""
        print(f"\n[Telegram] {text}")
        cmd = text.split()[0].lower().split("@")[0]
        if cmd in ("/start", "/help"):
            reply = ("Komutlar: /guard_on, /guard_off, /photo, /status, /uyandim. "
                     "Başka her şeyi normal yaz, Cancik cevap verir.")
        elif cmd == "/guard_on":
            reply = self.routines.set_guard(True)
        elif cmd == "/guard_off":
            reply = self.routines.set_guard(False)
        elif cmd == "/uyandim":
            reply = self.routines.stop_alarm()
        elif cmd == "/status":
            reply = self.routines.status_text()
        elif cmd == "/photo":
            jpeg = self.vision.latest_jpeg(1024) if self.vision else None
            if jpeg:
                self.telegram.send_photo(jpeg, "Cancik: şu an gördüğüm bu.")
                return
            reply = "Şu an kameradan görüntü alamıyorum."
        else:
            reply = self.agent.chat(f"[Telegram] {text}")
        self.telegram.send_message(reply)

    def _safe_telegram(self, text: str) -> None:
        try:
            self.on_telegram(text)
        except TelegramError as exc:
            print(f"[Telegram] Cevap gönderilemedi: {exc}")

    def checkin_loop(self) -> None:
        """Her CHECKIN_MINUTES dakikada bir: kamerada insan görürsek kısa bir hal hatır sor."""
        if self.memory.last_checkin() is None:
            self.memory.set_checkin()  # açılır açılmaz soru sormasın
        interval = timedelta(minutes=config.CHECKIN_MINUTES)
        while not self.stop_event.wait(60):
            last = self.memory.last_checkin() or datetime.min
            if datetime.now() - last < interval or self.vision is None:
                continue
            message = checkin_message(self.vision.latest_scene())
            if message is None:
                continue
            self.memory.set_checkin()
            print("\n[Hal hatır zamanı]")
            self.say_reply(self.agent.chat(message))

    # ------------------------------------------------------------------ komutlar
    def handle_command(self, line: str) -> bool:
        """'/' ile başlayan komutları çalıştır. Çıkış istenirse False döndür."""
        cmd = line.split()[0].lower()
        if cmd in ("/quit", "/exit", "/q"):
            return False
        if cmd == "/status":
            try:
                print(f"Robot: {self.robot.status()}")
            except RobotError as exc:
                print(f"Robot: {exc}")
            if self.vision:
                if self.vision.last_error:
                    print(f"Kamera: {self.vision.last_error}")
                print(self.vision.latest_scene().to_text(self.places.marker_names(),
                                                         self.places.label_names()))
            print(f"Ses çıkışı: {self.voice.output}")
        elif cmd == "/places":
            print(f"Yerler: {self.places.describe()}  (dosya: {self.places.path})")
        elif cmd in ("/ogren", "/öğren"):
            self.say_reply(self.agent.chat(
                "[Sistem] Çağan odayı öğrenmeni istedi. learn_room aracını kullan, "
                "sonra öğrendiğin yerleri kısaca söyle."
            ))
        elif cmd == "/tasks":
            print(self.tasks.list_text())
        elif cmd == "/guard":
            parts = line.split()
            on = len(parts) < 2 or parts[1].lower() in ("on", "ac", "aç", "1")
            print(self.routines.set_guard(on))
        elif cmd == "/study":
            parts = line.split()[1:]
            if parts and parts[0].lower() in ("stop", "dur"):
                print(self.routines.stop_study())
            elif parts and parts[0].lower() == "status":
                print(self.routines.study_status())
            else:
                try:
                    nums = [float(x) for x in parts[:3]]
                except ValueError:
                    print("Örnek: /study 25 5 4")
                    return True
                defaults = [25, 5, 4]
                nums += defaults[len(nums):]
                print(self.routines.start_study(nums[0], nums[1], int(nums[2])))
        elif cmd == "/alarm":
            parts = line.split()[1:]
            if parts:
                try:
                    a = self.routines.add_alarm(parts[0], parts[1] if len(parts) > 1 else "all")
                    print(f"Alarm #{a['id']} kuruldu: {a['time']}")
                except ValueError as exc:
                    print(exc)
            else:
                print(self.routines.alarms_text())
        elif cmd in ("/uyandim", "/uyandım"):
            print(self.routines.stop_alarm())
        elif cmd == "/rutin":
            print(self.routines.status_text())
        else:
            print(HELP)
        return True

    def repl(self) -> None:
        print("\nCancik hazır! Bir şey yaz" + (" ya da konuşmak için boş Enter'a bas" if self.args.voice else "")
              + ". /help ile komutları gör.\n")
        while not self.stop_event.is_set():
            try:
                line = input("Sen: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line and self.args.voice:
                line = self.voice.listen()
            if not line:
                continue
            if line.startswith("/"):
                if not self.handle_command(line):
                    break
                continue
            try:
                self.robot.face("thinking")
            except (RobotError, ValueError):
                pass
            reply = self.agent.chat(line)
            self.say_reply(reply)
        self.stop_event.set()

    # ------------------------------------------------------------------ çalıştır
    def run(self) -> None:
        if self.vision:
            self.vision.start()
        self.scheduler.start()
        self.routines.start()
        self.telegram.start_polling(self._safe_telegram)
        threading.Thread(target=self.checkin_loop, name="checkin", daemon=True).start()
        try:
            if self.args.show and self.vision:
                # pencere ana iş parçacığında olmalı (macOS), sohbet arka planda çalışsın
                threading.Thread(target=self.repl, name="repl", daemon=True).start()
                self.vision.show_loop(lambda: not self.stop_event.is_set())
                if not self.stop_event.is_set():
                    print("[Cancik] Pencere kapandı; sohbete devam edebilirsin (/quit ile çık).")
                    self.stop_event.wait()
            else:
                self.repl()
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        self.stop_event.set()
        self.scheduler.stop()
        self.routines.stop()
        self.telegram.stop()
        try:
            self.robot.stop()  # güvenlik: çıkarken motorları durdur
        except (RobotError, ValueError):
            pass
        if self.vision:
            self.vision.stop()
        self.voice.close()
        print("Görüşürüz!")


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        app = App(args)
    except RuntimeError as exc:  # ör. API anahtarı yok
        print(f"[Cancik] {exc}")
        return 1
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
