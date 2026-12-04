"""
Cancik - 3D baskı parçaları ve tam montaj (CadQuery)

Çalıştırma:  python cad/cancik_cad.py
Çıktılar (cad/out/):
  - head, back_cover, body_shell, base_plate .stl -> 3D yazıcıya gidecek parçalar
  - cancik_assembly.step                        -> Fabricate için tam montaj (elektronik dahil)
  - render_*.png  (python cad/render.py)        -> README için ekran görüntüleri

Bütün ölçüler milimetre. Parçalar gelince kumpasla ölçüp aşağıdaki sayıları düzelt,
dosyayı tekrar çalıştır, yeniden bas. Hepsi bu.
"""
from pathlib import Path

import cadquery as cq

OUT = Path(__file__).parent / "out"


def cyl(r, h, pnt, d):
    """Verilen noktadan verilen yöne doğru silindir."""
    return cq.Workplane("XY").add(cq.Solid.makeCylinder(r, h, cq.Vector(*pnt), cq.Vector(*d)))
OUT.mkdir(exist_ok=True)

# ---------------------------------------------------------------------------
# AYARLAR - parçalar gelince ölçüp burayı güncelle
# ---------------------------------------------------------------------------
WALL = 2.0          # duvar kalınlığı
FIT = 0.4           # oturma payı (yazıcın sıkı basıyorsa büyüt)

# Kafa kutusu
HEAD_W, HEAD_H, HEAD_D = 84.0, 86.0, 60.0   # genişlik, yükseklik, derinlik
HEAD_R = 16.0                                # dikey köşe yuvarlaklığı
HEAD_TOP_R = 12.0                            # üst kenar yuvarlaklığı
VISOR = (66.0, 64.0, 50.0, 1.0)              # yüz siperliği: genişlik, yükseklik, merkez z, derinlik
EAR_R, EAR_T = 17.0, 5.0                     # yan "kulaklar" (sağdaki hoparlör)

# Yüz elemanlarının yüksekliği (kafanın altından, merkez)
CAM_Z, CAM_D = 74.0, 9.0                     # kamera deliği
OLED_Z = 53.0                                # ekranın ortası
OLED_WIN = (33.0, 19.0)                      # ekran penceresi (görünen kısım)
OLED_PCB = (35.8, 34.0)                      # 1.3" OLED kartı (+pay)
TOF_Z, TOF_HOLE = 27.0, (11.0, 6.0)          # mesafe sensörü penceresi
LED_Z, LED_SLOT = 11.0, (54.0, 8.0)          # yeşil ışık bandı (çene)
LED_SKIN = 0.8                               # ışığı yayan ince duvar

# Hoparlör (sol yan duvar)
SPK_D, SPK_Z = 29.0, 50.0                    # 8 ohm 0.25 W, 29 mm hoparlor
EAR_X = -4.0

# Gövde plakası (2WD kitinin pleksi gövdesinin üstüne oturur)
BASE_L, BASE_W, BASE_T = 200.0, 96.0, 3.0
HEAD_X = 60.0                                # kafanın plaka üstündeki merkezi (ön +x)

# Powerbank (100 x 60 x 25 ölçtün)
PB_L, PB_W, PB_T = 100.0, 60.0, 25.0
CRADLE_H = 14.0                              # yatağın duvar yüksekliği
CRADLE_X = -45.0

# Gövde kabuğu: powerbank ve kabloları saklar, kafa bunun üstüne vidalanır
SHELL_L, SHELL_W, SHELL_H = 200.0, 100.0, 38.0
SHELL_WALL = 2.5
SHELL_SCREWS = [(x, s * 43.5) for x in (-70, 70) for s in (-1, 1)]

# Kafayı kabuğa bağlayan M3 vida delikleri
HEAD_HOLES = [(x, y) for x in (-16, 16) for y in (-28, 28)]
M3 = 3.4


# ---------------------------------------------------------------------------
# 1) KAFA
# ---------------------------------------------------------------------------
def make_head() -> cq.Workplane:
    # Dış kabuk: yuvarlak köşeli kutu, arkası açık. Ön yüz = +X
    outer = (cq.Workplane("XY").box(HEAD_D, HEAD_W, HEAD_H, centered=(True, True, False))
             .edges("|Z").fillet(HEAD_R).edges(">Z").fillet(HEAD_TOP_R))
    inner = (cq.Workplane("XY").workplane(offset=WALL)
             .box(HEAD_D - 2 * WALL, HEAD_W - 2 * WALL, HEAD_H - 2 * WALL, centered=(True, True, False))
             .edges("|Z").fillet(HEAD_R - WALL).edges(">Z").fillet(HEAD_TOP_R - WALL))
    # Kulaklar (iki yanda yuvarlak çıkıntı)
    for sy in (-1, 1):
        outer = outer.union(cyl(EAR_R, EAR_T + 1, (EAR_X, sy * (HEAD_W / 2 - 1), SPK_Z), (0, sy, 0))
                            .edges().fillet(1.5))
    head = outer.cut(inner)
    # Arkayı aç (kapak buraya oturacak)
    # Yüz siperliği: ön yüzde hafif çukur, yüz elemanları bunun içinde
    vw, vh, vz, vd = VISOR
    head = head.cut(cq.Workplane("YZ").rect(vw, vh).extrude(vd + 5).edges("|X").fillet(12)
                    .translate((HEAD_D / 2 - vd, 0, vz)))
    head = head.cut(cq.Workplane("XY").box(WALL * 3, HEAD_W - 2 * WALL - 2, HEAD_H - 2 * WALL - 2,
                                           centered=(True, True, False))
                    .translate((-HEAD_D / 2, 0, WALL + 1)))

    front = HEAD_D / 2
    def front_cut(w, h, z, depth=WALL * 3):
        return cq.Workplane("XY").box(depth, w, h).translate((front, 0, z))

    # Kamera, ekran, sensör delikleri
    head = head.cut(cq.Workplane("YZ").circle(CAM_D / 2).extrude(WALL * 3).translate((front - WALL * 1.5, 0, CAM_Z)))
    head = head.cut(front_cut(*OLED_WIN, OLED_Z))
    head = head.cut(front_cut(*TOF_HOLE, TOF_Z))
    # Işık bandı: içeriden oyulur, önde ince bir duvar kalır -> ışık yumuşak yayılır
    head = head.cut(cq.Workplane("XY").box(WALL - LED_SKIN, *LED_SLOT)
                    .translate((front - LED_SKIN - (WALL - LED_SKIN) / 2, 0, LED_Z)))

    # OLED kartının oturacağı çerçeve (ekranın arkasında)
    fw, fh = OLED_PCB
    frame = (cq.Workplane("XY").box(2.5, fw + 4, fh + 4)
             .cut(cq.Workplane("XY").box(3, fw + FIT, fh + FIT))
             .translate((front - WALL - 1.25, 0, OLED_Z)))
    head = head.union(frame)

    # Beyin kartı için kamera arkasında küçük raf
    head = head.union(cq.Workplane("XY").box(22, 30, 2).translate((front - WALL - 11, 0, CAM_Z - 9)))

    # Hoparlör: sol duvarda ızgara + içeride tutucu halka
    side = HEAD_W / 2
    pts = [(x, z) for x in range(-12, 13, 4) for z in range(-12, 13, 4) if x * x + z * z <= 11 * 11]
    holes = (cq.Workplane("XZ").pushPoints([(p[0], SPK_Z + p[1]) for p in pts])
             .circle(1.2).extrude(WALL + EAR_T + 3, both=True).translate((EAR_X, side, 0)))
    head = head.cut(holes)
    ring = cyl(SPK_D / 2 + 1.5, 4, (EAR_X, side - WALL, SPK_Z), (0, -1, 0)).cut(
        cyl(SPK_D / 2 + FIT / 2, 4, (EAR_X, side - WALL, SPK_Z), (0, -1, 0)))
    head = head.union(ring)

    # Taban: kablo deliği + M3 vida delikleri
    head = head.cut(cq.Workplane("XY").box(20, 14, WALL * 3).translate((-8, 0, 0)))
    head = head.cut(cq.Workplane("XY").pushPoints(HEAD_HOLES).circle(M3 / 2).extrude(WALL * 3, both=True))
    return head


# ---------------------------------------------------------------------------
# 2) ARKA KAPAK (sürtünmeyle oturur, kablolar alttan çıkar)
# ---------------------------------------------------------------------------
def make_back_cover() -> cq.Workplane:
    w, h = HEAD_W - 2 * WALL - 2 - FIT, HEAD_H - 2 * WALL - 2 - FIT
    plate = cq.Workplane("YZ").rect(HEAD_W - 2, HEAD_H - 2).extrude(WALL).edges("|X").fillet(HEAD_R - 1)
    lip = cq.Workplane("YZ").rect(w, h).extrude(WALL + 3).edges("|X").fillet(HEAD_R - WALL - 1)
    lip = lip.cut(cq.Workplane("YZ").rect(w - 3, h - 3).extrude(WALL + 3))
    cover = plate.union(lip.translate((0, 0, 0)))
    # Havalandırma yarıkları (kamera kartı ısınır)
    for z in (-20, -10, 0, 10, 20):
        cover = cover.cut(cq.Workplane("YZ").center(0, z).slot2D(40, 3).extrude(WALL * 3, both=True))
    return cover


# ---------------------------------------------------------------------------
# 3) GÖVDE PLAKASI + POWERBANK YATAĞI
# ---------------------------------------------------------------------------
def make_base_plate() -> cq.Workplane:
    base = cq.Workplane("XY").box(BASE_L, BASE_W, BASE_T, centered=(True, True, False)).edges("|Z").fillet(6)

    # Powerbank yatağı: üstü açık, uzun duvarlarda kayış (cırt) yarıkları
    il, iw, t = PB_L + 1.5, PB_W + 1.5, 2.5
    cradle = (cq.Workplane("XY").box(il + 2 * t, iw + 2 * t, CRADLE_H, centered=(True, True, False))
              .cut(cq.Workplane("XY").box(il, iw, CRADLE_H, centered=(True, True, False)))
              .translate((CRADLE_X, 0, BASE_T)))
    for sx in (-30, 30):
        cradle = cradle.cut(cq.Workplane("XY").box(22, iw + 2 * t + 2, 4)
                            .translate((CRADLE_X + sx, 0, BASE_T + 6)))
    # Şarj kablosu için arka duvarda delik
    cradle = cradle.cut(cq.Workplane("XY").box(10, 16, 9).translate((CRADLE_X - il / 2 - t / 2, 0, BASE_T + 7)))
    base = base.union(cradle)

    # Kabuğu bağlayan 4 vida deliği (alttan M3x10 vida, kabuktaki kolona girer)
    base = base.cut(cq.Workplane("XY").pushPoints(SHELL_SCREWS).circle(M3 / 2).extrude(BASE_T * 3, both=True))
    # Kafadan inen kablolar için delik
    base = base.cut(cq.Workplane("XY").box(20, 14, BASE_T * 3).translate((HEAD_X - 8, 0, 0)))
    # Ortada kablo geçişi (alttaki motor sürücü ve pillere)
    base = base.cut(cq.Workplane("XY").box(18, 30, BASE_T * 3).translate((18, 0, 0)))
    # Kenarlarda kelepçe (zip-tie) yarıkları: plakayı pleksiye bağlamak için
    ties = [(x, s * (BASE_W / 2 - 5)) for x in (-80, -10, 90) for s in (-1, 1)]
    for x, y in ties:
        base = base.cut(cq.Workplane("XY").box(3, 5, BASE_T * 3).translate((x - 3, y, 0)))
        base = base.cut(cq.Workplane("XY").box(3, 5, BASE_T * 3).translate((x + 3, y, 0)))
    return base


# ---------------------------------------------------------------------------
# 4) GÖVDE KABUĞU (altı açık, plakanın üstüne oturur; ÜST YÜZÜ TABLAYA gelecek şekilde bas)
# ---------------------------------------------------------------------------
def make_shell() -> cq.Workplane:
    t = SHELL_WALL
    outer = (cq.Workplane("XY").box(SHELL_L, SHELL_W, SHELL_H, centered=(True, True, False))
             .edges("|Z").fillet(18).edges(">Z").chamfer(4))
    inner = (cq.Workplane("XY").box(SHELL_L - 2 * t, SHELL_W - 2 * t, SHELL_H - t, centered=(True, True, False))
             .edges("|Z").fillet(18 - t))
    shell = outer.cut(inner)
    # Vida kolonları (içeride, duvara yapışık)
    for x, y in SHELL_SCREWS:
        sy = 1 if y > 0 else -1
        col = cq.Workplane("XY").box(10, 9, SHELL_H - t, centered=(True, True, False)).translate((x, sy * 43.5, 0))
        col = col.cut(cq.Workplane("XY").circle(1.3).extrude(SHELL_H - t).translate((x, sy * 43.5, 0)))
        shell = shell.union(col)
    # Üstte kafa vidaları + kablo deliği
    shell = shell.cut(cq.Workplane("XY").pushPoints([(HEAD_X + x, y) for x, y in HEAD_HOLES])
                      .circle(M3 / 2).extrude(SHELL_H + 5))
    shell = shell.cut(cq.Workplane("XY").box(20, 14, 10).translate((HEAD_X - 8, 0, SHELL_H)))
    # Arkada powerbank şarj kablosu girişi
    shell = shell.cut(cq.Workplane("XY").box(10, 24, 12).translate((-SHELL_L / 2, 0, 12)))
    # Yanlarda havalandırma çizgileri (aynı zamanda süs)
    for sy in (-1, 1):
        for i in range(4):
            shell = shell.cut(cq.Workplane("XZ").center(-62 + i * 9, 20).slot2D(14, 4, 90)
                              .extrude(10, both=True).translate((0, sy * SHELL_W / 2, 0)))
    return shell


# ---------------------------------------------------------------------------
# 5) TAM MONTAJ (Fabricate bütün elektroniği CAD'de görmek istiyor)
# ---------------------------------------------------------------------------
def box(l, w, h):
    return cq.Workplane("XY").box(l, w, h)


def make_assembly(head, cover, base, shell) -> cq.Assembly:
    C = cq.Color
    asm = cq.Assembly(name="cancik")
    z0 = 3.0                                  # pleksi gövde kalınlığı
    zb = z0 + BASE_T                          # baskı plakasının üstü
    zh = zb + SHELL_H                         # kafanın oturduğu yükseklik

    # Kit parçaları (yaklaşık ölçüler)
    asm.add(box(210, 100, 3).translate((0, 0, 1.5)), name="chassis_acrylic", color=C(0.8, 0.9, 1.0, 0.4))
    for s in (-1, 1):
        asm.add(box(70, 22.5, 18.8).translate((-55, s * 30, -9.4)), name=f"tt_motor_{'L' if s < 0 else 'R'}",
                color=C("yellow"))
        y0 = s * 52 if s < 0 else 52 + 26   # tekerlek gövdenin dışında
        asm.add(cyl(32.5, 26, (-55, y0, -12), (0, -1, 0)), name=f"wheel_{'L' if s < 0 else 'R'}",
                color=C(0.1, 0.1, 0.1))
    asm.add(cq.Workplane("XY").sphere(8).translate((80, 0, -36.5)), name="caster", color=C(0.6, 0.6, 0.6))
    asm.add(box(20, 20, 28.5).translate((80, 0, -14.25)), name="caster_mount", color=C(0.7, 0.7, 0.7))
    asm.add(box(62, 58, 15).translate((20, 0, -7.5)), name="aa_battery_holder", color=C(0.15, 0.15, 0.15))
    asm.add(box(18.5, 16, 4).translate((20, 0, -17)), name="drv8833", color=C("red"))

    # Basılan parçalar
    asm.add(base.translate((0, 0, z0)), name="base_plate", color=C(0.1, 0.1, 0.1))
    asm.add(shell.translate((0, 0, zb)), name="body_shell", color=C(0.12, 0.12, 0.12))
    asm.add(head.translate((HEAD_X, 0, zh)), name="head", color=C(0.12, 0.12, 0.12))
    asm.add(cover.translate((HEAD_X - HEAD_D / 2 - WALL, 0, zh + HEAD_H / 2)), name="back_cover",
            color=C(0.12, 0.12, 0.12))

    # Powerbank
    asm.add(box(PB_L, PB_W, PB_T).translate((CRADLE_X, 0, zb + PB_T / 2)), name="powerbank",
            color=C(0.85, 0.85, 0.85))

    # Kafadaki elektronik
    fx = HEAD_X + HEAD_D / 2 - WALL
    asm.add(box(1.6, 35.4, 33.5).translate((fx - 3.5, 0, zh + OLED_Z)), name="oled_1in3", color=C("blue"))
    asm.add(box(21, 17.8, 9).translate((fx - 12, 0, zh + CAM_Z - 3.5)), name="xiao_esp32s3_sense",
            color=C(0.2, 0.5, 0.2))
    asm.add(box(5, 8.5, 8.5).translate((fx - 2.5, 0, zh + CAM_Z)), name="camera_ov2640", color=C("black"))
    asm.add(box(1.6, 13.3, 10.5).translate((fx - 1.5, 0, zh + TOF_Z)), name="vl53l0x", color=C("purple"))
    asm.add(box(2, 51, 10.2).translate((fx - 2.5, 0, zh + LED_Z)), name="ws2812_stick",
            color=C(0.0, 1.0, 0.45))
    asm.add(cyl(SPK_D / 2, 5, (HEAD_X, HEAD_W / 2 - WALL - 0.5, zh + SPK_Z), (0, -1, 0)),
            name="speaker_29mm", color=C(0.3, 0.3, 0.3))
    asm.add(box(2, 17.8, 19.3).translate((HEAD_X - 5, HEAD_W / 2 - WALL - 12, zh + 28)), name="max98357a",
            color=C("blue"))
    return asm


def main():
    head, cover, base, shell = make_head(), make_back_cover(), make_base_plate(), make_shell()
    # Yazıcı için STL (her parça yatağa en düz yüzüyle konacak şekilde)
    cq.exporters.export(head, str(OUT / "head.stl"))
    cq.exporters.export(cover, str(OUT / "back_cover.stl"))
    cq.exporters.export(base, str(OUT / "base_plate.stl"))
    cq.exporters.export(shell, str(OUT / "body_shell.stl"))
    for name, part in (("head", head), ("back_cover", cover), ("base_plate", base), ("body_shell", shell)):
        cq.exporters.export(part, str(OUT / f"{name}.step"))
    asm = make_assembly(head, cover, base, shell)
    asm.save(str(OUT / "cancik_assembly.step"))
    print("Bitti ->", OUT)


if __name__ == "__main__":
    main()
