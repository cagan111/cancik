"""Küçük JSON hafıza: Claude'un kaydetmeye karar verdiği notlar ve son hal-hatır sorma zamanı."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

from brain import config


def save_json(path: Path, data) -> None:
    """Önce geçici dosyaya yaz, sonra değiştir: yazarken elektrik kesilse bile dosya bozulmaz."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


class Memory:
    def __init__(self, path: Path | None = None, max_notes: int | None = None):
        self.path = Path(path or config.MEMORY_FILE)
        self.max_notes = max_notes or config.MEMORY_MAX_NOTES
        self._lock = threading.Lock()
        self.data = {"notes": [], "last_checkin": None}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.data["notes"] = list(raw.get("notes", []))
            self.data["last_checkin"] = raw.get("last_checkin")
        except (ValueError, OSError) as exc:
            print(f"[Hafıza] {self.path} okunamadı, boş hafızayla başlıyorum: {exc}")

    def _save(self) -> None:
        save_json(self.path, self.data)

    def remember(self, note: str) -> str:
        note = " ".join(note.split())  # fazla boşlukları temizle
        if not note:
            return "Boş not kaydedilmedi."
        with self._lock:
            notes = self.data["notes"]
            if any(n["text"].lower() == note.lower() for n in notes):
                return "Bunu zaten biliyordum."
            notes.append({"text": note, "time": datetime.now().isoformat(timespec="minutes")})
            # en eski notları sil, hafıza sınırsız büyümesin
            del notes[: max(0, len(notes) - self.max_notes)]
            self._save()
        return "Not kaydedildi."

    def notes(self) -> list[dict]:
        with self._lock:
            return list(self.data["notes"])

    def summary(self, count: int | None = None) -> str:
        """Sistem istemine eklenecek kısa özet (sadece son birkaç not)."""
        count = count or config.MEMORY_PROMPT_NOTES
        recent = self.notes()[-count:]
        if not recent:
            return "(Henüz kayıtlı not yok.)"
        return "\n".join(f"- [{n['time'][:10]}] {n['text']}" for n in recent)

    # --- hal hatır sorma zamanı ---
    def last_checkin(self) -> datetime | None:
        value = self.data.get("last_checkin")
        try:
            return datetime.fromisoformat(value) if value else None
        except ValueError:
            return None

    def set_checkin(self, when: datetime | None = None) -> None:
        with self._lock:
            self.data["last_checkin"] = (when or datetime.now()).isoformat(timespec="seconds")
            self._save()
