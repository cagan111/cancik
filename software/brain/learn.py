"""Odayı öğrenme: robot yerinde döner, her yönden bir fotoğraf çeker ve Claude'a
'burada hangi yerler var?' diye TEK seferde sorar. İşaret yapıştırmaya gerek kalmaz.

MALİYET NOTU: Bir tur = tek bir Claude isteğinde 8 küçük (320 piksel) fotoğraf.
Her fotoğraf yaklaşık birkaç yüz token tutar; yani tur ucuzdur ama her mesajda
tekrarlanmaz, sadece Çağan "odayı öğren" dediğinde yapılır.
"""

from __future__ import annotations

import base64
import json
import re
import time

from brain import config
from brain.vision import encode_jpeg

LEARN_PROMPT = """Bunlar küçük bir robotun odada yerinde dönerek çektiği {views} fotoğraf.
Her fotoğrafın numarası (view) ve robotun başlangıca göre yönü (derece) yazıyor.
Robotun gidebileceği, birbirinden farklı yerleri/büyük nesneleri listele
(ör. kapı, masa, yatak, dolap, pencere, kanepe). Küçük eşyaları ve insanları yazma.
Aynı şey birden fazla fotoğrafta görünüyorsa en iyi göründüğü fotoğrafı seç, bir kez yaz.

SADECE şu biçimde JSON döndür, başka hiçbir şey yazma:
{{"places": [{{"view": 0, "name": "kapı", "query": "door", "x_start": 0.1, "x_end": 0.4}}]}}

- name: kısa Türkçe ad (küçük harf). Aynı türden iki şey varsa ayırt et (ör. "büyük dolap").
- query: nesne dedektörü için 1-3 kelimelik basit İngilizce isim (ör. "door", "desk", "wardrobe").
- x_start, x_end: nesnenin o fotoğrafta yatayda kapladığı yaklaşık aralık (0 = sol kenar, 1 = sağ kenar).
- En fazla 10 yer."""

QUERY_PROMPT = """Çağan bu fotoğraftaki yer/nesne için "{name}" dedi.
Bir nesne dedektörü (YOLO-World) için bunu anlatan 1-3 kelimelik basit İngilizce isim yaz.
SADECE ismi yaz, ör: desk"""


def _image_block(frame, width: int) -> dict:
    data = base64.standard_b64encode(encode_jpeg(frame, width, quality=70)).decode("ascii")
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def _response_text(response) -> str:
    return "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", "") == "text")


def _clean_query(text: str) -> str:
    words = re.sub(r"[^a-zA-Z ]+", " ", text).lower().split()
    return " ".join(words[:3])


def parse_learn_response(text: str, views: int) -> list[dict]:
    """Claude'un JSON cevabını güvenli şekilde oku; bozuk satırları atla."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Claude'un cevabında JSON bulunamadı.")
    data = json.loads(text[start:end + 1])
    items = data.get("places", []) if isinstance(data, dict) else []
    result, seen = [], set()
    for item in items:
        try:
            view = int(item["view"])
            name = " ".join(str(item["name"]).split()).lower()
            query = _clean_query(str(item.get("query", "")))
        except (KeyError, TypeError, ValueError):
            continue
        if not name or not query or not 0 <= view < views or name in seen:
            continue
        seen.add(name)
        x0 = _unit(item.get("x_start"), 0.0)
        x1 = _unit(item.get("x_end"), 1.0)
        if x1 <= x0:
            x0, x1 = 0.0, 1.0
        result.append({"view": view, "name": name, "query": query, "x_start": x0, "x_end": x1})
    return result[:10]


def _unit(value, default: float) -> float:
    try:
        return min(1.0, max(0.0, float(value)))
    except (TypeError, ValueError):
        return default


def crop_strip(frame, x_start: float, x_end: float, min_frac: float = 0.2):
    """Nesnenin bulunduğu dikey şeridi kes (referans fotoğrafı daha 'ona özel' olsun)."""
    w = frame.shape[1]
    center, half = (x_start + x_end) / 2, max(x_end - x_start, min_frac) / 2
    a, b = max(0, int((center - half) * w)), min(w, int((center + half) * w))
    return frame[:, a:b] if b - a > 8 else frame


def learn_room(robot, vision, places, client, model: str, views: int | None = None) -> str:
    """Yerinde dönerek odayı öğren; bulunan yerleri places.json'a kaydet."""
    views = views or config.LEARN_VIEWS
    step = 360 / views
    frames = []
    for i in range(views):
        t0 = time.time()
        if i > 0:
            result = robot.turn_degrees(step)
            if not result.get("ok"):
                return f"Odayı öğrenirken dönemedim ({result.get('reason', 'bilinmeyen sebep')})."
        time.sleep(config.VISION_SETTLE_S)
        vision.wait_for_fresh(t0)
        frame = vision.latest_frame()
        if frame is None:
            return "Odayı öğrenemedim: kameradan görüntü gelmiyor."
        frames.append(frame)
    robot.turn_degrees(step)  # başladığı yöne geri dön

    content: list[dict] = []
    for i, frame in enumerate(frames):
        content.append({"type": "text", "text": f"view {i} (yön {round(i * step)}°):"})
        content.append(_image_block(frame, config.LEARN_IMAGE_WIDTH))
    content.append({"type": "text", "text": LEARN_PROMPT.format(views=views)})
    response = client.messages.create(
        model=model, max_tokens=1500, messages=[{"role": "user", "content": content}]
    )
    found = parse_learn_response(_response_text(response), views)
    if not found:
        return "Etrafıma baktım ama gidilecek belirgin bir yer seçemedim."
    names = []
    for item in found:
        crop = crop_strip(frames[item["view"]], item["x_start"], item["x_end"])
        places.upsert(item["name"], query=item["query"], heading_deg=item["view"] * step,
                      frame=crop, source="tour")
        names.append(f"{item['name']} ({item['query']}, ~{round(item['view'] * step)}°)")
    return ("Odayı öğrendim: " + ", ".join(names) +
            ". Yönler turu başlattığım yöne göre ve yaklaşık.")


def ask_query(client, model: str, name: str, frame) -> str:
    """Çağan'ın verdiği Türkçe yer adı için İngilizce dedektör kelimesini Claude'a sor."""
    response = client.messages.create(
        model=model, max_tokens=20,
        messages=[{"role": "user", "content": [
            _image_block(frame, config.LEARN_IMAGE_WIDTH),
            {"type": "text", "text": QUERY_PROMPT.format(name=name)},
        ]}],
    )
    query = _clean_query(_response_text(response))
    if not query:
        raise ValueError("İngilizce arama kelimesi bulunamadı.")
    return query
