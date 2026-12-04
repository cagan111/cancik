"""Telegram botu: Cancik'in telefonuna mesaj ve fotoğraf göndermesi, telefondan komut alması.

Kurulum (bir kere):
1. Telegram'da @BotFather'a yaz, /newbot de, bir isim ver. Sana bir TOKEN verir.
2. Kendi botuna Telegram'dan herhangi bir mesaj at (ör. "merhaba").
3. software/ klasöründe:  python tools/telegram_chat_id.py <TOKEN>
   Ekrana senin CHAT_ID numaranı yazar.
4. software/.env dosyasına ekle:
      TELEGRAM_BOT_TOKEN=...
      TELEGRAM_CHAT_ID=...

Güvenlik: Bot SADECE TELEGRAM_CHAT_ID'den gelen mesajları dinler. Başkası botunu bulup
yazsa bile hiçbir komut çalışmaz. Token'ı kimseyle paylaşma, GitHub'a koyma (.env gitignore'da).
"""

from __future__ import annotations

import threading
from typing import Callable

import requests

from brain import config

API = "https://api.telegram.org/bot{token}/{method}"


class TelegramError(Exception):
    pass


class Telegram:
    def __init__(self, token: str | None = None, chat_id: str | int | None = None, session=None):
        self.token = (token if token is not None else config.TELEGRAM_BOT_TOKEN).strip()
        raw_chat = chat_id if chat_id is not None else config.TELEGRAM_CHAT_ID
        self.chat_id = str(raw_chat).strip() if raw_chat not in (None, "") else ""
        self._session = session or requests.Session()
        self._offset = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    # ------------------------------------------------------------------ gönderme
    def _call(self, method: str, timeout: float = 15.0, **kwargs) -> dict:
        if not self.token:
            raise TelegramError("Telegram ayarlı değil (.env içinde TELEGRAM_BOT_TOKEN yok).")
        url = API.format(token=self.token, method=method)
        try:
            resp = self._session.post(url, timeout=timeout, **kwargs)
            data = resp.json()
        except (requests.RequestException, ValueError) as exc:
            # hata mesajında URL (ve içindeki token) görünmesin
            raise TelegramError(f"Telegram'a ulaşılamadı ({type(exc).__name__}).") from None
        if not data.get("ok"):
            raise TelegramError(f"Telegram hata verdi: {data.get('description', 'bilinmiyor')}")
        return data

    def send_message(self, text: str) -> None:
        if not self.enabled:
            raise TelegramError("Telegram ayarlı değil (.env: TELEGRAM_BOT_TOKEN ve TELEGRAM_CHAT_ID).")
        self._call("sendMessage", data={"chat_id": self.chat_id, "text": text[:4000]})

    def send_photo(self, jpeg: bytes, caption: str = "") -> None:
        if not self.enabled:
            raise TelegramError("Telegram ayarlı değil (.env: TELEGRAM_BOT_TOKEN ve TELEGRAM_CHAT_ID).")
        self._call(
            "sendPhoto", timeout=30.0,
            data={"chat_id": self.chat_id, "caption": caption[:1000]},
            files={"photo": ("cancik.jpg", jpeg, "image/jpeg")},
        )

    # ------------------------------------------------------------------ alma
    def get_updates(self, timeout: int = 25) -> list[dict]:
        data = self._call("getUpdates", timeout=timeout + 10,
                          data={"offset": self._offset, "timeout": timeout, "allowed_updates": '["message"]'})
        updates = data.get("result", [])
        if updates:
            self._offset = updates[-1]["update_id"] + 1
        return updates

    def messages_from_owner(self, updates: list[dict]) -> list[str]:
        """Sadece sahibin (TELEGRAM_CHAT_ID) yazdığı metinleri döndür, gerisini sessizce at."""
        texts = []
        for u in updates:
            m = u.get("message") or {}
            if str((m.get("chat") or {}).get("id")) != self.chat_id:
                continue
            text = (m.get("text") or "").strip()
            if text:
                texts.append(text)
        return texts

    def start_polling(self, on_text: Callable[[str], None]) -> None:
        """Arka planda telefondan gelen mesajları dinle."""
        if not self.enabled:
            return

        def run():
            # program kapalıyken birikmiş eski mesajları atla (eski "/guard_off" vb. çalışmasın)
            try:
                self.get_updates(timeout=0)
            except TelegramError:
                pass
            while not self._stop.is_set():
                try:
                    for text in self.messages_from_owner(self.get_updates()):
                        try:
                            on_text(text)
                        except Exception as exc:
                            print(f"[Telegram] Mesaj işlenirken hata: {exc}")
                except TelegramError as exc:
                    print(f"[Telegram] {exc} 10 sn sonra tekrar denenecek.")
                    self._stop.wait(10)

        self._thread = threading.Thread(target=run, name="telegram", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
