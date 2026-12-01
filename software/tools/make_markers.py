"""Yazdırılabilir ArUco işaretleri (DICT_4X4_50, no 0-5) üretir.

İşaretler ARTIK ŞART DEĞİL: Cancik yerleri kendisi öğrenir (/ogren). İşaret sadece
bir yere çok hassas gitmek istersen yardımcıdır. Bir işareti bir yere bağlamak için
data/places.json içinde o yerin "marker_id" alanına numarasını yaz.

Kullanım (software/ klasöründen):
    python tools/make_markers.py
Çıktı: software/markers/ içinde marker_0.png ... marker_5.png ve markers_A4.pdf
İşaret büyüdükçe robot onu daha uzaktan görür (10 cm ile ~2 metre).
PDF'i yazdırırken "gerçek boyut / %100" seç, "sayfaya sığdır" seçme.
Her işaretin etrafındaki beyaz boşluğu kesme: kamera işareti o boşluk sayesinde bulur.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

SOFTWARE_DIR = Path(__file__).resolve().parent.parent
DPI = 150
A4_PX = (int(210 / 25.4 * DPI), int(297 / 25.4 * DPI))  # (genişlik, yükseklik) = (1240, 1754)
ASCII_MAP = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")  # OpenCV yazı tipi Türkçe harf bilmiyor


def place_names() -> dict[int, str]:
    path = SOFTWARE_DIR / "data" / "places.json"
    names: dict[int, str] = {}
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and "places" in raw:  # yeni biçim: işaret isteğe bağlı
                names = {int(p["marker_id"]): p["name"] for p in raw["places"] if p.get("marker_id") is not None}
            else:  # eski biçim {"0": "kapı"}
                names = {int(k): v for k, v in raw.items()}
        except (ValueError, KeyError, TypeError):
            pass
    return names


def make_marker(marker_id: int, size_px: int) -> np.ndarray:
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    if hasattr(cv2.aruco, "generateImageMarker"):
        return cv2.aruco.generateImageMarker(dictionary, marker_id, size_px)
    return cv2.aruco.drawMarker(dictionary, marker_id, size_px)  # eski OpenCV


def labeled_tile(marker_id: int, size_px: int, label: str) -> np.ndarray:
    """İşaret + etrafında beyaz boşluk + altında yazı."""
    border = size_px // 8
    tile = np.full((size_px + 2 * border + 50, size_px + 2 * border), 255, np.uint8)
    tile[border:border + size_px, border:border + size_px] = make_marker(marker_id, size_px)
    text = f"ID {marker_id}" + (f"  {label.translate(ASCII_MAP)}" if label else "")
    cv2.putText(tile, text, (border, border + size_px + 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 0, 2)
    return tile


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="ArUco işaretleri üret")
    p.add_argument("--cm", type=float, default=10.0, help="yazdırılınca işaretin kenar uzunluğu (cm)")
    p.add_argument("--out", type=Path, default=SOFTWARE_DIR / "markers")
    args = p.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    size_px = int(args.cm / 2.54 * DPI)
    names = place_names()
    tiles = []
    for marker_id in range(6):
        tile = labeled_tile(marker_id, size_px, names.get(marker_id, ""))
        cv2.imwrite(str(args.out / f"marker_{marker_id}.png"), tile)
        tiles.append(tile)

    # A4 sayfalara sığdığı kadar yerleştir (gerekirse birkaç sayfa)
    th, tw = tiles[0].shape
    margin = int(1.0 / 2.54 * DPI)  # 1 cm kenar boşluğu
    cols = (A4_PX[0] - margin) // (tw + margin)
    rows = (A4_PX[1] - margin) // (th + margin)
    if cols < 1 or rows < 1:
        print("İşaret A4'e sığmıyor, --cm değerini küçült. PNG'ler yine de kaydedildi.")
        return 1
    pages = []
    per_page = cols * rows
    for start in range(0, len(tiles), per_page):
        page = np.full((A4_PX[1], A4_PX[0]), 255, np.uint8)
        for i, tile in enumerate(tiles[start:start + per_page]):
            row, col = divmod(i, cols)
            y = margin + row * (th + margin)
            x = margin + col * (tw + margin)
            page[y:y + th, x:x + tw] = tile
        pages.append(page)

    try:
        from PIL import Image  # ultralytics ile birlikte gelir

        images = [Image.fromarray(pg) for pg in pages]
        pdf = args.out / "markers_A4.pdf"
        images[0].save(pdf, resolution=DPI, save_all=True, append_images=images[1:])
        print(f"Hazır: {pdf} ({len(pages)} sayfa, işaretler {args.cm:g} cm). "
              "Yazdırırken ölçek %100 olsun.")
    except ImportError:
        for n, pg in enumerate(pages, 1):
            cv2.imwrite(str(args.out / f"markers_A4_page{n}.png"), pg)
        print(f"Pillow yok, PDF yerine sayfa PNG'leri kaydedildi: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
