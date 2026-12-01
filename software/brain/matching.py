"""ORB ile fotoğraf eşleştirme: 'bu karede, kayıtlı masa fotoğrafındaki şeyi görüyor muyum?'

YOLO-World bir yeri bulamazsa yedek yöntem. Referans fotoğraftaki köşe/desen noktalarını
canlı karedekilerle karşılaştırır. Dokulu şeylerde (posterli kapı, kitaplı masa) iyi çalışır,
düz beyaz duvarda çalışmaz.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from brain import config

_orb = None


@dataclass
class OrbMatch:
    x: float  # eşleşen noktaların ortası: -1 sol .. 1 sağ
    size: float  # eşleşen noktaların yayıldığı genişlik / kare genişliği (yaklaşık "ne kadar yakın")
    good: int  # iyi eşleşme sayısı


def _gray(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img


def orb_match(reference, frame, min_good: int | None = None, ratio: float | None = None) -> OrbMatch | None:
    """Referans fotoğraf karede bulunursa konumunu döndür, yoksa None."""
    global _orb
    if reference is None or frame is None:
        return None
    min_good = config.ORB_MIN_GOOD if min_good is None else min_good
    ratio = config.ORB_RATIO if ratio is None else ratio
    if _orb is None:
        _orb = cv2.ORB_create(nfeatures=1000)
    kp_ref, des_ref = _orb.detectAndCompute(_gray(reference), None)
    kp_frm, des_frm = _orb.detectAndCompute(_gray(frame), None)
    if des_ref is None or des_frm is None or len(kp_ref) < 2 or len(kp_frm) < 2:
        return None
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(des_ref, des_frm, k=2)
    # Lowe oran testi: en iyi eşleşme ikinciden belirgin şekilde iyiyse "iyi" say
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < ratio * p[1].distance]
    if len(good) < min_good:
        return None
    xs = np.array([kp_frm[m.trainIdx].pt[0] for m in good])
    w = frame.shape[1]
    lo, hi = np.percentile(xs, [10, 90])
    return OrbMatch(x=float(np.median(xs)) / w * 2 - 1, size=float(hi - lo) / w, good=len(good))
