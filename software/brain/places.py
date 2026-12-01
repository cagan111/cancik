"""Yerler: ArUco işaret numaralarını oda içindeki yer adlarına bağlar ve işarete gitmeyi sağlar."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from brain import config

DEFAULT_PLACES = {0: "kapı", 1: "masa", 2: "yatak"}


def tr_lower(text: str) -> str:
    """Türkçeye uygun küçük harf: 'KAPI' -> 'kapı', 'İzmir' -> 'izmir'."""
    return text.replace("I", "ı").replace("İ", "i").lower().strip()


class Places:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or config.PLACES_FILE)
        self._lock = threading.Lock()
        self._places: dict[int, str] = {}
        self.load()

    def load(self) -> None:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self._places = {int(k): str(v) for k, v in raw.items()}
                return
            except (ValueError, OSError) as exc:
                print(f"[Yerler] {self.path} okunamadı, varsayılanlar kullanılıyor: {exc}")
        self._places = dict(DEFAULT_PLACES)
        self.save()

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = {str(k): v for k, v in sorted(self._places.items())}
            self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def all(self) -> dict[int, str]:
        return dict(self._places)

    def name_for(self, marker_id: int) -> str | None:
        return self._places.get(marker_id)

    def id_for(self, name: str) -> int | None:
        """Yer adından işaret numarasını bul (büyük/küçük harf fark etmez, '1' gibi sayı da olur)."""
        wanted = tr_lower(name)
        for marker_id, place in self._places.items():
            if tr_lower(place) == wanted:
                return marker_id
        if wanted.isdigit() and int(wanted) in self._places:
            return int(wanted)
        return None

    def set(self, marker_id: int, name: str) -> None:
        self._places[int(marker_id)] = name
        self.save()

    def describe(self) -> str:
        return ", ".join(f"{k}={v}" for k, v in sorted(self._places.items())) or "(hiç yer yok)"


def _fresh_marker(vision, marker_id: int, since: float):
    """Hareketten sonra gelen yeni karede işareti ara."""
    time.sleep(config.VISION_SETTLE_S)
    scene = vision.wait_for_fresh(since)
    return scene, scene.find_marker(marker_id)


def go_to_marker(robot, vision, marker_id: int, place_name: str | None = None) -> str:
    """İşareti bul, ona dön ve yaklaş. Sonucu anlaşılır bir Türkçe cümle olarak döndür.

    Görsel takip (visual servo): işaret görüntünün ortasına gelene kadar dön, sonra
    işaret yeterince büyük görünene kadar kısa adımlarla ileri git.
    """
    name = place_name or f"işaret {marker_id}"
    scene, marker = _fresh_marker(vision, marker_id, 0)
    if not scene.is_fresh():
        return f"{name} yerine gidemiyorum: kameradan güncel görüntü gelmiyor."

    searches = 0
    for _ in range(config.APPROACH_MAX_STEPS):
        # 1) İşaret görünmüyorsa: yerinde ~30 derecelik adımlarla en fazla bir tam tur ara
        if marker is None:
            searches += 1
            if searches > 2:
                return f"{name} işaretini gözden kaybettim, bulamadım."
            turned = 0.0
            while marker is None and turned < 360:
                t0 = time.time()
                result = robot.turn_degrees(config.SEARCH_STEP_DEG)
                if not result.get("ok"):
                    return f"{name} işaretini ararken dönemedim ({result.get('reason', 'bilinmeyen sebep')})."
                turned += config.SEARCH_STEP_DEG
                scene, marker = _fresh_marker(vision, marker_id, t0)
            if marker is None:
                return f"Bir tam tur döndüm ama {name} işaretini (no {marker_id}) göremedim."

        # 2) Yeterince yakınsak vardık
        if marker.size >= config.MARKER_ARRIVE_SIZE:
            robot.stop()
            return f"{name} yerine vardım."

        # 3) Ortada değilse ona doğru dön (x: -1 sol .. 1 sağ)
        t0 = time.time()
        if abs(marker.x) > config.MARKER_CENTER_TOL:
            degrees = marker.x * config.CAMERA_HFOV_DEG / 2
            result = robot.turn_degrees(degrees)
            if not result.get("ok"):
                return f"{name} yönüne dönemedim ({result.get('reason', 'bilinmeyen sebep')})."
        else:
            # 4) Ortadaysa kısa bir adım ileri git
            result = robot.drive_cm(config.APPROACH_STEP_CM)
            if not result.get("ok"):
                robot.stop()
                if result.get("reason") == "obstacle":
                    return f"{name} yerine giderken önüme engel çıktı, güvenlik için durdum."
                return f"{name} yerine giderken hareket edemedim ({result.get('reason', 'bilinmeyen sebep')})."
        scene, marker = _fresh_marker(vision, marker_id, t0)

    robot.stop()
    return f"{name} yerine çok adım attım ama tam varamadım; durdum."
