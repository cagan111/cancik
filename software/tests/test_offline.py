"""İnternetsiz testler: gerçek API yok, gerçek robot yok, YOLO ağırlığı indirilmez.

Çalıştır (software/ klasöründen):  python -m pytest -q tests
"""

from __future__ import annotations

import copy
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
    assert places.id_for("Kapı") == 0 and places.id_for("KAPI") == 0
    assert places.id_for("masa") == 1 and places.id_for("2") == 2
    assert places.id_for("mutfak") is None
    places.set(3, "Mutfak")
    assert Places(tmp_path / "places.json").id_for("mutfak") == 3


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
