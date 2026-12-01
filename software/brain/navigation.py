"""İşaretsiz yer bulma: 'masaya git' dendiğinde masayı kamerayla arayıp ona yaklaşmak.

Sıra şöyle:
1. Yerin ArUco işareti varsa önce o hassas yöntem denenir.
2. Yoksa (ya da işaret görünmezse) YOLO-World ile yerin İngilizce kelimesi ("desk") aranır.
3. Dedektör bulamazsa kayıtlı referans fotoğrafıyla ORB eşleştirmesi denenir.
4. Bulununca ortalanır ve kısa adımlarla yaklaşılır; nesne büyük görünürse ya da mesafe
   sensörü yakın derse durulur. Bu yöntem YAKLAŞIKTIR, işaret kadar hassas değil.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from brain import config
from brain.matching import orb_match
from brain.places import Place, Places, marker_nav
from brain.robot import RobotError

LOOK_HINT = (" Son bir şans olarak look_with_camera ile bir kez bakıp karar verebilirsin; "
             "yine göremezsen Çağan'a dürüstçe söyle.")


@dataclass
class Target:
    x: float  # -1 sol .. 1 sağ
    size: float  # görüntü genişliğine oran
    how: str  # "detector" ya da "orb"


def locate(place: Place, scene, frame, reference) -> Target | None:
    """Bu karede yer görünüyor mu? Önce dedektör, sonra ORB."""
    if place.query:
        hits = [o for o in scene.objects if o.label.lower() == place.query.lower()]
        if hits:
            best = max(hits, key=lambda o: o.confidence)
            return Target(best.x, best.width, "detector")
    if reference is not None and frame is not None:
        match = orb_match(reference, frame)
        if match:
            return Target(match.x, match.size, "orb")
    return None


def _look(vision, place: Place, reference, since: float) -> Target | None:
    time.sleep(config.VISION_SETTLE_S)
    scene = vision.wait_for_fresh(since)
    return locate(place, scene, vision.latest_frame(), reference)


def _close_by_sensor(robot) -> bool:
    try:
        mm = robot.status().get("distance_mm", -1)
    except RobotError:
        return False
    return mm is not None and 0 <= mm < config.PLACE_ARRIVE_MM


def go_to_place(robot, vision, places: Places, name: str) -> str:
    """Bilinen bir yere git ve sonucu anlaşılır bir Türkçe cümleyle döndür."""
    place = places.find(name)
    if place is None:
        return f"'{name}' diye bir yer bilmiyorum. Bildiğim yerler: {places.describe()}"
    if place.marker_id is not None:
        status, message = marker_nav(robot, vision, place.marker_id, place.name)
        if status != "not_found" or not (place.query or place.image):
            return message
        # işaret görünmedi ama yeri başka yolla da tanıyabiliriz: işaretsiz devam
    return _go_markerless(robot, vision, places, place)


def _go_markerless(robot, vision, places: Places, place: Place) -> str:
    name = place.name
    reference = places.load_image(place)
    if not place.query and reference is None:
        return (f"{name} yerinin neye benzediğini bilmiyorum. Önce oraya bakarken remember_place ile "
                "öğret ya da learn_room ile odayı öğren.")
    if not vision.latest_scene().is_fresh():
        return f"{name} yerine gidemiyorum: kameradan güncel görüntü gelmiyor."

    target = _look(vision, place, reference, 0)
    searches = 0
    for _ in range(config.APPROACH_MAX_STEPS):
        # 1) Görünmüyorsa: yerinde ~30 derecelik adımlarla en fazla bir tam tur ara
        if target is None:
            searches += 1
            if searches > 2:
                robot.stop()
                return f"{name} yerini gözden kaybettim." + LOOK_HINT
            turned = 0.0
            while target is None and turned < 360:
                t0 = time.time()
                result = robot.turn_degrees(config.SEARCH_STEP_DEG)
                if not result.get("ok"):
                    return f"{name} yerini ararken dönemedim ({result.get('reason', 'bilinmeyen sebep')})."
                turned += config.SEARCH_STEP_DEG
                target = _look(vision, place, reference, t0)
            if target is None:
                return f"Bir tam tur döndüm ama {name} yerini bulamadım." + LOOK_HINT

        # 2) Yeterince yakın mı? (nesne büyük görünüyor ya da sensör yakın diyor)
        if target.size >= config.PLACE_ARRIVE_SIZE or (
            abs(target.x) <= config.MARKER_CENTER_TOL and _close_by_sensor(robot)
        ):
            robot.stop()
            return f"{name} yerine vardım (yaklaşık; işaretsiz bulduğum için tam yerinde olmayabilirim)."

        # 3) Ortada değilse dön, ortadaysa kısa bir adım ilerle
        t0 = time.time()
        if abs(target.x) > config.MARKER_CENTER_TOL:
            result = robot.turn_degrees(target.x * config.CAMERA_HFOV_DEG / 2)
            if not result.get("ok"):
                return f"{name} yönüne dönemedim ({result.get('reason', 'bilinmeyen sebep')})."
        else:
            result = robot.drive_cm(config.APPROACH_STEP_CM)
            if not result.get("ok"):
                robot.stop()
                if result.get("reason") == "obstacle":
                    return (f"{name} yerine yaklaştım; önümde bir şey var (büyük ihtimalle {name}), "
                            "güvenlik için daha fazla ilerlemedim.")
                return f"{name} yerine giderken hareket edemedim ({result.get('reason', 'bilinmeyen sebep')})."
        target = _look(vision, place, reference, t0)

    robot.stop()
    return f"{name} yerine çok adım attım ama tam varamadım; durdum."
