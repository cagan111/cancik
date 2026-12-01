"""Yerler: Cancik'in odada bildiği yerler (kapı, masa...).

Her yerin Türkçe adı ve YOLO-World için İngilizce arama kelimesi (query) var. İsteğe bağlı olarak:
- bir referans fotoğrafı (ORB eşleştirme için, data/place_images/ içinde),
- oda turunda görüldüğü yön (tur başlangıcına göre, yaklaşık),
- bir ArUco işaret numarası (hassas gitmek için; artık şart değil).

data/places.json örneği:
{"places": [{"name": "masa", "query": "desk", "marker_id": null, "heading_deg": 90,
             "image": "place_images/masa.jpg", "source": "tour"}]}
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import cv2

from brain import config
from brain.memory import save_json

# İşaretsiz varsayılan yerler: YOLO-World bunları ilk günden arayabilsin
DEFAULT_PLACES = [("kapı", "door"), ("masa", "desk"), ("yatak", "bed")]
# Eski places.json ({"0": "kapı"}) dönüştürülürken kullanılan küçük sözlük
_TR_EN = {"kapı": "door", "masa": "desk", "yatak": "bed", "pencere": "window", "dolap": "wardrobe",
          "kanepe": "couch", "sandalye": "chair", "mutfak": "kitchen", "buzdolabı": "refrigerator"}
_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")


def tr_lower(text: str) -> str:
    """Türkçeye uygun küçük harf: 'KAPI' -> 'kapı', 'İzmir' -> 'izmir'."""
    return text.replace("I", "ı").replace("İ", "i").lower().strip()


def slug(text: str) -> str:
    """Dosya adı için güvenli yazı: 'Çalışma Masası' -> 'calisma_masasi'."""
    return re.sub(r"[^a-z0-9]+", "_", tr_lower(text).translate(_ASCII)).strip("_") or "yer"


@dataclass
class Place:
    name: str
    query: str = ""  # YOLO-World için İngilizce kelime, ör. "desk"
    marker_id: int | None = None
    heading_deg: float | None = None
    image: str | None = None  # data/ klasörüne göre yol
    source: str = "default"  # default | tour | told | marker

    @classmethod
    def from_dict(cls, d: dict) -> Place:
        marker = d.get("marker_id")
        heading = d.get("heading_deg")
        return cls(
            name=str(d["name"]),
            query=str(d.get("query") or ""),
            marker_id=None if marker is None else int(marker),
            heading_deg=None if heading is None else float(heading),
            image=d.get("image"),
            source=str(d.get("source") or "default"),
        )


class Places:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or config.PLACES_FILE)
        self.images_dir = self.path.parent / config.PLACE_IMAGES_DIR_NAME
        self._lock = threading.RLock()
        self._places: list[Place] = []
        self._image_cache: dict[str, object] = {}
        self.load()

    # ------------------------------------------------------------------ dosya
    def load(self) -> None:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and "places" in raw:
                    self._places = [Place.from_dict(d) for d in raw["places"]]
                else:  # eski biçim {"0": "kapı"}: işaret numaralı yerlere çevir
                    self._places = [
                        Place(name=v, query=_TR_EN.get(tr_lower(v), ""), marker_id=int(k), source="marker")
                        for k, v in raw.items()
                    ]
                    self.save()
                return
            except (ValueError, KeyError, TypeError, OSError) as exc:
                print(f"[Yerler] {self.path} okunamadı, varsayılanlar kullanılıyor: {exc}")
        self._places = [Place(name=n, query=q) for n, q in DEFAULT_PLACES]
        self.save()

    def save(self) -> None:
        with self._lock:
            save_json(self.path, {"places": [asdict(p) for p in self._places]})

    # ------------------------------------------------------------------ sorgular
    def all(self) -> list[Place]:
        with self._lock:
            return list(self._places)

    def find(self, name: str) -> Place | None:
        """Türkçe ada, İngilizce kelimeye ya da işaret numarasına göre yeri bul."""
        wanted = tr_lower(str(name))
        for p in self.all():
            if tr_lower(p.name) == wanted:
                return p
        for p in self.all():
            if p.query and p.query.lower() == wanted:
                return p
        if wanted.isdigit():
            for p in self.all():
                if p.marker_id == int(wanted):
                    return p
        return None

    def id_for(self, name: str) -> int | None:
        place = self.find(name)
        return None if place is None else place.marker_id

    def name_for(self, marker_id: int) -> str | None:
        for p in self.all():
            if p.marker_id == marker_id:
                return p.name
        return None

    def marker_names(self) -> dict[int, str]:
        return {p.marker_id: p.name for p in self.all() if p.marker_id is not None}

    def label_names(self) -> dict[str, str]:
        """Dedektör etiketi -> Türkçe yer adı (ör. 'desk' -> 'masa')."""
        return {p.query.lower(): p.name for p in self.all() if p.query}

    def queries(self) -> list[str]:
        seen: list[str] = []
        for p in self.all():
            if p.query and p.query.lower() not in seen:
                seen.append(p.query.lower())
        return seen

    def describe(self) -> str:
        parts = []
        for p in self.all():
            extra = [p.query] if p.query else []
            if p.marker_id is not None:
                extra.append(f"işaret {p.marker_id}")
            if p.image:
                extra.append("fotoğraflı")
            parts.append(f"{p.name} ({', '.join(extra)})" if extra else p.name)
        return ", ".join(parts) or "(hiç yer yok)"

    # ------------------------------------------------------------------ değiştirme
    def upsert(self, name: str, query: str | None = None, marker_id: int | None = None,
               heading_deg: float | None = None, frame=None, source: str = "told") -> Place:
        """Yeri ekle ya da güncelle. frame verilirse referans fotoğrafı olarak kaydedilir."""
        name = " ".join(str(name).split())
        if not name:
            raise ValueError("Yer adı boş olamaz.")
        with self._lock:
            place = next((p for p in self._places if tr_lower(p.name) == tr_lower(name)), None)
            if place is None:
                place = Place(name=name, source=source)
                self._places.append(place)
            if query:
                place.query = query.strip().lower()
            if marker_id is not None:
                self._release_marker(marker_id)
                place.marker_id = int(marker_id)
            if heading_deg is not None:
                place.heading_deg = round(float(heading_deg) % 360, 1)
            if frame is not None:
                place.image = self._save_image(place.name, frame)
            if source != "default":
                place.source = source
            self.save()
            return place

    def set_marker(self, marker_id: int, name: str) -> Place:
        return self.upsert(name, query=_TR_EN.get(tr_lower(name)), marker_id=marker_id, source="marker")

    def _release_marker(self, marker_id: int) -> None:
        for p in self._places:
            if p.marker_id == marker_id:
                p.marker_id = None

    def _save_image(self, name: str, frame) -> str:
        self.images_dir.mkdir(parents=True, exist_ok=True)
        h, w = frame.shape[:2]
        if w > config.PLACE_THUMB_WIDTH:
            frame = cv2.resize(frame, (config.PLACE_THUMB_WIDTH, int(h * config.PLACE_THUMB_WIDTH / w)))
        file = self.images_dir / f"{slug(name)}.jpg"
        cv2.imwrite(str(file), frame)
        rel = f"{config.PLACE_IMAGES_DIR_NAME}/{file.name}"
        self._image_cache.pop(rel, None)
        return rel

    def load_image(self, place: Place):
        """Yerin referans fotoğrafı (yoksa None). Diskten bir kez okunur."""
        if not place.image:
            return None
        if place.image not in self._image_cache:
            self._image_cache[place.image] = cv2.imread(str(self.path.parent / place.image))
        return self._image_cache[place.image]


# ---------------------------------------------------------------------- ArUco (isteğe bağlı)
def _fresh_marker(vision, marker_id: int, since: float):
    """Hareketten sonra gelen yeni karede işareti ara."""
    time.sleep(config.VISION_SETTLE_S)
    scene = vision.wait_for_fresh(since)
    return scene, scene.find_marker(marker_id)


def marker_nav(robot, vision, marker_id: int, name: str) -> tuple[str, str]:
    """İşarete git. (durum, mesaj) döndürür; durum: arrived | not_found | blocked | failed."""
    scene, marker = _fresh_marker(vision, marker_id, 0)
    if not scene.is_fresh():
        return "failed", f"{name} yerine gidemiyorum: kameradan güncel görüntü gelmiyor."

    searches = 0
    for _ in range(config.APPROACH_MAX_STEPS):
        # 1) İşaret görünmüyorsa: yerinde ~30 derecelik adımlarla en fazla bir tam tur ara
        if marker is None:
            searches += 1
            if searches > 2:
                return "not_found", f"{name} işaretini gözden kaybettim, bulamadım."
            turned = 0.0
            while marker is None and turned < 360:
                t0 = time.time()
                result = robot.turn_degrees(config.SEARCH_STEP_DEG)
                if not result.get("ok"):
                    return "failed", f"{name} işaretini ararken dönemedim ({result.get('reason', 'bilinmeyen sebep')})."
                turned += config.SEARCH_STEP_DEG
                scene, marker = _fresh_marker(vision, marker_id, t0)
            if marker is None:
                return "not_found", f"Bir tam tur döndüm ama {name} işaretini (no {marker_id}) göremedim."

        # 2) Yeterince yakınsak vardık
        if marker.size >= config.MARKER_ARRIVE_SIZE:
            robot.stop()
            return "arrived", f"{name} yerine vardım."

        # 3) Ortada değilse ona doğru dön (x: -1 sol .. 1 sağ)
        t0 = time.time()
        if abs(marker.x) > config.MARKER_CENTER_TOL:
            result = robot.turn_degrees(marker.x * config.CAMERA_HFOV_DEG / 2)
            if not result.get("ok"):
                return "failed", f"{name} yönüne dönemedim ({result.get('reason', 'bilinmeyen sebep')})."
        else:
            # 4) Ortadaysa kısa bir adım ileri git
            result = robot.drive_cm(config.APPROACH_STEP_CM)
            if not result.get("ok"):
                robot.stop()
                if result.get("reason") == "obstacle":
                    return "blocked", f"{name} yerine giderken önüme engel çıktı, güvenlik için durdum."
                reason = result.get("reason", "bilinmeyen sebep")
                return "failed", f"{name} yerine giderken hareket edemedim ({reason})."
        scene, marker = _fresh_marker(vision, marker_id, t0)

    robot.stop()
    return "failed", f"{name} yerine çok adım attım ama tam varamadım; durdum."


def go_to_marker(robot, vision, marker_id: int, place_name: str | None = None) -> str:
    """İşareti bul, ona dön ve yaklaş. Sonucu Türkçe cümle olarak döndür (görsel takip)."""
    return marker_nav(robot, vision, marker_id, place_name or f"işaret {marker_id}")[1]
