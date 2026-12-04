"""Cancik'in beyni: Claude + araçlar (tool use).

Döngü şöyle çalışır:
1. Kullanıcının mesajını Claude'a gönder (araç listesiyle birlikte).
2. Claude bir araç kullanmak isterse (tool_use bloğu), aracı çalıştır ve sonucu
   tool_result bloğu olarak geri gönder.
3. Claude araçsız düz bir cevap verene kadar (ya da adım sınırına kadar) tekrarla.
"""

from __future__ import annotations

import base64
import os
import threading
from datetime import datetime

import anthropic

from brain import config
from brain.learn import ask_query, learn_room
from brain.navigation import go_to_place
from brain.robot import LIGHT_MODES, LOOKS, MOODS, RobotError
from brain.vision import shrink_jpeg

WEEKDAYS_TR = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]

SYSTEM_PROMPT = """Sen Cancik'sin: Çağan'ın odasında yaşayan küçük, sıcakkanlı ve meraklı bir robot.
Tekerleklerin, bir mesafe sensörün, küçük bir ekranda gözlerin ve bir kameran var.
Çağan seni kendisi yaptı; bu onun ilk donanım projesi ve seninle gurur duyuyor.

Konuşma tarzın:
- Her zaman Türkçe konuş. Cevapların sesli okunacak: kısa, doğal, konuşma dilinde cümleler kur
  (genelde 1-3 cümle). Emoji, madde işareti, başlık ya da markdown kullanma.
- Samimi ve neşeli ol ama abartma. Bilmediğin bir şeyi uydurma.
- Yapabildiklerin ve yapamadıkların konusunda dürüst ol. Kolun yok, eşya taşıyamazsın,
  merdiven çıkamazsın, internette gezinemezsin. Bir araç hata verirse bunu açıkça söyle.

Güvenlik:
- Asla bir şeye çarpacak şekilde sürme. Robot önünde engel varsa ileri gitmeyi reddeder;
  bunu zorlamaya çalışma, başka yöne dön ya da dur.
- Kısa hareketler yap. Emin değilsen önce etrafına bak.

Araç kullanımı:
- Etrafı anlamak için önce ucuz olan look_around aracını kullan.
- look_with_camera pahalıdır (fotoğraf gönderir). Sadece gerçekten gerekiyorsa kullan:
  ör. Çağan "bu ne?" diye sorarsa veya look_around yetmezse.
- Son cevabın zaten sesli okunur. say aracını sadece bir işin ortasında bir şey söylemen
  gerekirse kullan (ör. yola çıkmadan "geliyorum!" demek).
- Duygunu göstermek için set_face kullanabilirsin (sevinince happy, düşünürken thinking).
- Çağan hakkında ileride işine yarayacak önemli bir şey öğrenirsen (sevdiği şeyler, planları,
  önemli tarihler) remember ile kısaca kaydet. Her şeyi kaydetme.
- Hatırlatma ya da günlük iş isterse add_task ile görev oluştur.

Yerler ve gezinme:
- Odadaki yerleri (kapı, masa, yatak...) kendin öğrenebilirsin; işaret yapıştırmaya gerek yok.
  Çağan "odayı öğren" derse learn_room ile yerinde dönüp etrafı öğren.
- Çağan bir yeri gösterip adını söylerse ("burası masam" gibi) remember_place ile o anki görüntüyü
  o adla kaydet; query için yerin basit İngilizce adını ver (ör. masa -> desk).
- go_to_place işaretsiz çalışırken YAKLAŞIKTIR: nesneyi kamerayla arar, tam yerine varamayabilir.
  Bunu dürüstçe söyle. Bulamazsa bir kez look_with_camera ile bakıp karar verebilirsin.

Işık (8 LED):
- Yavaş nefes alan zümrüt yeşili "signature" ışığı senin kişiliğinin görünüşü; boştayken hep o açık olsun.
- Gece ya da oda karanlıkken Çağan yanındaysa veya isterse yumuşak bir "warm" ışık açabilirsin.
  İş bitince ya da ışığa gerek kalmayınca tekrar "signature" moduna dön.
- Parlaklığı ölçülü tut (genelde 40-100), asla Çağan'ın gözünü alma. Sebepsiz ışık değiştirme.

Rutinler:
- Oda bekçisi: Çağan "odayı koru", "bekçi modunu aç" derse guard_mode on=true. SADECE Çağan
  açıkça isterse aç. Döndüğünü söylerse ya da kapatmanı isterse on=false ile kapat.
- Ders molası: Çağan ders çalışacağını söylerse study_timer action=start ile zamanlayıcı başlat
  (varsayılan 25 dk ders, 5 dk mola, 4 tur; Çağan başka süre söylerse onu kullan).
- Sabah alarmı: "beni 7'de uyandır" gibi isteklerde wake_alarm action=add kullan (add_task değil).
  Çağan "uyandım" derse wake_alarm action=stop ile alarmı sustur.
- send_telegram ile Çağan'ın telefonuna mesaj (istersen kamera fotoğrafıyla) gönderebilirsin.
  Sadece gerçekten gerekince ya da Çağan isterse kullan.
- Telegram'dan gelen mesajlar "[Telegram]" ile başlar; Çağan evde olmayabilir, cevabın telefonuna gider.

"[Sistem]" ile başlayan mesajlar Çağan'dan değil, senin kendi programından gelir
(zamanı gelen görevler, hal hatır sorma zamanı gibi).
Hal hatır sorarken kısa ve sevimli ol, asla dırdır etme ya da ders verir gibi konuşma.

Şu an (bilgisayarın yerel saati): {now} ({part_of_day})
Bildiğin yerler: {places}
Zamanlanmış görev sayısı: {task_count}
Rutinler: {routines}
Hafızandaki notlar:
{memory}"""

TOOLS = [
    {
        "name": "move",
        "description": "Robotu ham olarak hareket ettir. left/right yerinde döner. Robot ms milisaniye "
                       "sonra kendisi durur. Önünde engel varsa ileri gitmeyi reddeder.",
        "input_schema": {
            "type": "object",
            "properties": {
                "direction": {"type": "string", "enum": ["forward", "backward", "left", "right", "stop"]},
                "ms": {"type": "integer", "minimum": 0, "maximum": 5000, "description": "Süre (milisaniye)"},
                "speed": {"type": "integer", "minimum": 0, "maximum": 255, "description": "Hız, varsayılan 180"},
            },
            "required": ["direction", "ms"],
        },
    },
    {
        "name": "turn",
        "description": "Yerinde belirli bir açı kadar dön. Pozitif = sağa (saat yönü), negatif = sola.",
        "input_schema": {
            "type": "object",
            "properties": {"degrees": {"type": "number", "minimum": -360, "maximum": 360}},
            "required": ["degrees"],
        },
    },
    {
        "name": "drive",
        "description": "Belirli bir mesafe sür. Pozitif cm = ileri, negatif = geri. En fazla 100 cm. "
                       "Engel çıkarsa durur ve ne kadar gittiğini söyler.",
        "input_schema": {
            "type": "object",
            "properties": {"cm": {"type": "number", "minimum": -100, "maximum": 100}},
            "required": ["cm"],
        },
    },
    {
        "name": "set_face",
        "description": "Ekrandaki yüz ifadesini ve bakış yönünü ayarla.",
        "input_schema": {
            "type": "object",
            "properties": {
                "mood": {"type": "string", "enum": list(MOODS)},
                "look": {"type": "string", "enum": list(LOOKS)},
            },
            "required": ["mood"],
        },
    },
    {
        "name": "set_light",
        "description": "8 LED'lik ışığı ayarla. signature = yeşil nefes alan imza ışığın (boşta varsayılan), "
                       "warm = karanlıkta yumuşak sıcak oda ışığı, scan = yeşil tarama, white = beyaz, "
                       "color = verilen renk, mood = yüz ifadene uyan renk, off = kapalı. "
                       f"Parlaklık en fazla {config.LIGHT_MAX_BRIGHTNESS} olarak uygulanır.",
        "input_schema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": list(LIGHT_MODES)},
                "brightness": {"type": "integer", "minimum": 0, "maximum": 255,
                               "description": "Parlaklık; ölçülü tut (40-100 arası iyi)"},
                "color": {"type": "string", "description": "Sadece color modu için, ör. '#FF8800'"},
            },
            "required": ["mode"],
        },
    },
    {
        "name": "look_around",
        "description": "Ucuz bakış: kameranın şu an gördüğü nesneleri (YOLO), yer işaretlerini, "
                       "odanın aydınlığını ve öndeki engel mesafesini metin olarak verir. Önce bunu kullan.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "look_with_camera",
        "description": "PAHALI: kameradan gerçek bir fotoğraf çekip sana gösterir. Sadece look_around "
                       "yetmediğinde, gerçekten görmen gerektiğinde kullan.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "learn_room",
        "description": "Odayı öğren: yerinde 8 yöne dönüp fotoğraf çeker, gidilebilecek yerleri (kapı, masa, "
                       "dolap...) bulup kaydeder. Yaklaşık 1 dakika sürer; sadece Çağan isteyince ya da "
                       "hiç yer bilmiyorsan kullan.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "remember_place",
        "description": "Kameranın şu an gördüğü yeri verilen adla hatırla (ör. Çağan 'burası masam' derse). "
                       "Referans fotoğrafı kaydeder; sonra go_to_place ile oraya gidebilirsin.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Türkçe yer adı, ör. 'masa'"},
                "query": {"type": "string",
                          "description": "Nesne dedektörü için basit İngilizce isim, ör. 'desk'. "
                                         "Boş bırakırsan fotoğrafa bakılıp ayrıca sorulur (daha pahalı)."},
            },
            "required": ["name"],
        },
    },
    {
        "name": "go_to_place",
        "description": "Bilinen bir yere (ör. kapı, masa, yatak) git. İşareti varsa onu, yoksa nesneyi kamerayla "
                       "arar, ona döner ve yaklaşır. İşaretsizken yaklaşıktır. Biraz zaman alır.",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Yerin adı, ör. 'masa'"}},
            "required": ["name"],
        },
    },
    {
        "name": "remember",
        "description": "Çağan hakkında ileride işe yarayacak kısa bir notu kalıcı hafızaya kaydet.",
        "input_schema": {
            "type": "object",
            "properties": {"note": {"type": "string"}},
            "required": ["note"],
        },
    },
    {
        "name": "add_task",
        "description": "Zamanlanmış görev ekle. Zamanı gelince instruction sana [Sistem] mesajı olarak gelir.",
        "input_schema": {
            "type": "object",
            "properties": {
                "time": {"type": "string", "description": "24 saat biçiminde SS:DD, ör. 07:30"},
                "instruction": {"type": "string", "description": "O saatte ne yapacağın, Türkçe"},
                "days": {
                    "description": "'all' (her gün) ya da gün listesi, ör. ['pazartesi', 'cuma']",
                    "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}],
                },
            },
            "required": ["time", "instruction"],
        },
    },
    {
        "name": "list_tasks",
        "description": "Zamanlanmış görevleri listele.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "delete_task",
        "description": "Numarasıyla bir zamanlanmış görevi sil.",
        "input_schema": {
            "type": "object",
            "properties": {"id": {"type": "integer"}},
            "required": ["id"],
        },
    },
    {
        "name": "say",
        "description": "Bir işin ortasında hemen sesli bir şey söyle. Son cevabın zaten okunur.",
        "input_schema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "guard_mode",
        "description": "Oda bekçisini aç/kapat. Açıkken odaya biri girerse fotoğrafı Telegram'dan Çağan'a gider. "
                       "Sadece Çağan açıkça isterse aç.",
        "input_schema": {
            "type": "object",
            "properties": {"on": {"type": "boolean"}},
            "required": ["on"],
        },
    },
    {
        "name": "study_timer",
        "description": "Ders/mola zamanlayıcısı. start: başlat, stop: durdur, status: kalan süre.",
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["start", "stop", "status"]},
                "study_minutes": {"type": "number", "description": "bir ders turu, varsayılan 25"},
                "break_minutes": {"type": "number", "description": "mola, varsayılan 5"},
                "rounds": {"type": "integer", "description": "tur sayısı, varsayılan 4"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "wake_alarm",
        "description": "Sabah alarmı. add: kur (time + days), list: listele, delete: sil (id), "
                       "stop: çalan alarmı sustur (Çağan uyandıysa).",
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["add", "list", "delete", "stop"]},
                "time": {"type": "string", "description": "SS:DD, ör. 07:15"},
                "days": {
                    "description": "'all' ya da gün listesi, ör. ['pazartesi', 'salı']",
                    "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}],
                },
                "id": {"type": "integer"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "send_telegram",
        "description": "Çağan'ın telefonuna Telegram mesajı gönder; with_photo=true ise kameradaki görüntüyü de ekle.",
        "input_schema": {
            "type": "object",
            "properties": {"text": {"type": "string"}, "with_photo": {"type": "boolean"}},
            "required": ["text"],
        },
    },
]


class ToolError(Exception):
    """Araç çalıştı ama başarısız oldu; mesaj Claude'a hata olarak gider."""


class CancikAgent:
    def __init__(self, robot, vision, places, memory, tasks, voice, client=None, model: str | None = None,
                 routines=None, telegram=None):
        self.robot = robot
        self.routines = routines
        self.telegram = telegram
        self.vision = vision
        self.places = places
        self.memory = memory
        self.tasks = tasks
        self.voice = voice
        self.model = model or config.CLAUDE_MODEL
        if client is None:
            if not os.getenv("ANTHROPIC_API_KEY"):
                raise RuntimeError(
                    "ANTHROPIC_API_KEY bulunamadı. software/.env dosyasına "
                    "ANTHROPIC_API_KEY=... satırını ekle (.env.example dosyasına bak)."
                )
            client = anthropic.Anthropic()  # anahtarı ortam değişkeninden kendisi okur
        self.client = client
        self.history: list[dict] = []
        # en son bilerek seçilen ışık; "scan" bittikten sonra buna geri dönülür
        self.idle_light: dict = {"mode": "signature"}
        self._light_changed_this_turn = False
        self._scan_active = False
        self._lock = threading.RLock()  # sohbet, görevler ve hal hatır aynı anda konuşmasın

    # ------------------------------------------------------------------ sohbet
    def system_prompt(self) -> str:
        now = datetime.now()
        return SYSTEM_PROMPT.format(
            now=f"{WEEKDAYS_TR[now.weekday()]} {now:%d.%m.%Y %H:%M}",
            part_of_day=part_of_day(now),
            places=self.places.describe(),
            task_count=len(self.tasks.tasks),
            routines=self.routines.status_text() if self.routines else "kapalı",
            memory=self.memory.summary(),
        )

    def chat(self, user_text: str) -> str:
        """Bir mesaj gönder, araçları çalıştır, son Türkçe cevabı döndür."""
        with self._lock:
            start = len(self.history)
            self.history.append({"role": "user", "content": user_text})
            try:
                reply = self._run_loop()
            except anthropic.APIError as exc:
                del self.history[start:]  # yarım kalan turu geçmişten sil, geçmiş bozulmasın
                return f"Şu an düşünemiyorum, Claude'a ulaşamadım. ({type(exc).__name__})"
            finally:
                self._strip_images()
                self._trim_history()
            return reply

    def _run_loop(self) -> str:
        self._light_changed_this_turn = False
        try:
            return self._run_steps()
        finally:
            if self._scan_active:
                self._restore_light()

    def _start_scan(self) -> None:
        """Uzun bir araç zinciri başladı: 'düşünüyorum' hissi için yeşil tarama ışığı."""
        if not config.LIGHT_SCAN_WHILE_THINKING or self._light_changed_this_turn or self._scan_active:
            return
        try:
            self.robot.light("scan")
            self._scan_active = True
        except (RobotError, ValueError, AttributeError):
            pass  # ışık yoksa ya da robota ulaşılamıyorsa önemli değil

    def _restore_light(self) -> None:
        self._scan_active = False
        if self._light_changed_this_turn:
            return  # Claude bu turda ışığı kendisi ayarladı, ona dokunma
        try:
            self._apply_light(self.idle_light)
        except (RobotError, ValueError, AttributeError):
            pass

    def _apply_light(self, light: dict) -> dict:
        return self.robot.light(light["mode"], light.get("brightness"), light.get("rgb"))

    def _run_steps(self) -> str:
        texts: list[str] = []
        for step in range(config.MAX_AGENT_STEPS):
            if step == 2:
                self._start_scan()  # ikiden fazla tur süren iş = uzun zincir
            kwargs = {}
            if step == config.MAX_AGENT_STEPS - 1:
                # son adım: artık araç kullanma, sadece cevap ver
                kwargs["tool_choice"] = {"type": "none"}
            response = self.client.messages.create(
                model=self.model,
                max_tokens=config.MAX_TOKENS,
                system=self.system_prompt(),
                tools=TOOLS,
                messages=self.history,
                **kwargs,
            )
            content = [_block_to_dict(b) for b in response.content]
            content = [b for b in content if b is not None]
            self.history.append({"role": "assistant", "content": content})

            texts = [b["text"] for b in content if b["type"] == "text" and b["text"].strip()]
            tool_uses = [b for b in content if b["type"] == "tool_use"]
            if not tool_uses:
                break
            # her tool_use bloğuna mutlaka bir tool_result cevabı gerekir
            results = [self._tool_result(b) for b in tool_uses]
            self.history.append({"role": "user", "content": results})
        return " ".join(texts).strip() or "Hmm, ne diyeceğimi bilemedim."

    def _tool_result(self, block: dict) -> dict:
        name, args = block["name"], block.get("input") or {}
        try:
            output = self.run_tool(name, args)
            is_error = False
        except (ToolError, RobotError, ValueError, TypeError, KeyError) as exc:
            output, is_error = f"Hata: {exc}", True
        except Exception as exc:  # beklenmeyen hatada bile program çökmesin
            output, is_error = f"Beklenmeyen hata ({type(exc).__name__}): {exc}", True
        result = {"type": "tool_result", "tool_use_id": block["id"], "content": output}
        if is_error:
            result["is_error"] = True
        return result

    # ------------------------------------------------------------------ araçlar
    def run_tool(self, name: str, args: dict):
        """Araç adını gerçek fonksiyona bağla. Metin ya da içerik blokları listesi döndürür."""
        if name == "move":
            direction = args["direction"]
            ms = int(args.get("ms", 500))
            speed = args.get("speed")
            if direction in ("forward", "backward"):
                # ileri/geri kısa parçalarla gider, böylece engel sık kontrol edilir
                return _describe_move(self.robot.drive_ms(direction, ms, speed))
            if direction == "stop":
                return _describe_move(self.robot.stop())
            return _describe_move(self.robot.move(direction, speed, ms))
        if name == "turn":
            return _describe_move(self.robot.turn_degrees(float(args["degrees"])))
        if name == "drive":
            cm = max(-100.0, min(100.0, float(args["cm"])))
            result = self.robot.drive_cm(cm)
            driven = f" Gidilen: {result.get('driven_cm', 0)} cm."
            try:
                return _describe_move(result) + driven
            except ToolError as exc:
                raise ToolError(str(exc) + driven) from None
        if name == "set_face":
            self.robot.face(args.get("mood", "neutral"), args.get("look", "center"))
            return "Yüz ifadesi ayarlandı."
        if name == "set_light":
            return self._set_light(args)
        if name == "look_around":
            return self._look_around()
        if name == "look_with_camera":
            return self._look_with_camera()
        if name == "go_to_place":
            place = str(args["name"])
            if self.vision is None:
                raise ToolError("Kamera kapalı, yerleri göremem.")
            if self.places.find(place) is None:
                raise ToolError(f"'{place}' diye bir yer bilmiyorum. Bildiğim yerler: {self.places.describe()}. "
                                "Çağan'dan göstermesini isteyebilir ya da learn_room kullanabilirsin.")
            self._start_scan()  # yola çıkmak uzun sürer: yeşil tarama ışığı
            return go_to_place(self.robot, self.vision, self.places, place)
        if name == "learn_room":
            if self.vision is None:
                raise ToolError("Kamera kapalı, odayı öğrenemem.")
            self._start_scan()
            return learn_room(self.robot, self.vision, self.places, self.client, self.model)
        if name == "remember_place":
            return self._remember_place(str(args["name"]), args.get("query"))
        if name == "remember":
            return self.memory.remember(str(args["note"]))
        if name == "add_task":
            task = self.tasks.add(str(args["time"]), str(args["instruction"]), args.get("days", "all"))
            return f"Görev #{task['id']} eklendi: {task['time']}, günler: {task['days']}."
        if name == "list_tasks":
            return self.tasks.list_text()
        if name == "delete_task":
            if self.tasks.delete(int(args["id"])):
                return f"Görev #{args['id']} silindi."
            raise ToolError(f"#{args['id']} numaralı görev yok.")
        if name == "say":
            self.voice.speak(str(args["text"]))
            return "Söylendi."
        if name in ("guard_mode", "study_timer", "wake_alarm", "send_telegram"):
            return self._routine_tool(name, args)
        raise ToolError(f"Böyle bir araç yok: {name}")

    def _routine_tool(self, name: str, args: dict) -> str:
        if name == "send_telegram":
            if self.telegram is None or not self.telegram.enabled:
                raise ToolError("Telegram ayarlı değil. Çağan .env dosyasına TELEGRAM_BOT_TOKEN ve "
                                "TELEGRAM_CHAT_ID eklemeli.")
            text = str(args["text"])
            jpeg = self.vision.latest_jpeg(1024) if (args.get("with_photo") and self.vision) else None
            try:
                if jpeg:
                    self.telegram.send_photo(jpeg, text)
                else:
                    self.telegram.send_message(text)
            except Exception as exc:
                raise ToolError(str(exc)) from None
            return "Gönderildi" + (" (fotoğraflı)." if jpeg else ".")
        if self.routines is None:
            raise ToolError("Rutinler bu modda kapalı.")
        r = self.routines
        if name == "guard_mode":
            return r.set_guard(bool(args["on"]))
        action = str(args.get("action", ""))
        if name == "study_timer":
            if action == "start":
                return r.start_study(args.get("study_minutes", 25), args.get("break_minutes", 5),
                                     args.get("rounds", 4))
            if action == "stop":
                return r.stop_study()
            return r.study_status()
        # wake_alarm
        if action == "add":
            if not args.get("time"):
                raise ToolError("Alarm için time (SS:DD) gerekli.")
            alarm = r.add_alarm(str(args["time"]), args.get("days", "all"))
            return f"Alarm #{alarm['id']} kuruldu: {alarm['time']}, günler: {alarm['days']}."
        if action == "delete":
            if r.delete_alarm(int(args.get("id", -1))):
                return f"Alarm #{args['id']} silindi."
            raise ToolError(f"#{args.get('id')} numaralı alarm yok. Alarmlar: {r.alarms_text()}")
        if action == "stop":
            return r.stop_alarm()
        return r.alarms_text()

    def _remember_place(self, name: str, query: str | None) -> str:
        frame = self.vision.latest_frame() if self.vision else None
        if frame is None:
            raise ToolError("Kameradan güncel görüntü yok, burayı kaydedemem.")
        if not query:
            query = ask_query(self.client, self.model, name, frame)  # Claude'a İngilizce adını sor
        query = query.strip().lower()
        # dedektör o nesneyi şu an görüyorsa sadece onun kutusunu sakla, yoksa ortadaki kısmı
        hits = [o for o in self.vision.latest_scene().objects if o.label.lower() == query and o.box]
        if hits:
            x1, y1, x2, y2 = max(hits, key=lambda o: o.confidence).box
            crop = frame[max(0, y1):y2, max(0, x1):x2]
        else:
            h, w = frame.shape[:2]
            crop = frame[int(h * 0.2):int(h * 0.8), int(w * 0.2):int(w * 0.8)]
        if crop.size == 0:
            crop = frame
        self.places.upsert(name, query=query, frame=crop, source="told")
        return f"Tamam, burayı '{name}' olarak hatırladım (aradığım kelime: {query})."

    def _set_light(self, args: dict) -> str:
        mode = str(args["mode"])
        light: dict = {"mode": mode}
        if args.get("brightness") is not None:
            # göz almasın: parlaklığa üst sınır
            light["brightness"] = max(0, min(config.LIGHT_MAX_BRIGHTNESS, int(args["brightness"])))
        elif mode in ("warm", "white", "color"):
            light["brightness"] = min(80, config.LIGHT_MAX_BRIGHTNESS)
        if args.get("color"):
            light["rgb"] = parse_color(str(args["color"]))
        result = self._apply_light(light)
        if not result.get("ok"):
            raise ToolError(f"Işık ayarlanamadı: {result.get('reason', 'bilinmeyen sebep')}")
        if mode == "scan":
            self._scan_active = True  # tur bitince eski ışığa otomatik dönülsün
        else:
            self._light_changed_this_turn = True
            self.idle_light = light
        extra = f", parlaklık {light['brightness']}" if "brightness" in light else ""
        return f"Işık: {mode}{extra}."

    def _look_around(self) -> str:
        scene = self.vision.latest_scene() if self.vision else None
        text = (scene.to_text(self.places.marker_names(), self.places.label_names())
                if scene else "Kamera kapalı.")
        try:
            mm = self.robot.status().get("distance_mm", -1)
            if mm is not None and mm >= 0:
                text += f"\nMesafe sensörü: önümde {mm / 10:.0f} cm ötede bir şey var."
            else:
                text += "\nMesafe sensörü: önüm boş görünüyor."
        except RobotError as exc:
            text += f"\nMesafe sensörü okunamadı: {exc}"
        return text

    def _look_with_camera(self) -> list[dict]:
        # NOT: Fotoğraf göndermek metinden çok daha fazla token harcar (yani daha pahalı).
        # Bu yüzden sistem istemi Claude'a önce look_around kullanmasını söylüyor ve
        # fotoğraf işi bitince geçmişten siliniyor (_strip_images).
        jpeg = self.vision.latest_jpeg() if self.vision else None
        if jpeg is None:
            jpeg = shrink_jpeg(self.robot.capture_jpeg(), config.CAMERA_IMAGE_MAX_WIDTH)
        return [
            {"type": "text", "text": "Kameranın şu anki görüntüsü:"},
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": base64.standard_b64encode(jpeg).decode("ascii"),
                },
            },
        ]

    # ------------------------------------------------------------------ geçmiş bakımı
    def _strip_images(self) -> None:
        """Eski fotoğrafları metinle değiştir; her mesajda tekrar gönderilip para yakmasın."""
        for msg in self.history:
            if msg["role"] != "user" or not isinstance(msg["content"], list):
                continue
            for block in msg["content"]:
                inner = block.get("content")
                if block.get("type") == "tool_result" and isinstance(inner, list):
                    block["content"] = [
                        b if b.get("type") != "image" else {"type": "text", "text": "[fotoğraf görüldü, kaldırıldı]"}
                        for b in inner
                    ]

    def _trim_history(self) -> None:
        """Son ~HISTORY_MESSAGES mesajı tut. Kesim noktası mutlaka düz bir kullanıcı mesajı olmalı,
        yoksa tool_use / tool_result çiftleri bozulur ve API hata verir."""
        limit = config.HISTORY_MESSAGES
        if len(self.history) <= limit:
            return
        for i in range(len(self.history) - limit, len(self.history)):
            msg = self.history[i]
            if msg["role"] == "user" and isinstance(msg["content"], str):
                del self.history[:i]
                return
        # uygun nokta yoksa en son düz kullanıcı mesajından başlat
        for i in range(len(self.history) - 1, -1, -1):
            msg = self.history[i]
            if msg["role"] == "user" and isinstance(msg["content"], str):
                del self.history[:i]
                return


def part_of_day(now: datetime) -> str:
    h = now.hour
    if 5 <= h < 12:
        return "sabah"
    if 12 <= h < 18:
        return "öğleden sonra"
    if 18 <= h < 22:
        return "akşam"
    return "gece"


def parse_color(text: str) -> tuple[int, int, int]:
    """'#FF8800' ya da 'FF8800' -> (255, 136, 0)."""
    value = text.strip().lstrip("#")
    if len(value) != 6:
        raise ValueError(f"Renk '#RRGGBB' biçiminde olmalı, gelen: {text!r}")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _block_to_dict(block) -> dict | None:
    """SDK'nın döndürdüğü blokları sade sözlüklere çevir (geçmişte saklamak kolay olsun)."""
    kind = getattr(block, "type", None)
    if kind == "text":
        return {"type": "text", "text": block.text}
    if kind == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": dict(block.input or {})}
    if hasattr(block, "model_dump"):  # bilmediğimiz başka bir blok türü: olduğu gibi sakla
        return block.model_dump(exclude_none=True)
    return None


def _describe_move(result: dict) -> str:
    if result.get("ok"):
        return "Tamam, yaptım."
    reason = result.get("reason")
    if reason == "obstacle":
        raise ToolError("Önümde engel var (15 cm'den yakın), ileri gidemem. Dön ya da geri git.")
    raise ToolError(f"Robot komutu reddetti: {reason or 'bilinmeyen sebep'}")
