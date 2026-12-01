"""Robotla HTTP üzerinden konuşan küçük istemci (ve donanım gelmeden test için FakeRobot)."""

from __future__ import annotations

import time

import requests

from brain import config

DIRECTIONS = ("forward", "backward", "left", "right", "stop")
MOODS = ("neutral", "happy", "sad", "surprised", "sleepy", "thinking")
LOOKS = ("center", "left", "right", "up", "down")
# signature = Cancik'in imzası: yavaş "nefes alan" zümrüt yeşili ışık (boşta varsayılan)
# scan = yeşil tarayıcı (düşünürken), warm = sıcak sarı oda ışığı
LIGHT_MODES = ("off", "white", "warm", "color", "mood", "signature", "scan")


def light_params(mode: str, brightness: int | None = None, rgb: tuple[int, int, int] | None = None) -> dict:
    """/light için parametreleri hazırla ve kontrol et (gerçek ve sahte robot ortak kullanır)."""
    if mode not in LIGHT_MODES:
        raise ValueError(f"Geçersiz ışık modu: {mode}. Seçenekler: {', '.join(LIGHT_MODES)}")
    params: dict = {"mode": mode}
    if brightness is not None:
        params["brightness"] = _clamp(brightness, 0, 255)
    if rgb is not None:
        params["r"], params["g"], params["b"] = (_clamp(c, 0, 255) for c in rgb)
    elif mode == "color":
        raise ValueError("color modu için bir renk (r, g, b) gerekli.")
    return params


class RobotError(Exception):
    """Robota ulaşılamadı ya da robot anlamsız bir cevap verdi."""


def _clamp(value: float, low: int, high: int) -> int:
    return int(max(low, min(high, round(value))))


class RobotClient:
    """Gerçek robot. Tüm istekler kısa zaman aşımıyla yapılır, robot kapalıysa program donmaz."""

    def __init__(self, host: str | None = None, timeout: float | None = None):
        self.host = host or config.ROBOT_HOST
        self.timeout = timeout if timeout is not None else config.HTTP_TIMEOUT_S
        self.base_url = f"http://{self.host}:{config.ROBOT_PORT}"
        self.camera_url = f"http://{self.host}:{config.CAMERA_PORT}"
        self._session = requests.Session()

    @property
    def stream_url(self) -> str:
        return f"{self.camera_url}/stream"

    # --- temel istek ---
    def _get_json(self, path: str, params: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        try:
            resp = self._session.get(url, params=params, timeout=self.timeout)
            resp.raise_for_status()
            return resp.json()
        except requests.Timeout as exc:
            raise RobotError(f"Robot cevap vermedi (zaman aşımı): {url}") from exc
        except requests.ConnectionError as exc:
            raise RobotError(
                f"Robota bağlanılamadı ({self.host}). Robot açık mı, aynı Wi-Fi'da mı?"
            ) from exc
        except requests.HTTPError as exc:
            raise RobotError(f"Robot hata döndürdü: HTTP {resp.status_code}") from exc
        except ValueError as exc:
            raise RobotError("Robotun cevabı JSON değil.") from exc

    # --- API ---
    def status(self) -> dict:
        return self._get_json("/status")

    def move(self, direction: str, speed: int | None = None, ms: int = 0) -> dict:
        """Ham hareket komutu. left/right yerinde döner. Robot ms sonra kendisi durur."""
        if direction not in DIRECTIONS:
            raise ValueError(f"Geçersiz yön: {direction}. Seçenekler: {', '.join(DIRECTIONS)}")
        speed = config.DEFAULT_SPEED if speed is None else speed
        params = {
            "dir": direction,
            "speed": _clamp(speed, 0, 255),
            "ms": _clamp(ms, 0, config.MAX_MOVE_MS),
        }
        return self._get_json("/move", params)

    def stop(self) -> dict:
        return self.move("stop", 0, 0)

    def face(self, mood: str = "neutral", look: str = "center") -> dict:
        if mood not in MOODS:
            raise ValueError(f"Geçersiz duygu: {mood}. Seçenekler: {', '.join(MOODS)}")
        if look not in LOOKS:
            raise ValueError(f"Geçersiz bakış: {look}. Seçenekler: {', '.join(LOOKS)}")
        return self._get_json("/face", {"mood": mood, "look": look})

    def light(self, mode: str, brightness: int | None = None, rgb: tuple[int, int, int] | None = None) -> dict:
        """8 LED'lik ışığı ayarla. rgb sadece 'color' modunda gerekli."""
        return self._get_json("/light", light_params(mode, brightness, rgb))

    def play(self, url: str, volume: int | None = None) -> dict:
        """Robotun hoparlöründen bir mp3 çal (url, robotun ulaşabileceği bir http adresi olmalı)."""
        volume = config.ROBOT_VOLUME if volume is None else volume
        return self._get_json("/play", {"url": url, "volume": _clamp(volume, 0, 21)})

    def play_stop(self) -> dict:
        return self._get_json("/play", {"stop": 1})

    def capture_jpeg(self) -> bytes:
        """Kameradan tek bir JPEG fotoğraf al."""
        url = f"{self.camera_url}/capture"
        try:
            resp = self._session.get(url, timeout=self.timeout + 2)
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise RobotError(f"Kameradan fotoğraf alınamadı: {exc}") from exc
        if not resp.content.startswith(b"\xff\xd8"):
            raise RobotError("Kameradan gelen veri JPEG değil.")
        return resp.content

    # --- yardımcılar (hareket bitene kadar bekler) ---
    def _move_and_wait(self, direction: str, speed: int, ms: int) -> dict:
        result = self.move(direction, speed, ms)
        if result.get("ok"):
            # robot hareketi kendisi bitirir; biz de o kadar bekleyelim
            time.sleep(ms / 1000 + config.MOVE_SETTLE_S)
        return result

    def drive_ms(self, direction: str, ms: float, speed: int | None = None) -> dict:
        """İleri/geri sür; uzun sürüşleri kısa parçalara böler ki her parçada engel kontrol edilsin."""
        speed = config.DEFAULT_SPEED if speed is None else speed
        remaining = int(abs(ms))
        driven = 0
        while remaining > 0:
            chunk = min(remaining, config.DRIVE_CHUNK_MS, config.MAX_MOVE_MS)
            result = self._move_and_wait(direction, speed, chunk)
            if not result.get("ok"):
                result = dict(result)
                result["driven_ms"] = driven
                return result
            driven += chunk
            remaining -= chunk
        return {"ok": True, "driven_ms": driven}

    def drive_cm(self, cm: float, speed: int | None = None) -> dict:
        """cm > 0 ileri, cm < 0 geri. Engel çıkarsa durur ve ne kadar gittiğini söyler."""
        if cm == 0:
            return {"ok": True, "driven_cm": 0.0}
        direction = "forward" if cm > 0 else "backward"
        result = self.drive_ms(direction, abs(cm) * config.DRIVE_MS_PER_CM, speed)
        driven_cm = result.pop("driven_ms", 0) / config.DRIVE_MS_PER_CM
        result["driven_cm"] = round(driven_cm if cm > 0 else -driven_cm, 1)
        return result

    def turn_degrees(self, degrees: float, speed: int | None = None) -> dict:
        """Yerinde dön. Pozitif derece = sağa (saat yönü), negatif = sola."""
        if degrees == 0:
            return {"ok": True}
        speed = config.TURN_SPEED if speed is None else speed
        direction = "right" if degrees > 0 else "left"
        remaining = int(abs(degrees) * config.TURN_MS_PER_DEG)
        while remaining > 0:
            chunk = min(remaining, config.MAX_MOVE_MS)
            result = self._move_and_wait(direction, speed, chunk)
            if not result.get("ok"):
                return result
            remaining -= chunk
        return {"ok": True}


class FakeRobot:
    """Donanım gelmeden önce test için sahte robot. Komutları ekrana yazar ve kaydeder."""

    def __init__(self, verbose: bool = True, obstacle_mm: int = -1, time_scale: float = 0.0):
        self.verbose = verbose
        self.distance_mm = obstacle_mm  # -1 = önde engel yok
        self.time_scale = time_scale  # 0 = hiç bekleme (testler hızlı olsun)
        self.mood = "neutral"
        self.look = "center"
        self.light_mode = "signature"
        self.calls: list[tuple] = []  # testler için: hangi komutlar geldi?
        self.heading_deg = 0.0
        self.position_cm = 0.0
        self.stream_url = None  # sahte robotun kamerası yok; main.py bilgisayar kamerasını kullanır
        self._start = time.time()

    def _log(self, *parts) -> None:
        self.calls.append(parts)
        if self.verbose:
            print(f"  [SahteRobot] {' '.join(str(p) for p in parts)}")

    def _blocked(self) -> bool:
        return 0 <= self.distance_mm < 150

    def status(self) -> dict:
        return {
            "distance_mm": self.distance_mm,
            "moving": False,
            "speaking": False,
            "light": self.light_mode,
            "mood": self.mood,
            "look": self.look,
            "uptime_ms": int((time.time() - self._start) * 1000),
            "ip": "127.0.0.1",
        }

    def move(self, direction: str, speed: int | None = None, ms: int = 0) -> dict:
        if direction not in DIRECTIONS:
            raise ValueError(f"Geçersiz yön: {direction}")
        if direction == "forward" and self._blocked():
            self._log("move", direction, "REDDEDİLDİ (engel)")
            return {"ok": False, "reason": "obstacle"}
        self._log("move", direction, speed, ms)
        if self.time_scale:
            time.sleep(ms / 1000 * self.time_scale)
        return {"ok": True}

    def stop(self) -> dict:
        return self.move("stop", 0, 0)

    def face(self, mood: str = "neutral", look: str = "center") -> dict:
        if mood not in MOODS or look not in LOOKS:
            raise ValueError("Geçersiz yüz ifadesi ya da bakış.")
        self.mood, self.look = mood, look
        self._log("face", mood, look)
        return {"ok": True}

    def light(self, mode: str, brightness: int | None = None, rgb: tuple[int, int, int] | None = None) -> dict:
        params = light_params(mode, brightness, rgb)
        self.light_mode = mode
        self._log("light", params)
        return {"ok": True, "light": mode}

    def capture_jpeg(self) -> bytes:
        raise RobotError("Sahte robotun kamerası yok (bilgisayar kamerası görüntüsü kullanılıyor).")

    def drive_ms(self, direction: str, ms: float, speed: int | None = None) -> dict:
        result = self.move(direction, speed, int(ms))
        if not result.get("ok"):
            return {**result, "driven_ms": 0}
        return {"ok": True, "driven_ms": int(ms)}

    def drive_cm(self, cm: float, speed: int | None = None) -> dict:
        if cm == 0:
            return {"ok": True, "driven_cm": 0.0}
        direction = "forward" if cm > 0 else "backward"
        result = self.move(direction, speed, int(abs(cm) * config.DRIVE_MS_PER_CM))
        if not result.get("ok"):
            return {**result, "driven_cm": 0.0}
        self.position_cm += cm
        return {"ok": True, "driven_cm": float(cm)}

    def turn_degrees(self, degrees: float, speed: int | None = None) -> dict:
        if degrees == 0:
            return {"ok": True}
        self._log("turn", round(degrees, 1))
        self.heading_deg = (self.heading_deg + degrees) % 360
        return {"ok": True}
