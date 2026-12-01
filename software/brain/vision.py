"""Görme: kamera akışını arka planda okur, YOLO ile nesneleri ve ArUco ile işaretleri bulur."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

import cv2
import numpy as np

from brain import config

# YOLO etiketlerinin Türkçe karşılıkları (Claude'a giden metin daha doğal olsun)
LABELS_TR = {
    "person": "insan",
    "cat": "kedi",
    "dog": "köpek",
    "chair": "sandalye",
    "couch": "kanepe",
    "bed": "yatak",
    "dining table": "masa",
    "laptop": "dizüstü bilgisayar",
    "cell phone": "telefon",
    "book": "kitap",
    "bottle": "şişe",
    "cup": "bardak",
    "tv": "televizyon",
    "keyboard": "klavye",
    "mouse": "fare",
    "backpack": "sırt çantası",
    "potted plant": "saksı bitkisi",
    "clock": "saat",
    "teddy bear": "oyuncak ayı",
}


@dataclass
class DetectedObject:
    label: str  # YOLO'nun İngilizce etiketi, ör. "person"
    confidence: float
    x: float  # merkezin yatay konumu: -1 = en sol, 0 = orta, 1 = en sağ
    width: float  # kutunun görüntü genişliğine oranı (0..1), büyükse yakın
    box: tuple[int, int, int, int] | None = None  # piksel kutu (x1, y1, x2, y2), sadece çizim için


@dataclass
class Marker:
    id: int
    x: float  # -1..1
    size: float  # işaretin görüntü genişliğine oranı (0..1)


@dataclass
class Scene:
    objects: list[DetectedObject] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)
    timestamp: float = 0.0  # 0 = henüz hiç kare gelmedi
    brightness: float | None = None  # karenin ortalama parlaklığı (0 = zifiri karanlık, 255 = bembeyaz)

    def is_dark(self, threshold: float | None = None) -> bool:
        threshold = config.LIGHT_DARK_THRESHOLD if threshold is None else threshold
        return self.brightness is not None and self.brightness < threshold

    def is_fresh(self, max_age: float | None = None) -> bool:
        max_age = config.SCENE_MAX_AGE_S if max_age is None else max_age
        return self.timestamp > 0 and time.time() - self.timestamp <= max_age

    def has_label(self, label: str, min_conf: float = 0.0) -> bool:
        return any(o.label == label and o.confidence >= min_conf for o in self.objects)

    def find_marker(self, marker_id: int) -> Marker | None:
        for m in self.markers:
            if m.id == marker_id:
                return m
        return None

    def to_text(self, marker_names: dict[int, str] | None = None,
                label_names: dict[str, str] | None = None) -> str:
        """Claude için kısa Türkçe sahne özeti.
        marker_names: işaret no -> yer adı; label_names: dedektör etiketi ('desk') -> yer adı ('masa')."""
        if not self.timestamp:
            return "Kameradan henüz görüntü gelmedi."
        age = time.time() - self.timestamp
        lines = []
        if age > config.SCENE_MAX_AGE_S:
            lines.append(f"(Uyarı: görüntü {age:.0f} saniye eski, kamera bağlantısı kopmuş olabilir.)")
        if self.objects:
            parts = []
            for o in sorted(self.objects, key=lambda o: -o.confidence)[:10]:
                name = (label_names or {}).get(o.label.lower()) or LABELS_TR.get(o.label, o.label)
                parts.append(f"{name} ({_side(o.x)}, %{o.confidence * 100:.0f} emin, {_distance_word(o.width)})")
            lines.append("Gördüğüm nesneler: " + "; ".join(parts))
        else:
            lines.append("Tanıdığım bir nesne görmüyorum.")
        if self.markers:
            parts = []
            for m in self.markers:
                name = (marker_names or {}).get(m.id)
                title = f"işaret {m.id}" + (f" = {name}" if name else "")
                parts.append(f"{title} ({_side(m.x)}, boyut {m.size:.2f})")
            lines.append("Gördüğüm yer işaretleri: " + "; ".join(parts))
        if self.brightness is not None:
            lines.append(f"Oda aydınlığı: {self.brightness:.0f}/255 ({_brightness_word(self.brightness)}).")
        return "\n".join(lines)


def _side(x: float) -> str:
    if x < -0.33:
        return "solda"
    if x > 0.33:
        return "sağda"
    return "ortada"


def _brightness_word(value: float) -> str:
    if value < config.LIGHT_DARK_THRESHOLD:
        return "karanlık"
    if value < config.LIGHT_DARK_THRESHOLD * 2.5:
        return "loş"
    return "aydınlık"


def frame_brightness(frame) -> float:
    """Karenin ortalama parlaklığı (0-255)."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    return float(gray.mean())


def _distance_word(width: float) -> str:
    if width > 0.5:
        return "çok yakın"
    if width > 0.2:
        return "yakın"
    return "uzakta"


def _make_aruco_detector():
    """ArUco dedektörü (OpenCV 4.7+ yeni API, eskisi için yedek)."""
    aruco = cv2.aruco
    dictionary = aruco.getPredefinedDictionary(aruco.DICT_4X4_50)
    if hasattr(aruco, "ArucoDetector"):
        detector = aruco.ArucoDetector(dictionary, aruco.DetectorParameters())
        return detector.detectMarkers
    params = aruco.DetectorParameters_create()
    return lambda gray: aruco.detectMarkers(gray, dictionary, parameters=params)


def detect_markers(frame, detect_fn=None) -> list[Marker]:
    """Bir karedeki ArUco işaretlerini bul."""
    detect_fn = detect_fn or _make_aruco_detector()
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    corners, ids, _ = detect_fn(gray)
    markers = []
    if ids is None:
        return markers
    w = frame.shape[1]
    for c, marker_id in zip(corners, ids.flatten(), strict=False):
        pts = c.reshape(-1, 2)
        cx = float(pts[:, 0].mean())
        side = float(pts[:, 0].max() - pts[:, 0].min())
        markers.append(Marker(id=int(marker_id), x=cx / w * 2 - 1, size=side / w))
    return markers


class Vision:
    """Arka planda kamera okuyan iş parçacığı. latest_scene() her zaman en son durumu verir."""

    def __init__(self, source, use_yolo: bool = True, yolo_every_n: int | None = None, show: bool = False,
                 classes_provider=None):
        self.source = source  # MJPEG adresi (str) ya da bilgisayar kamerası numarası (int)
        # YOLO-World için: öğrenilen yerlerin İngilizce kelimelerini veren fonksiyon (ör. places.queries)
        self.classes_provider = classes_provider
        self._is_world = False
        self._world_classes: list[str] = []
        self.use_yolo = use_yolo
        self.yolo_every_n = max(1, yolo_every_n or config.YOLO_EVERY_N)
        self.show = show
        self._lock = threading.Lock()
        self._scene = Scene()
        self._frame = None  # en son ham kare
        self._annotated = None  # kutular çizilmiş kare (--show için)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._yolo = None
        self._detect_markers = _make_aruco_detector()
        self.last_error: str | None = None

    # --- dışarıdan kullanılan fonksiyonlar ---
    def start(self) -> None:
        if self.use_yolo:
            self._load_yolo()
        self._thread = threading.Thread(target=self._run, name="vision", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def latest_scene(self) -> Scene:
        with self._lock:
            s = self._scene
            return Scene(list(s.objects), list(s.markers), s.timestamp, s.brightness)

    def latest_jpeg(self, max_width: int | None = None) -> bytes | None:
        """En son kareyi küçültülmüş JPEG olarak ver (Claude'a göndermek için)."""
        with self._lock:
            frame = None if self._frame is None else self._frame.copy()
            fresh = self._scene.is_fresh()
        if frame is None or not fresh:
            return None
        return encode_jpeg(frame, max_width or config.CAMERA_IMAGE_MAX_WIDTH)

    def latest_frame(self):
        """En son ham kare (güncel değilse None). Öğrenme ve ORB eşleştirme için."""
        with self._lock:
            if self._frame is None or not self._scene.is_fresh():
                return None
            return self._frame.copy()

    def wait_for_fresh(self, since: float, timeout: float = 2.0) -> Scene:
        """'since' zamanından sonra işlenmiş bir kare gelene kadar bekle."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            scene = self.latest_scene()
            if scene.timestamp > since:
                return scene
            time.sleep(0.05)
        return self.latest_scene()

    def show_loop(self, keep_running) -> None:
        """Pencereyi ANA iş parçacığında göster (macOS bunu şart koşuyor). q ile kapanır."""
        while keep_running() and not self._stop.is_set():
            with self._lock:
                img = None if self._annotated is None else self._annotated.copy()
            if img is not None:
                cv2.imshow("Cancik", img)
            if cv2.waitKey(30) & 0xFF == ord("q"):
                break
        cv2.destroyAllWindows()

    # --- iç işler ---
    def _load_yolo(self) -> None:
        if config.USE_YOLO_WORLD:
            try:
                # YOLO-World: istediğimiz kelimeleri ("door", "desk") arayabilir.
                # İlk çalıştırmada model ağırlıklarını ve CLIP metin modelini indirir.
                from ultralytics import YOLOWorld

                self._yolo = YOLOWorld(config.YOLO_WORLD_MODEL)
                self._is_world = True
                self._update_world_classes()
                print(f"[Görme] YOLO-World hazır, aranan şeyler: {', '.join(self._world_classes)}")
                return
            except Exception as exc:
                print(f"[Görme] YOLO-World kullanılamadı, normal YOLO'ya geçiyorum: {exc}")
                self._yolo, self._is_world = None, False
        try:
            from ultralytics import YOLO  # ağır kütüphane, sadece gerekirse yükle

            self._yolo = YOLO(config.YOLO_MODEL)  # ilk çalıştırmada ağırlıkları indirir
        except Exception as exc:  # kurulu değilse ya da indirme olmadıysa YOLO'suz devam
            print(f"[Görme] YOLO yüklenemedi, sadece ArUco kullanılacak: {exc}")
            self._yolo = None

    def world_classes(self) -> list[str]:
        """YOLO-World'ün araması gereken kelimeler: temel sınıflar + öğrenilen yerler."""
        classes = list(config.WORLD_BASE_CLASSES)
        if self.classes_provider:
            for q in self.classes_provider():
                if q and q not in classes:
                    classes.append(q)
        return classes

    def _update_world_classes(self) -> None:
        """Yeni bir yer öğrenildiyse YOLO-World'ün sınıf listesini güncelle."""
        classes = self.world_classes()
        if classes != self._world_classes:
            self._yolo.set_classes(classes)
            self._world_classes = classes

    def _open(self):
        cap = cv2.VideoCapture(self.source)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # eski kareler birikmesin
        return cap

    def _run(self) -> None:
        cap = None
        frame_no = 0
        objects: list[DetectedObject] = []
        while not self._stop.is_set():
            if cap is None or not cap.isOpened():
                cap = self._open()
                if not cap.isOpened():
                    self.last_error = f"Kamera açılamadı: {self.source}"
                    time.sleep(2)  # biraz bekle, sonra yeniden dene
                    continue
            ok, frame = cap.read()
            if not ok or frame is None:
                self.last_error = "Kare okunamadı, yeniden bağlanıyorum."
                cap.release()
                cap = None
                time.sleep(1)
                continue
            self.last_error = None
            frame_no += 1
            if self._yolo is not None and frame_no % self.yolo_every_n == 0:
                objects = self._run_yolo(frame)
            self.process_frame(frame, objects)
        if cap is not None:
            cap.release()

    def _run_yolo(self, frame) -> list[DetectedObject]:
        try:
            if self._is_world:
                self._update_world_classes()
            result = self._yolo(frame, conf=config.YOLO_CONFIDENCE, verbose=False)[0]
        except Exception as exc:
            self.last_error = f"YOLO hatası: {exc}"
            return []
        w = frame.shape[1]
        names = result.names
        objects = []
        for box in result.boxes:
            x1, y1, x2, y2 = (float(v) for v in box.xyxy[0])
            objects.append(
                DetectedObject(
                    label=names[int(box.cls[0])],
                    confidence=float(box.conf[0]),
                    x=((x1 + x2) / 2) / w * 2 - 1,
                    width=(x2 - x1) / w,
                    box=(int(x1), int(y1), int(x2), int(y2)),
                )
            )
        return objects

    def process_frame(self, frame, objects: list[DetectedObject] | None = None) -> Scene:
        """Bir kareyi işle ve 'en son sahne'yi güncelle (testlerde de doğrudan çağrılabilir)."""
        markers = detect_markers(frame, self._detect_markers)
        scene = Scene(list(objects or []), markers, time.time(), frame_brightness(frame))
        annotated = draw_scene(frame, scene) if self.show else None
        with self._lock:
            self._scene = scene
            self._frame = frame
            self._annotated = annotated
        return scene


def encode_jpeg(frame, max_width: int = 640, quality: int = 80) -> bytes:
    h, w = frame.shape[:2]
    if w > max_width:
        frame = cv2.resize(frame, (max_width, int(h * max_width / w)))
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("JPEG kodlanamadı")
    return buf.tobytes()


def shrink_jpeg(data: bytes, max_width: int = 640) -> bytes:
    """Büyük bir JPEG'i küçült (Claude'a daha ucuz gitsin). Çözülemezse olduğu gibi bırak."""
    frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        return data
    return encode_jpeg(frame, max_width)


def draw_scene(frame, scene: Scene):
    """--show penceresi için kutuları ve işaretleri çiz."""
    img = frame.copy()
    h, w = img.shape[:2]
    for o in scene.objects:
        if o.box:
            x1, y1, x2, y2 = o.box
        else:
            cx, half = int((o.x + 1) / 2 * w), int(o.width * w / 2)
            x1, y1, x2, y2 = cx - half, int(h * 0.2), cx + half, int(h * 0.8)
        cv2.rectangle(img, (x1, y1), (x2, y2), (0, 200, 0), 2)
        cv2.putText(img, f"{o.label} {o.confidence:.2f}", (x1, max(12, y1 - 5)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 0), 1)
    for m in scene.markers:
        cx = int((m.x + 1) / 2 * w)
        cv2.circle(img, (cx, h // 2), max(4, int(m.size * w / 2)), (0, 0, 255), 2)
        cv2.putText(img, f"ID {m.id}", (cx - 15, h // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
    cv2.line(img, (w // 2, 0), (w // 2, h), (200, 200, 200), 1)
    return img
