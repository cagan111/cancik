"""Ses: Türkçe konuşma (edge-tts) ve isteğe bağlı dinleme (faster-whisper).

Konuşma iki yerden çıkabilir:
- "robot": mp3 bilgisayarda üretilir, küçük bir web sunucusundan robota verilir,
  robot /play ile kendi hoparlöründen çalar.
- "laptop": mp3 bilgisayarın hoparlöründen çalınır (pygame).
Robot çalamazsa otomatik olarak bilgisayara geçilir; o da olmazsa sadece yazı basılır.
"""

from __future__ import annotations

import asyncio
import functools
import os
import socket
import threading
import time
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

from brain import config
from brain.robot import FakeRobot, RobotError

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")  # pygame'in reklam yazısını gizle


def lan_ip(target: str | None = None) -> str:
    """Bilgisayarın yerel ağ IP'si. UDP soketi 'bağlanır' ama hiç paket göndermez;
    işletim sistemi hangi ağ kartını seçtiyse onun adresini öğreniriz."""
    for host in (target, "8.8.8.8"):
        if not host:
            continue
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((host, 80))
                return s.getsockname()[0]
        except OSError:
            continue
    return "127.0.0.1"


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # her istekte ekrana yazmasın
        pass


class AudioServer:
    """TTS klasörünü yerel ağa sunan minik web sunucusu (robot mp3'ü buradan indirir)."""

    def __init__(self, directory: Path, port: int):
        self.directory = Path(directory)
        self.port = port
        self._server: ThreadingHTTPServer | None = None

    @property
    def running(self) -> bool:
        return self._server is not None

    def start(self) -> None:
        if self._server:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        handler = functools.partial(_QuietHandler, directory=str(self.directory))
        self._server = ThreadingHTTPServer(("0.0.0.0", self.port), handler)
        self.port = self._server.server_address[1]  # port 0 verildiyse işletim sisteminin seçtiği port
        threading.Thread(target=self._server.serve_forever, name="audio-server", daemon=True).start()

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


class Voice:
    def __init__(self, robot=None, output: str | None = None, voice: str | None = None,
                 enabled: bool | None = None, listen_enabled: bool = False):
        self.robot = robot
        self.voice = voice or config.TTS_VOICE
        self.enabled = config.TTS_ENABLED if enabled is None else enabled
        self.listen_enabled = listen_enabled
        self.output = (output or config.AUDIO_OUTPUT).lower()
        # sahte robotun hoparlörü yok: her zaman bilgisayardan çal
        if robot is None or isinstance(robot, FakeRobot) or not hasattr(robot, "play"):
            self.output = "laptop"
        self.tts_dir = Path(config.TTS_DIR)
        self.server = AudioServer(self.tts_dir, config.AUDIO_SERVER_PORT)
        self._lock = threading.Lock()  # iki cümle aynı anda okunmasın
        self._mixer_ready = False
        self._warned_tts = False
        self._whisper = None
        self._laptop_ip: str | None = None

    # ------------------------------------------------------------------ konuşma
    def speak(self, text: str) -> str:
        """Metni sesli oku. Nereden çaldığını döndürür: 'robot', 'laptop' ya da 'text'."""
        text = (text or "").strip()
        if not text:
            return "text"
        print(f"Cancik: {text}")
        if not self.enabled:
            return "text"
        with self._lock:
            try:
                mp3 = self._synthesize(text)
            except Exception as exc:
                if not self._warned_tts:
                    print(f"[Ses] Konuşma sesi üretilemedi (internet var mı?), sadece yazıyla devam: {exc}")
                    self._warned_tts = True
                return "text"
            try:
                if self.output == "robot" and self._play_on_robot(mp3):
                    return "robot"
                if self._play_on_laptop(mp3):
                    return "laptop"
                return "text"
            finally:
                self._cleanup_old_files()

    def _synthesize(self, text: str) -> Path:
        """edge-tts ile mp3 üret (internet gerekir)."""
        import edge_tts

        self.tts_dir.mkdir(parents=True, exist_ok=True)
        path = self.tts_dir / f"say_{uuid.uuid4().hex[:10]}.mp3"
        asyncio.run(edge_tts.Communicate(text, self.voice).save(str(path)))
        return path

    def _audio_url(self, mp3: Path) -> str:
        if self._laptop_ip is None:
            robot_ip = None
            try:
                robot_ip = self.robot.status().get("ip")  # robota giden ağ kartını seçmek için
            except Exception:
                pass
            self._laptop_ip = lan_ip(robot_ip)
        return f"http://{self._laptop_ip}:{self.server.port}/{quote(mp3.name)}"

    def _play_on_robot(self, mp3: Path) -> bool:
        """Robotun hoparlöründen çal ve bitmesini bekle. Olmazsa False döndür (bilgisayara geçilir)."""
        try:
            self.server.start()
            result = self.robot.play(self._audio_url(mp3))
        except (RobotError, OSError) as exc:
            print(f"[Ses] Robot hoparlörü kullanılamadı, bilgisayardan çalıyorum: {exc}")
            return False
        if not result.get("ok"):
            reason = result.get("reason", "bilinmeyen sebep")
            print(f"[Ses] Robot çalamadı ({reason}), bilgisayardan çalıyorum.")
            if reason == "no_speaker":
                self.output = "laptop"  # hoparlör yoksa bir daha deneme
            return False
        self._wait_robot_silent()
        return True

    def _wait_robot_silent(self) -> None:
        """Robot 'speaking' bayrağını kapatana kadar bekle (en fazla ROBOT_SPEAK_TIMEOUT_S)."""
        started = time.time()
        seen_speaking = False
        while time.time() - started < config.ROBOT_SPEAK_TIMEOUT_S:
            try:
                speaking = bool(self.robot.status().get("speaking"))
            except RobotError:
                return
            if speaking:
                seen_speaking = True
            elif seen_speaking or time.time() - started > 3:
                return  # konuşma bitti (ya da hiç başlamadı, çok kısaydı)
            time.sleep(0.3)
        print("[Ses] Robot konuşmayı zamanında bitirmedi, devam ediyorum.")

    def _play_on_laptop(self, mp3: Path) -> bool:
        try:
            import pygame

            if not self._mixer_ready:
                pygame.mixer.init()
                self._mixer_ready = True
            pygame.mixer.music.load(str(mp3))
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                time.sleep(0.05)
            pygame.mixer.music.unload()  # Windows'ta dosya kilidi kalksın
            return True
        except Exception as exc:
            if not self._warned_tts:
                print(f"[Ses] Bilgisayarda çalınamadı, sadece yazıyla devam: {exc}")
                self._warned_tts = True
            return False

    def _cleanup_old_files(self, keep: int = 10) -> None:
        """Eski mp3'leri sil (robot hâlâ indiriyor olabilir diye son birkaçı kalsın)."""
        try:
            files = sorted(self.tts_dir.glob("say_*.mp3"), key=lambda p: p.stat().st_mtime)
            for old in files[:-keep]:
                old.unlink(missing_ok=True)
        except OSError:
            pass

    def close(self) -> None:
        self.server.stop()

    # ------------------------------------------------------------------ dinleme
    def listen(self) -> str:
        """Mikrofondan birkaç saniye dinle ve yazıya çevir. Olmazsa klavyeden sor."""
        if self.listen_enabled:
            try:
                return self._listen_whisper()
            except ImportError:
                print("[Ses] faster-whisper / sounddevice kurulu değil, yazarak devam et.")
                self.listen_enabled = False
            except Exception as exc:
                print(f"[Ses] Dinleme hatası: {exc}")
        return input("Sen (yaz): ").strip()

    def _listen_whisper(self) -> str:
        import sounddevice as sd
        from faster_whisper import WhisperModel

        if self._whisper is None:
            print("[Ses] Konuşma tanıma modeli yükleniyor (ilk sefer biraz sürer)...")
            self._whisper = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
        rate = 16000
        print(f"[Dinliyorum... {config.LISTEN_SECONDS:.0f} saniye]")
        audio = sd.rec(int(config.LISTEN_SECONDS * rate), samplerate=rate, channels=1, dtype="float32")
        sd.wait()
        segments, _ = self._whisper.transcribe(audio.flatten(), language="tr")
        text = " ".join(s.text.strip() for s in segments).strip()
        print(f"Sen (ses): {text or '(bir şey duyamadım)'}")
        return text
