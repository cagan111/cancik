"""Cancik'in tüm ayarları tek yerde.

Her ayar önce ortam değişkeninden (veya software/.env dosyasından) okunur,
yoksa buradaki varsayılan değer kullanılır.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# software/ klasörü (bu dosya software/brain/config.py içinde)
SOFTWARE_DIR = Path(__file__).resolve().parent.parent

# .env dosyasını yükle (API anahtarı burada durur, asla ekrana yazdırma!)
load_dotenv(SOFTWARE_DIR / ".env")


def _str(name: str, default: str) -> str:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "evet", "on")


# --- Dosyalar ---
DATA_DIR = Path(_str("CANCIK_DATA_DIR", str(SOFTWARE_DIR / "data")))
PLACES_FILE = DATA_DIR / "places.json"
MEMORY_FILE = DATA_DIR / "memory.json"
TASKS_FILE = DATA_DIR / "tasks.json"
ROUTINES_FILE = DATA_DIR / "routines.json"

# --- Robot bağlantısı ---
ROBOT_HOST = _str("ROBOT_HOST", "cancik.local")
ROBOT_PORT = _int("ROBOT_PORT", 80)  # /status, /move, /face
CAMERA_PORT = _int("CAMERA_PORT", 81)  # /stream, /capture
HTTP_TIMEOUT_S = _float("HTTP_TIMEOUT_S", 3.0)

# --- Hareket ---
DEFAULT_SPEED = _int("DEFAULT_SPEED", 180)  # 0-255
TURN_SPEED = _int("TURN_SPEED", 160)
MAX_MOVE_MS = 5000  # firmware bundan uzun hareket kabul etmiyor
DRIVE_CHUNK_MS = _int("DRIVE_CHUNK_MS", 1000)  # ileri sürüşü kısa parçalara böl (engel kontrolü için)
MOVE_SETTLE_S = _float("MOVE_SETTLE_S", 0.15)  # hareket bitince kısa bekleme

# KALİBRASYON (önemli!):
# TURN_MS_PER_DEG: TURN_SPEED hızında 1 derece dönmek kaç milisaniye sürüyor?
#   Nasıl ölçülür: /move?dir=right&speed=160&ms=2000 gönder, robotun kaç derece
#   döndüğünü yere yapıştırdığın bantla ölç. TURN_MS_PER_DEG = 2000 / ölçülen_derece
# DRIVE_MS_PER_CM: DEFAULT_SPEED hızında 1 cm gitmek kaç milisaniye sürüyor?
#   Nasıl ölçülür: /move?dir=forward&speed=180&ms=2000 gönder, gittiği yolu cetvelle
#   ölç. DRIVE_MS_PER_CM = 2000 / ölçülen_cm
# Hız ayarını değiştirirsen yeniden ölçmen gerekir. Pil azaldıkça da biraz değişir.
TURN_MS_PER_DEG = _float("TURN_MS_PER_DEG", 6.0)
DRIVE_MS_PER_CM = _float("DRIVE_MS_PER_CM", 40.0)

# --- Claude ---
CLAUDE_MODEL = _str("CLAUDE_MODEL", "claude-haiku-5-5")
MAX_TOKENS = _int("MAX_TOKENS", 1024)
MAX_AGENT_STEPS = _int("MAX_AGENT_STEPS", 8)  # bir cevapta en fazla kaç tur araç kullanımı
HISTORY_MESSAGES = _int("HISTORY_MESSAGES", 20)  # sohbet geçmişinde tutulacak mesaj sayısı
CAMERA_IMAGE_MAX_WIDTH = _int("CAMERA_IMAGE_MAX_WIDTH", 640)  # Claude'a giden fotoğraf boyutu

# --- Görme ---
YOLO_MODEL = _str("YOLO_MODEL", "yolo11n.pt")
YOLO_EVERY_N = _int("YOLO_EVERY_N", 5)  # her N karede bir YOLO çalıştır (bilgisayar yorulmasın)
YOLO_CONFIDENCE = _float("YOLO_CONFIDENCE", 0.45)
CAMERA_HFOV_DEG = _float("CAMERA_HFOV_DEG", 62.0)  # kameranın yatay görüş açısı (OV2640 ~ 60-66)
# YOLO-World: "door", "desk" gibi İSTEDİĞİMİZ kelimeleri arayabilen dedektör (işaret gerekmez).
# Kurulamazsa normal YOLO'ya geçilir. Sınıf listesi = aşağıdaki temel sınıflar + öğrenilen yerler.
USE_YOLO_WORLD = _bool("USE_YOLO_WORLD", True)
YOLO_WORLD_MODEL = _str("YOLO_WORLD_MODEL", "yolov8s-worldv2.pt")
WORLD_BASE_CLASSES = [c.strip() for c in _str(
    "WORLD_BASE_CLASSES", "person,cat,dog,chair,laptop,cup,bottle,book,cell phone,backpack"
).split(",") if c.strip()]
SCENE_MAX_AGE_S = _float("SCENE_MAX_AGE_S", 3.0)  # bundan eski görüntü "bayat" sayılır
WEBCAM_INDEX = _int("WEBCAM_INDEX", 0)  # --no-robot modunda dizüstü kamerası

# --- İşaretçiye (ArUco) gitme ---
# işaret görüntü genişliğinin bu kadarını kaplarsa "vardım". 10 cm'lik işaretle ~40 cm kala durur;
# daha yakına gitsin istersen büyüt (ör. 0.35), daha uzakta dursun istersen küçült.
MARKER_ARRIVE_SIZE = _float("MARKER_ARRIVE_SIZE", 0.22)
MARKER_CENTER_TOL = _float("MARKER_CENTER_TOL", 0.15)  # -1..1 ölçeğinde "ortada" sayılma payı
SEARCH_STEP_DEG = _float("SEARCH_STEP_DEG", 30.0)
APPROACH_STEP_CM = _float("APPROACH_STEP_CM", 10.0)
APPROACH_MAX_STEPS = _int("APPROACH_MAX_STEPS", 30)
VISION_SETTLE_S = _float("VISION_SETTLE_S", 0.6)  # hareketten sonra yeni kare için bekleme

# --- İşaretsiz yer bulma (varsayılan yöntem) ---
PLACE_IMAGES_DIR_NAME = "place_images"  # data/ içinde yerlerin küçük referans fotoğrafları
PLACE_THUMB_WIDTH = _int("PLACE_THUMB_WIDTH", 320)
PLACE_ARRIVE_SIZE = _float("PLACE_ARRIVE_SIZE", 0.45)  # nesne kutusu görüntünün bu kadarını kaplarsa "vardım"
PLACE_ARRIVE_MM = _int("PLACE_ARRIVE_MM", 300)  # ya da mesafe sensörü bundan yakın derse "vardım"
ORB_MIN_GOOD = _int("ORB_MIN_GOOD", 15)  # referans fotoğrafla en az bu kadar iyi eşleşme = "buldum"
ORB_RATIO = _float("ORB_RATIO", 0.75)  # Lowe oran testi (küçük = daha seçici)
LEARN_VIEWS = _int("LEARN_VIEWS", 8)  # oda turunda kaç yöne bakılacak (8 x 45 derece)
LEARN_IMAGE_WIDTH = _int("LEARN_IMAGE_WIDTH", 320)  # tur fotoğrafları Claude'a bu genişlikte gider

# --- Ses ---
TTS_ENABLED = _bool("TTS_ENABLED", True)
TTS_VOICE = _str("TTS_VOICE", "tr-TR-EmelNeural")  # erkek ses: tr-TR-AhmetNeural
# Ses nereden çıksın? "robot" = robotun hoparlörü, "laptop" = bilgisayarın hoparlörü.
# Robot modunda mp3 dosyası bilgisayarda küçük bir web sunucusundan robota verilir.
AUDIO_OUTPUT = _str("AUDIO_OUTPUT", "robot").lower()
AUDIO_SERVER_PORT = _int("AUDIO_SERVER_PORT", 8765)
ROBOT_VOLUME = _int("ROBOT_VOLUME", 8)  # 0-21 (firmware zaten MAX_VOLUME ile sinirlar)
ROBOT_SPEAK_TIMEOUT_S = _float("ROBOT_SPEAK_TIMEOUT_S", 30.0)  # robot konuşmayı bitirmezse en fazla bu kadar bekle
TTS_DIR = DATA_DIR / "tts"
WHISPER_MODEL = _str("WHISPER_MODEL", "small")
LISTEN_SECONDS = _float("LISTEN_SECONDS", 5.0)

# --- Işık (8 LED) ---
LIGHT_DARK_THRESHOLD = _int("LIGHT_DARK_THRESHOLD", 40)  # ortalama parlaklık (0-255) bunun altındaysa oda "karanlık"
LIGHT_MAX_BRIGHTNESS = _int("LIGHT_MAX_BRIGHTNESS", 120)  # Çağan'ın gözünü almasın diye üst sınır
LIGHT_SCAN_WHILE_THINKING = _bool("LIGHT_SCAN_WHILE_THINKING", True)  # uzun işlerde yeşil tarama ışığı

# --- Hafıza, görevler, hal hatır sorma ---
MEMORY_MAX_NOTES = _int("MEMORY_MAX_NOTES", 40)
MEMORY_PROMPT_NOTES = _int("MEMORY_PROMPT_NOTES", 10)
TASK_CHECK_SECONDS = _float("TASK_CHECK_SECONDS", 20.0)
TASK_GRACE_MINUTES = _int("TASK_GRACE_MINUTES", 30)  # bu kadar geç kalmış görev artık çalışmaz
CHECKIN_MINUTES = _int("CHECKIN_MINUTES", 120)

# --- Telegram (bkz. brain/telegram.py) ---
TELEGRAM_BOT_TOKEN = _str("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = _str("TELEGRAM_CHAT_ID", "")

# --- Oda bekçisi ---
GUARD_ARM_DELAY_S = _int("GUARD_ARM_DELAY_S", 60)  # açtıktan sonra odadan çıkman için süre
GUARD_COOLDOWN_S = _int("GUARD_COOLDOWN_S", 60)  # iki fotoğraf arasında en az bu kadar bekle
GUARD_MIN_CONFIDENCE = _float("GUARD_MIN_CONFIDENCE", 0.55)
GUARD_PHOTO_WIDTH = _int("GUARD_PHOTO_WIDTH", 1024)
GUARD_SPEAK = _bool("GUARD_SPEAK", True)  # gelen kişiye "fotoğrafını gönderdim" desin mi?

# --- Sabah alarmı ---
WAKE_SUNRISE_MINUTES = _int("WAKE_SUNRISE_MINUTES", 10)  # alarmdan önce ışık yavaşça açılır (0 = kapalı)
WAKE_REPEAT_MINUTES = _int("WAKE_REPEAT_MINUTES", 3)  # "uyandım" denmezse kaç dakikada bir tekrar
WAKE_REPEAT_COUNT = _int("WAKE_REPEAT_COUNT", 4)  # en fazla kaç kez uyandırmaya çalışsın
