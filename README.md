# Cancik

![Cancik](cad/out/render_finished.png)

Cancik is a personalized robot that I have wanted to build for years. I have always dreamed of building this robot, and when I discovered Hack Club’s financial support, I saw an opportunity to make it a reality.
The robot will take pictures of anyone who enters my room without permission and send them to me via Telegram. It will remind me when to take breaks while studying and wake me up in the mornings.
The robot has various sensors in its head and uses AI assistance whenever necessary to perform its tasks.
This is my first hardware project, as all my previous projects were software-based. In the second version, I would like to add a solar panel and give the robot the ability to go to the grocery store on its own.

## 3D model

| Finished | Side | Inside (shell off) |
|---|---|---|
| ![](cad/out/render_finished.png) | ![](cad/out/render_side.png) | ![](cad/out/render_back.png) |

- CAD source: [`cad/cancik_cad.py`](cad/cancik_cad.py)
- Full assembly (STEP): [`cad/out/cancik_assembly.step`](cad/out/cancik_assembly.step)
- Printed parts (STL): `head.stl`, `body_shell.stl`, `back_cover.stl`, `base_plate.stl`

## Wiring

![Wiring diagram](docs/wiring_diagram.png)

| Part | Part pin | XIAO ESP32S3 pin |
|---|---|---|
| DRV8833 | AIN1 / AIN2 (left motor) | D0 / D1 |
| DRV8833 | BIN1 / BIN2 (right motor) | D2 / D3 |
| DRV8833 | VM | 4xAA (+) |
| OLED + VL53L0X | SDA / SCL | D4 / D5 |
| OLED + VL53L0X | VCC / GND | 3V3 / GND |
| MAX98357A | BCLK / LRC / DIN | D6 / D7 / D8 |
| MAX98357A | VIN / GND | 5V / GND |
| WS2812 stick | DIN / 5V / GND | D9 / 5V / GND |
| All GNDs | GND | common GND (incl. battery -) |

## Bill of materials

Full list: [`bom.csv`](bom.csv)

| Part | Qty | Purpose | Price (TRY) | USD | Link |
|---|---|---|---|---|---|
| Seeed Studio XIAO ESP32S3 Sense | 1 | Main board with camera and microphone | 3345.39 | 67.12 | [link](https://www.hepsiburada.com/xiao-esp32-s3-sense-kamera-ve-mikrofonlu-gelistirme-karti-pm-HBC0000RTFP7K) |
| 2WD Robot Car Kit (chassis + 2 TT motors + wheels + 4xAA holder) | 1 | Body and drive | 324.36 | 6.51 | [link](https://www.direnc.net/2wd-robot-araba-kit-2wd-smart-car) |
| DRV8833 DC Motor Driver Module | 1 | Drives the two motors | 42.23 | 0.85 | [link](https://www.direnc.net/drv8833-dc-ve-step-motor-surucu-modulu) |
| CJMCU-530 VL53L0X ToF Distance Sensor | 1 | Obstacle detection | 127.91 | 2.57 | [link](https://www.direnc.net/tof-arduino-mesafe-sensoru-modulu-cjmcu-530-vl53l0x) |
| 1.3 inch 128x64 OLED I2C 4-pin (white) | 1 | Robot face / eyes | 244.80 | 4.91 | [link](https://www.direnc.net/13-inc-4-pin-oled-ekran-modulu-ssd1306-i2c-beyaz) |
| 140-piece Jumper Wire Set | 1 | Wiring | 88.74 | 1.78 | [link](https://www.direnc.net/140-parca-jumper-set) |
| Mini Breadboard 170 points (blue) | 1 | Prototyping | 12.24 | 0.25 | [link](https://www.direnc.net/mini-yapiskanli-breadboard-lacivert) |
| GP Ultra Alkaline AA battery (4-pack) | 1 | Motor power | 97.92 | 1.96 | [link](https://www.direnc.net/gp-ultra-alkalin-pil-15v-aa-kalem-pil-4-adet) |
| Soldex 1.2mm Solder Tube | 1 | Solder | 500.86 | 10.05 | [link](https://www.direnc.net/12mm-tup-lehim-soldex) |
| Black M3 Standoff + Screw Set (200 pcs) | 1 | Screws/nuts for head, shell and base plate | 290.70 | 5.83 | [link](https://www.direnc.net/siyah-m3-distans-vida-seti-200-parca) |
| MAX98357A I2S 3W Class-D Amplifier Module | 1 | Drives the robot's own speaker (voice) | 115.44 | 2.32 | [link](https://www.komponentci.net/max98357-i2s-5v-3w-class-d-dijital-ses-yukseltici-amfi-modulu-pmu61917) |
| 8 Ohm 0.25W 29mm Speaker (wired) | 1 | Robot voice | 61.38 | 1.23 | [link](https://www.robotistan.com/8-ohm-0-25w-hoparlor-29mm) |
| WS2812 8-LED RGB Stick | 1 | Night light (Claude can switch it on) | 52.08 | 1.04 | [link](https://www.robotistan.com/ws2812-8li-serit-led) |
| Shipping - direnc.net (free over 1500 TRY) | 1 | Shipping | 0.00 | 0.00 | [link](https://www.direnc.net/odeme-ve-teslimat) |
| Shipping - hepsiburada.com (free) | 1 | Shipping | 0.00 | 0.00 | [link](https://www.hepsiburada.com/xiao-esp32-s3-sense-kamera-ve-mikrofonlu-gelistirme-karti-pm-HBC0000RTFP7K) |
| Shipping - komponentci.net (estimate; free only over 2000 TRY) | 1 | Shipping | 150.00 | 3.01 | [link](https://www.komponentci.net/kargo-icin-ne-kadar-ucret-odeyecegim-pmm5) |
| Shipping - robotistan.com (shown in cart) | 1 | Shipping | 149.00 | 2.99 | [link](https://www.robotistan.com) |
| **TOTAL (incl. shipping)** | | | **5603.05** | **112.42** | |

Prices checked 2026-12-05, 1 USD = 49.84 TRY. Soldering iron comes from Fabricate's separate soldering iron grant.

Cart screenshots: [`docs/carts/`](docs/carts/)

## Folders

- `firmware/` – robot firmware (XIAO ESP32S3)
- `software/` – laptop brain (Claude, vision, voice, Telegram, room guard, study timer, wake alarm)
- `cad/` – 3D design
- `JOURNAL.md` – journal
