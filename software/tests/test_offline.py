"""İnternetsiz testler: gerçek API yok, gerçek robot yok, YOLO ağırlığı indirilmez.

Çalıştır (software/ klasöründen):  python -m pytest -q tests
"""

from __future__ import annotations

import base64
import copy
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pytest
import requests
from anthropic import types as at

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from brain import config  # noqa: E402
from brain.agent import CancikAgent  # noqa: E402
from brain.memory import Memory  # noqa: E402
from brain.places import Places, go_to_marker  # noqa: E402
from brain.robot import FakeRobot, RobotError  # noqa: E402
from brain.tasks import Scheduler, TaskStore  # noqa: E402
from brain.vision import Marker, Scene, Vision, detect_markers, encode_jpeg  # noqa: E402
from brain.voice import Voice  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from make_markers import make_marker  # noqa: E402


# ---------------------------------------------------------------- ortak sahte parçalar
@pytest.fixture(autouse=True)
def fast_config(monkeypatch, tmp_path):
    # testler hızlı olsun ve gerçek data/ klasörüne dokunmasın
    monkeypatch.setattr(config, "VISION_SETTLE_S", 0.0)
    monkeypatch.setattr(config, "MOVE_SETTLE_S", 0.0)
    monkeypatch.setattr(config, "TTS_DIR", tmp_path / "tts")
    monkeypatch.setattr(config, "AUDIO_SERVER_PORT", 0)


class FakeVision:
    """Robotun yönüne göre işareti gösteren sahte kamera. İşaret 90 derecede duruyor."""

    def __init__(self, robot: FakeRobot, marker_id=1, marker_heading=90.0, visible=True):
        self.robot = robot
        self.marker_id = marker_id
        self.marker_heading = marker_heading
        self.visible = visible

    def latest_scene(self) -> Scene:
        markers = []
        diff = (self.marker_heading - self.robot.heading_deg + 180) % 360 - 180
        if self.visible and abs(diff) <= 31:
            size = 0.05 + 0.01 * self.robot.position_cm
            markers.append(Marker(id=self.marker_id, x=diff / 31, size=size))
        return Scene([], markers, time.time())

    def wait_for_fresh(self, since, timeout=2.0):
        return self.latest_scene()

    def latest_jpeg(self, max_width=None):
        return encode_jpeg(np.zeros((48, 64, 3), np.uint8))

    def latest_frame(self):
        return np.zeros((240, 320, 3), np.uint8)


def msg(content, stop_reason):
    return at.Message(
        id="msg_test", type="message", role="assistant", model="claude-haiku-5-5",
        content=content, stop_reason=stop_reason, stop_sequence=None,
        usage=at.Usage(input_tokens=1, output_tokens=1),
    )


class FakeClient:
    """messages.create çağrılarını kaydeden ve sıradaki hazır cevabı veren sahte Anthropic istemcisi."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        return self.responses.pop(0)


class SilentVoice:
    def __init__(self):
        self.said = []

    def speak(self, text):
        self.said.append(text)
        return "text"


def make_agent(tmp_path, responses, robot=None, vision="auto"):
    robot = robot or FakeRobot(verbose=False)
    if vision == "auto":
        vision = FakeVision(robot)
    client = FakeClient(responses)
    agent = CancikAgent(
        robot, vision, Places(tmp_path / "places.json"), Memory(tmp_path / "memory.json"),
        TaskStore(tmp_path / "tasks.json"), SilentVoice(), client=client,
    )
    return agent, client, robot


# ---------------------------------------------------------------- ajan
def test_tool_use_round_trip(tmp_path):
    responses = [
        msg([at.TextBlock(type="text", text="Bakayım."),
             at.ToolUseBlock(type="tool_use", id="tu_1", name="set_face", input={"mood": "happy"}),
             at.ToolUseBlock(type="tool_use", id="tu_2", name="drive", input={"cm": 20})], "tool_use"),
        msg([at.TextBlock(type="text", text="Yirmi santim ilerledim!")], "end_turn"),
    ]
    agent, client, robot = make_agent(tmp_path, responses)
    reply = agent.chat("biraz ileri git")

    assert reply == "Yirmi santim ilerledim!"
    assert robot.mood == "happy"
    assert robot.position_cm == 20
    # ikinci istekte tool_result blokları doğru sırada ve doğru id ile gitmeli
    second = client.calls[1]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    results = second[2]["content"]
    assert [r["tool_use_id"] for r in results] == ["tu_1", "tu_2"]
    assert all(r["type"] == "tool_result" and not r.get("is_error") for r in results)
    assert client.calls[0]["model"] == "claude-haiku-5-5"
    assert "Cancik" in client.calls[0]["system"]
    assert {t["name"] for t in client.calls[0]["tools"]} >= {"move", "look_with_camera", "go_to_place", "say"}


def test_tool_errors_go_back_to_model(tmp_path):
    robot = FakeRobot(verbose=False, obstacle_mm=100)  # önünde engel var
    responses = [
        msg([at.ToolUseBlock(type="tool_use", id="a", name="drive", input={"cm": 30}),
             at.ToolUseBlock(type="tool_use", id="b", name="fly", input={})], "tool_use"),
        msg([at.TextBlock(type="text", text="Önümde engel var, gidemem.")], "end_turn"),
    ]
    agent, client, _ = make_agent(tmp_path, responses, robot=robot)
    assert agent.chat("ileri git") == "Önümde engel var, gidemem."
    results = client.calls[1]["messages"][2]["content"]
    assert results[0]["is_error"] and "engel" in results[0]["content"]
    assert results[1]["is_error"] and "fly" in results[1]["content"]


def test_max_steps_forces_final_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MAX_AGENT_STEPS", 3)
    loop = [msg([at.ToolUseBlock(type="tool_use", id=f"t{i}", name="list_tasks", input={})], "tool_use")
            for i in range(2)]
    agent, client, _ = make_agent(tmp_path, loop + [msg([at.TextBlock(type="text", text="Bitti.")], "end_turn")])
    assert agent.chat("görevlerim ne") == "Bitti."
    assert client.calls[-1]["tool_choice"] == {"type": "none"}
    assert "tool_choice" not in client.calls[0]


def test_camera_image_sent_then_stripped(tmp_path):
    responses = [
        msg([at.ToolUseBlock(type="tool_use", id="cam", name="look_with_camera", input={})], "tool_use"),
        msg([at.TextBlock(type="text", text="Karanlık görünüyor.")], "end_turn"),
    ]
    agent, client, _ = make_agent(tmp_path, responses)
    agent.chat("ne görüyorsun")
    sent = client.calls[1]["messages"][2]["content"][0]["content"]
    image = [b for b in sent if b["type"] == "image"][0]
    assert image["source"]["media_type"] == "image/jpeg" and image["source"]["type"] == "base64"
    # tur bitince fotoğraf geçmişten silinmeli (her mesajda tekrar gitmesin)
    kept = agent.history[2]["content"][0]["content"]
    assert all(b["type"] != "image" for b in kept)


def test_history_trim_keeps_valid_start(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HISTORY_MESSAGES", 4)
    responses = []
    for i in range(4):
        responses.append(msg([at.ToolUseBlock(type="tool_use", id=f"x{i}", name="list_tasks", input={})], "tool_use"))
        responses.append(msg([at.TextBlock(type="text", text=f"cevap {i}")], "end_turn"))
    agent, _, _ = make_agent(tmp_path, responses)
    for i in range(4):
        agent.chat(f"mesaj {i}")
    first = agent.history[0]
    assert first["role"] == "user" and isinstance(first["content"], str)
    assert first["content"] == "mesaj 3"


def test_agent_tools_tasks_memory_places(tmp_path):
    agent, _, robot = make_agent(tmp_path, [])
    assert "eklendi" in agent.run_tool("add_task", {"time": "7:30", "instruction": "Çağan'ı uyandır",
                                                   "days": ["Pazartesi", "cuma"]})
    assert "07:30" in agent.run_tool("list_tasks", {})
    assert "silindi" in agent.run_tool("delete_task", {"id": 1})
    assert agent.run_tool("remember", {"note": "Çağan pizzayı sever"}) == "Not kaydedildi."
    agent.places.set_marker(1, "masa")  # isteğe bağlı işaret: FakeVision işaret 1'i gösteriyor
    assert "vardım" in agent.run_tool("go_to_place", {"name": "MASA"})
    assert "Mesafe sensörü" in agent.run_tool("look_around", {})


# ---------------------------------------------------------------- görevler
def test_task_due_check(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    daily = store.add("08:00", "Günaydın de", "all")
    weekend = store.add("10:00", "Hafta sonu planı sor", ["cumartesi", "pazar"])
    assert weekend["days"] == ["sat", "sun"]

    monday_0805 = datetime(2026, 11, 30, 8, 5)  # Pazartesi
    assert [t["id"] for t in store.due_tasks(monday_0805)] == [daily["id"]]
    assert store.due_tasks(datetime(2026, 11, 30, 7, 59)) == []  # henüz erken
    assert store.due_tasks(datetime(2026, 11, 30, 9, 30)) == []  # çok geç kaldı, atla
    # Cumartesi 10:01: hafta sonu görevi çalışır, 08:00 görevi ise 2 saat geçtiği için atlanır
    assert [t["id"] for t in store.due_tasks(datetime(2026, 12, 5, 10, 1))] == [weekend["id"]]
    assert [t["id"] for t in store.due_tasks(datetime(2026, 12, 5, 8, 1))] == [daily["id"]]

    ran = []
    sched = Scheduler(store, ran.append)
    assert len(sched.check_once(monday_0805)) == 1
    assert sched.check_once(monday_0805) == []  # aynı gün ikinci kez çalışmaz
    assert ran[0]["instruction"] == "Günaydın de"
    # dosyadan yeniden yükleyince de "bugün çalıştı" bilgisi korunmalı
    assert TaskStore(tmp_path / "tasks.json").due_tasks(monday_0805) == []
    with pytest.raises(ValueError):
        store.add("25:99", "olmaz")


# ---------------------------------------------------------------- hafıza
def test_memory_save_load(tmp_path):
    path = tmp_path / "memory.json"
    mem = Memory(path, max_notes=3)
    assert mem.summary() == "(Henüz kayıtlı not yok.)"
    for note in ["not 1", "not 2", "not 3", "not 4"]:
        mem.remember(note)
    assert mem.remember("NOT 4") == "Bunu zaten biliyordum."
    mem.set_checkin(datetime(2026, 12, 1, 15, 0))

    again = Memory(path, max_notes=3)
    assert [n["text"] for n in again.notes()] == ["not 2", "not 3", "not 4"]  # en eski silindi
    assert "not 4" in again.summary(count=2) and "not 2" not in again.summary(count=2)
    assert again.last_checkin() == datetime(2026, 12, 1, 15, 0)


# ---------------------------------------------------------------- yerler
def test_places_mapping(tmp_path):
    places = Places(tmp_path / "places.json")
    # varsayılan yerler işaretsiz, İngilizce arama kelimeleriyle gelir
    assert places.find("KAPI").query == "door" and places.find("Kapı").marker_id is None
    assert places.find("desk").name == "masa"
    assert places.find("mutfak") is None
    places.set_marker(3, "Mutfak")
    places.set_marker(3, "masa")  # aynı işaret başka yere taşınınca eskisinden silinir
    again = Places(tmp_path / "places.json")
    assert again.find("mutfak").marker_id is None and again.id_for("masa") == 3
    assert again.find("3").name == "masa"
    assert again.marker_names() == {3: "masa"} and again.label_names()["desk"] == "masa"
    assert again.queries()[:3] == ["door", "desk", "bed"]


def test_places_old_format_is_migrated(tmp_path):
    path = tmp_path / "places.json"
    path.write_text('{"0": "kapı", "1": "masa"}', encoding="utf-8")
    places = Places(path)
    assert places.id_for("kapı") == 0 and places.find("masa").query == "desk"
    assert "places" in json.loads(path.read_text(encoding="utf-8"))


def test_go_to_marker_finds_and_arrives():
    robot = FakeRobot(verbose=False)
    result = go_to_marker(robot, FakeVision(robot, marker_heading=90), 1, "masa")
    assert result == "masa yerine vardım."
    assert robot.heading_deg == 90 and robot.position_cm >= 17


def test_go_to_marker_not_found_and_obstacle():
    robot = FakeRobot(verbose=False)
    result = go_to_marker(robot, FakeVision(robot, visible=False), 1, "masa")
    assert "göremedim" in result
    assert sum(1 for c in robot.calls if c[0] == "turn") == 12  # 12 x 30 = bir tam tur

    robot = FakeRobot(verbose=False, obstacle_mm=80)
    result = go_to_marker(robot, FakeVision(robot, marker_heading=0), 1, "masa")
    assert "engel" in result


# ---------------------------------------------------------------- görme (YOLO'suz)
def test_aruco_detection_on_generated_marker():
    img = np.full((480, 640), 255, np.uint8)
    img[140:340, 380:580] = make_marker(2, 200)  # sağ tarafta
    vision = Vision(0, use_yolo=False)
    scene = vision.process_frame(cv2.cvtColor(img, cv2.COLOR_GRAY2BGR))
    assert [m.id for m in scene.markers] == [2]
    m = scene.markers[0]
    assert 0.3 < m.x < 0.6 and 0.28 < m.size < 0.35
    assert "işaret 2 = yatak" in scene.to_text({2: "yatak"})
    assert vision.latest_jpeg()[:2] == b"\xff\xd8"


def test_detect_markers_empty_frame():
    assert detect_markers(np.full((100, 100, 3), 255, np.uint8)) == []


# ---------------------------------------------------------------- ses: robot hoparlörü ve yedek
class SpeakerRobot:
    """play() ve status() olan sahte gerçek robot."""

    def __init__(self, play_result=None, raise_error=False, fetch=False):
        self.play_result = play_result or {"ok": True}
        self.raise_error = raise_error
        self.fetch = fetch
        self.urls = []
        self.fetched = b""
        self._speaking = [True, False]

    def play(self, url, volume=None):
        self.urls.append(url)
        if self.raise_error:
            raise RobotError("Robota bağlanılamadı")
        if self.fetch:  # robot gibi mp3'ü laptop sunucusundan indir
            self.fetched = requests.get(url, timeout=3).content
        return self.play_result

    def status(self):
        speaking = self._speaking.pop(0) if self._speaking else False
        return {"ip": "127.0.0.1", "speaking": speaking}


def make_voice(robot, tmp_path):
    voice = Voice(robot, output="robot", enabled=True)
    played = []

    def fake_synth(text):
        voice.tts_dir.mkdir(parents=True, exist_ok=True)
        path = voice.tts_dir / "say_test.mp3"
        path.write_bytes(b"ID3fake-mp3")
        return path

    voice._synthesize = fake_synth
    voice._play_on_laptop = lambda mp3: played.append(mp3) or True
    voice._laptop_ip = "127.0.0.1"
    return voice, played


def test_voice_falls_back_to_laptop_when_robot_cannot_play(tmp_path):
    robot = SpeakerRobot(play_result={"ok": False, "reason": "no_speaker"})
    voice, played = make_voice(robot, tmp_path)
    assert voice.speak("Merhaba") == "laptop"
    assert len(played) == 1
    assert voice.output == "laptop"  # hoparlör yoksa bir daha robotu denemez
    voice.close()

    robot = SpeakerRobot(raise_error=True)  # robota hiç ulaşılamıyor
    voice, played = make_voice(robot, tmp_path)
    assert voice.speak("Merhaba") == "laptop" and len(played) == 1
    assert voice.output == "robot"  # geçici hata: sonraki cümlede yine robotu dene
    voice.close()


def test_voice_plays_on_robot_via_local_server(tmp_path):
    robot = SpeakerRobot(fetch=True)
    voice, played = make_voice(robot, tmp_path)
    assert voice.speak("Merhaba") == "robot"
    assert played == []
    assert robot.urls[0].startswith(f"http://127.0.0.1:{voice.server.port}/say_")
    assert robot.fetched == b"ID3fake-mp3"
    voice.close()


def test_fake_robot_always_uses_laptop():
    assert Voice(FakeRobot(verbose=False), output="robot").output == "laptop"


# ---------------------------------------------------------------- ışık
def _person_scene(brightness):
    from brain.vision import DetectedObject

    return Scene([DetectedObject("person", 0.9, 0.0, 0.3)], [], time.time(), brightness)


def test_checkin_dark_room_hint():
    from brain.main import checkin_message

    dark = checkin_message(_person_scene(15.0))
    assert dark is not None and "karanlık" in dark and "15/255" in dark
    bright = checkin_message(_person_scene(160.0))
    assert bright is not None and "karanlık" not in bright
    assert checkin_message(Scene([], [], time.time(), 10.0)) is None  # insan yoksa hal hatır yok
    old = _person_scene(10.0)
    old.timestamp -= 60
    assert checkin_message(old) is None  # bayat görüntüyle karar verme


def test_set_light_tool_caps_brightness_and_validates(tmp_path):
    agent, _, robot = make_agent(tmp_path, [])
    out = agent.run_tool("set_light", {"mode": "warm", "brightness": 255})
    assert f"parlaklık {config.LIGHT_MAX_BRIGHTNESS}" in out
    assert robot.light_mode == "warm" and robot.status()["light"] == "warm"
    assert robot.calls[-1][1]["brightness"] == config.LIGHT_MAX_BRIGHTNESS
    agent.run_tool("set_light", {"mode": "color", "color": "#00C080", "brightness": 50})
    assert robot.calls[-1][1] == {"mode": "color", "brightness": 50, "r": 0, "g": 192, "b": 128}
    with pytest.raises(ValueError):
        agent.run_tool("set_light", {"mode": "disco"})
    with pytest.raises(ValueError):
        agent.run_tool("set_light", {"mode": "color"})  # renk verilmedi


def test_scan_light_during_long_chain_then_restored(tmp_path):
    chain = [msg([at.ToolUseBlock(type="tool_use", id=f"s{i}", name="list_tasks", input={})], "tool_use")
             for i in range(3)]
    agent, _, robot = make_agent(tmp_path, chain + [msg([at.TextBlock(type="text", text="Tamam.")], "end_turn")])
    agent.chat("bir sürü iş yap")
    lights = [c[1]["mode"] for c in robot.calls if c[0] == "light"]
    assert lights == ["scan", "signature"]  # tarama açıldı, sonra imza ışığına dönüldü

    # Claude bu turda ışığı kendisi ayarlarsa ona dokunulmaz
    chain = [msg([at.ToolUseBlock(type="tool_use", id="w", name="set_light", input={"mode": "warm"})], "tool_use")]
    chain += [msg([at.ToolUseBlock(type="tool_use", id=f"t{i}", name="list_tasks", input={})], "tool_use")
              for i in range(2)]
    agent.client.responses = chain + [msg([at.TextBlock(type="text", text="Işığı açtım.")], "end_turn")]
    robot.calls.clear()
    agent.chat("ışık aç")
    assert [c[1]["mode"] for c in robot.calls if c[0] == "light"] == ["warm"]
    assert robot.light_mode == "warm"


def test_look_around_reports_room_brightness(tmp_path):
    robot = FakeRobot(verbose=False)
    vision = Vision(0, use_yolo=False)
    vision.process_frame(np.full((120, 160, 3), 20, np.uint8))
    agent, _, _ = make_agent(tmp_path, [], robot=robot, vision=vision)
    text = agent.run_tool("look_around", {})
    assert "Oda aydınlığı: 20/255 (karanlık)" in text


# ---------------------------------------------------------------- işaretsiz yerler
from brain.learn import learn_room, parse_learn_response  # noqa: E402
from brain.matching import orb_match  # noqa: E402
from brain.navigation import go_to_place, locate  # noqa: E402
from brain.vision import DetectedObject  # noqa: E402


def textured(seed: int, h=160, w=160):
    """ORB'nin köşe bulabileceği rastgele desenli bir resim."""
    rng = np.random.default_rng(seed)
    img = (rng.random((h // 8, w // 8)) * 255).astype(np.uint8)
    img = cv2.resize(img, (w, h), interpolation=cv2.INTER_NEAREST)
    for _ in range(25):
        x, y = (int(v) for v in rng.integers(0, w - 20, 2))
        cv2.circle(img, (x + 10, y + 10), int(rng.integers(3, 12)), int(rng.integers(0, 255)), -1)
    return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)


class WorldVision(FakeVision):
    """Sahte YOLO-World: 'desk' 90 derecede duruyor; yaklaştıkça kutusu büyür."""

    def __init__(self, robot, label="desk", heading=90.0, visible=True, frame=None):
        super().__init__(robot, marker_heading=heading, visible=False)
        self.label, self.heading, self.obj_visible, self.frame = label, heading, visible, frame

    def latest_scene(self):
        objects = []
        diff = (self.heading - self.robot.heading_deg + 180) % 360 - 180
        if self.obj_visible and abs(diff) <= 31:
            width = 0.15 + 0.01 * self.robot.position_cm
            objects.append(DetectedObject(self.label, 0.8, diff / 31, width, (100, 50, 200, 200)))
        return Scene(objects, [], time.time(), 120.0)

    def latest_frame(self):
        return self.frame if self.frame is not None else textured(99, 240, 320)


def test_learning_tour_parses_claude_json(tmp_path):
    robot = FakeRobot(verbose=False)
    places = Places(tmp_path / "places.json")
    answer = """İşte buldum:
```json
{"places": [
  {"view": 2, "name": "Masa", "query": "Desk!", "x_start": 0.3, "x_end": 0.7},
  {"view": 5, "name": "büyük dolap", "query": "wardrobe", "x_start": 0.9, "x_end": 0.1},
  {"view": 9, "name": "uzay", "query": "space"},
  {"view": 3, "name": "masa", "query": "table"},
  {"name": "eksik"}
]}
```"""
    client = FakeClient([msg([at.TextBlock(type="text", text=answer)], "end_turn")])
    result = learn_room(robot, WorldVision(robot, frame=textured(1, 480, 640)), places, client, "claude-haiku-5-5")

    assert "masa" in result and "büyük dolap" in result
    assert sum(1 for c in robot.calls if c[0] == "turn") == 8 and robot.heading_deg == 0  # 8x45, başa döndü
    images = [b for b in client.calls[0]["messages"][0]["content"] if b["type"] == "image"]
    assert len(images) == 8  # TEK istekte 8 küçük fotoğraf
    first = cv2.imdecode(np.frombuffer(base64.b64decode(images[0]["source"]["data"]), np.uint8), cv2.IMREAD_COLOR)
    assert first.shape[1] == config.LEARN_IMAGE_WIDTH

    masa = places.find("masa")
    assert masa.query == "desk" and masa.heading_deg == 90 and masa.source == "tour"
    assert (places.path.parent / masa.image).exists()
    dolap = places.find("büyük dolap")
    assert dolap.query == "wardrobe" and dolap.heading_deg == 225
    assert places.find("uzay") is None  # geçersiz görüntü numarası atlandı
    assert "wardrobe" in places.queries()  # YOLO-World artık dolabı da arar

    with pytest.raises(ValueError):
        parse_learn_response("JSON yok", 8)


def test_remember_place_saves_reference(tmp_path):
    robot = FakeRobot(verbose=False)
    agent, client, _ = make_agent(tmp_path, [], robot=robot, vision=WorldVision(robot, heading=0))
    out = agent.run_tool("remember_place", {"name": "Çalışma Masam", "query": "desk"})
    assert "hatırladım" in out
    place = agent.places.find("çalışma masam")
    img = cv2.imread(str(agent.places.path.parent / place.image))
    assert place.query == "desk" and place.source == "told"
    assert img.shape[:2] == (150, 100)  # dedektörün kutusu (100,50)-(200,200) kesildi

    # query verilmezse Claude'a fotoğrafla sorulur
    client.responses = [msg([at.TextBlock(type="text", text="Bookshelf")], "end_turn")]
    agent.run_tool("remember_place", {"name": "kitaplık"})
    assert agent.places.find("kitaplık").query == "bookshelf"
    assert client.calls[-1]["messages"][0]["content"][0]["type"] == "image"


def test_go_to_place_markerless_via_detector(tmp_path, monkeypatch):
    places = Places(tmp_path / "places.json")
    robot = FakeRobot(verbose=False)
    result = go_to_place(robot, WorldVision(robot, heading=90), places, "masa")
    assert "vardım" in result and "yaklaşık" in result
    assert robot.heading_deg == 90 and robot.position_cm >= 30  # 0.15 + 0.01*cm >= 0.45

    robot = FakeRobot(verbose=False, obstacle_mm=200)  # sensör yakın diyor (300 mm altı) ama yol açık
    assert "vardım" in go_to_place(robot, WorldVision(robot, heading=0), places, "masa")
    assert robot.position_cm == 0

    robot = FakeRobot(verbose=False, obstacle_mm=100)  # 10 cm: sensör kuralıyla zaten "vardım"
    assert "vardım" in go_to_place(robot, WorldVision(robot, heading=0), places, "masa")
    monkeypatch.setattr(config, "PLACE_ARRIVE_MM", 50)  # sensör kuralını kapat: ileri gitme reddedilsin
    robot = FakeRobot(verbose=False, obstacle_mm=100)
    assert "güvenlik" in go_to_place(robot, WorldVision(robot, heading=0, visible=True), places, "masa")

    robot = FakeRobot(verbose=False)
    result = go_to_place(robot, WorldVision(robot, visible=False), places, "masa")
    assert "bulamadım" in result and "look_with_camera" in result  # dürüstçe pes et, Claude'a ipucu
    assert "bilmiyorum" in go_to_place(robot, WorldVision(robot), places, "uzay gemisi")


def test_orb_matcher_on_synthetic_images():
    ref = textured(7)
    frame = textured(123, 240, 640)  # farklı desenli arka plan
    frame[40:200, 440:600] = ref  # referans sağ tarafta
    match = orb_match(ref, frame)
    assert match is not None and match.good >= config.ORB_MIN_GOOD
    assert 0.25 < match.x < 0.75 and 0.1 < match.size < 0.35
    assert orb_match(ref, textured(555, 240, 640)) is None  # alakasız sahne

    # dedektör görmezse locate ORB'ye düşer
    from brain.places import Place

    target = locate(Place("poster", "poster"), Scene([], [], time.time()), frame, ref)
    assert target is not None and target.how == "orb" and target.x > 0


def test_yolo_world_classes_follow_learned_places(tmp_path):
    places = Places(tmp_path / "places.json")
    vision = Vision(0, use_yolo=False, classes_provider=places.queries)

    class FakeWorld:  # ağırlık indirmeden YOLO-World yerine geçer
        def __init__(self):
            self.sets = []

        def set_classes(self, classes):
            self.sets.append(list(classes))

    vision._yolo, vision._is_world = FakeWorld(), True
    vision._update_world_classes()
    vision._update_world_classes()  # değişiklik yoksa tekrar ayarlanmaz
    assert len(vision._yolo.sets) == 1 and {"person", "door", "desk", "bed"} <= set(vision._yolo.sets[0])
    places.upsert("dolap", query="wardrobe")
    vision._update_world_classes()
    assert vision._yolo.sets[-1][-1] == "wardrobe"
    # dedektör etiketi sahne metninde Türkçe yer adıyla görünür
    scene = Scene([DetectedObject("wardrobe", 0.7, 0.5, 0.2)], [], time.time())
    assert "dolap (sağda" in scene.to_text(places.marker_names(), places.label_names())


# ---------------------------------------------------------------- rutinler + Telegram
from datetime import datetime as _dt, timedelta as _td  # noqa: E402

from brain.routines import Routines  # noqa: E402
from brain.telegram import Telegram  # noqa: E402


class FakeTelegram:
    enabled = True

    def __init__(self):
        self.photos, self.messages = [], []

    def send_photo(self, jpeg, caption=""):
        self.photos.append(caption)

    def send_message(self, text):
        self.messages.append(text)


class PersonVision(FakeVision):
    def __init__(self, robot):
        super().__init__(robot)
        self.person = False

    def latest_scene(self):
        objs = [DetectedObject("person", 0.9, 0.0, 0.3)] if self.person else []
        return Scene(objs, [], time.time())


def make_routines(tmp_path, **kw):
    robot = FakeRobot(verbose=False)
    vision = PersonVision(robot)
    tg, voice = FakeTelegram(), SilentVoice()
    r = Routines(robot, vision, voice, tg, path=tmp_path / "routines.json", **kw)
    return r, robot, vision, tg, voice


def test_guard_sends_photo_after_delay_with_cooldown(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GUARD_ARM_DELAY_S", 60)
    monkeypatch.setattr(config, "GUARD_COOLDOWN_S", 60)
    r, robot, vision, tg, voice = make_routines(tmp_path)
    t0 = _dt(2026, 12, 5, 14, 0, 0)
    vision.person = True
    r.tick(t0)  # kapalıyken hiçbir şey olmaz
    assert tg.photos == []
    r.set_guard(True, now=t0)
    r.tick(t0 + _td(seconds=30))  # Çağan hâlâ çıkıyor: fotoğraf yok
    assert tg.photos == []
    r.tick(t0 + _td(seconds=61))
    assert len(tg.photos) == 1 and "odanda biri var" in tg.photos[0]
    assert robot.mood == "surprised" and voice.said  # gelen kişiye uyarı
    r.tick(t0 + _td(seconds=90))  # bekleme süresi dolmadı
    assert len(tg.photos) == 1
    r.tick(t0 + _td(seconds=125))
    assert len(tg.photos) == 2
    r.set_guard(False)
    r.tick(t0 + _td(seconds=400))
    assert len(tg.photos) == 2
    # açık/kapalı durumu dosyada saklanır
    assert json.loads((tmp_path / "routines.json").read_text())["guard"] is False


def test_study_timer_breaks_and_finishes(tmp_path):
    r, robot, vision, tg, voice = make_routines(tmp_path)
    t0 = _dt(2026, 12, 5, 16, 0)
    r.start_study(25, 5, 2, now=t0)
    r.tick(t0 + _td(minutes=24))
    assert voice.said == []
    r.tick(t0 + _td(minutes=25))
    assert "mola" in voice.said[-1].lower() and robot.light_mode == "warm"
    r.tick(t0 + _td(minutes=30))
    assert r.study["round"] == 2 and r.study["phase"] == "study"
    r.tick(t0 + _td(minutes=55))
    assert r.study is None and "tebrik" in voice.said[-1].lower()
    assert tg.messages  # bitince telefona da haber
    r.start_study(10, 2, 1, now=t0)
    assert "durduruldu" in r.stop_study()


def test_wake_alarm_sunrise_ring_repeat_and_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WAKE_SUNRISE_MINUTES", 10)
    monkeypatch.setattr(config, "WAKE_REPEAT_MINUTES", 3)
    monkeypatch.setattr(config, "WAKE_REPEAT_COUNT", 3)
    rings = []
    r, robot, vision, tg, voice = make_routines(tmp_path, on_wake=lambda a, n: rings.append(n))
    r.add_alarm("7:30", "all")
    day = _dt(2026, 12, 7, 0, 0)  # pazartesi
    r.tick(day.replace(hour=7, minute=21))
    assert robot.light_mode == "warm" and rings == []  # gün doğumu başladı
    r.tick(day.replace(hour=7, minute=30))
    assert rings == [1]
    r.tick(day.replace(hour=7, minute=31))
    assert rings == [1]
    r.tick(day.replace(hour=7, minute=33))
    assert rings == [1, 2]
    assert "Günaydın" in r.stop_alarm()
    r.tick(day.replace(hour=7, minute=40))
    assert rings == [1, 2] and robot.light_mode == "signature"
    # aynı gün bir daha çalmaz, ertesi gün çalar
    r.tick(day.replace(hour=7, minute=45))
    assert rings == [1, 2]
    r.tick(day.replace(hour=7, minute=30) + _td(days=1))
    assert rings == [1, 2, 1]


def test_wake_alarm_respects_days(tmp_path):
    rings = []
    r, *_ = make_routines(tmp_path, on_wake=lambda a, n: rings.append(n))
    r.add_alarm("08:00", ["cumartesi"])
    r.tick(_dt(2026, 12, 7, 8, 0))  # pazartesi
    assert rings == []
    r.tick(_dt(2026, 12, 12, 8, 0))  # cumartesi
    assert rings == [1]


def test_telegram_only_listens_to_owner():
    tg = Telegram(token="x", chat_id="111")
    updates = [
        {"update_id": 1, "message": {"chat": {"id": 111}, "text": "/guard_on"}},
        {"update_id": 2, "message": {"chat": {"id": 999}, "text": "/guard_off"}},
        {"update_id": 3, "message": {"chat": {"id": 111}}},
    ]
    assert tg.messages_from_owner(updates) == ["/guard_on"]
    assert not Telegram(token="", chat_id="").enabled


def test_agent_routine_tools(tmp_path):
    robot = FakeRobot(verbose=False)
    r = Routines(robot, PersonVision(robot), SilentVoice(), FakeTelegram(), path=tmp_path / "routines.json")
    agent, client, _ = make_agent(tmp_path, [])
    agent.routines, agent.telegram = r, r.telegram
    assert "açıldı" in agent.run_tool("guard_mode", {"on": True})
    assert "başladı" in agent.run_tool("study_timer", {"action": "start", "study_minutes": 30})
    assert "#1" in agent.run_tool("wake_alarm", {"action": "add", "time": "06:45", "days": "all"})
    assert "06:45" in agent.run_tool("wake_alarm", {"action": "list"})
    assert "Gönderildi (fotoğraflı)." == agent.run_tool("send_telegram", {"text": "selam", "with_photo": True})
    assert "Rutinler:" in agent.system_prompt() and "açık" in agent.system_prompt()
