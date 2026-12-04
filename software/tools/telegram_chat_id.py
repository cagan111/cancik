"""Telegram CHAT_ID numaranı bulur.

1. @BotFather'dan bot oluştur, TOKEN'ı al.
2. Kendi botuna Telegram'dan bir mesaj at ("merhaba" yeter).
3. software/ klasöründe:  python tools/telegram_chat_id.py <TOKEN>
"""

import sys

import requests

if len(sys.argv) != 2:
    print(__doc__)
    sys.exit(1)

token = sys.argv[1].strip()
try:
    data = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=15).json()
except requests.RequestException as exc:
    print(f"Telegram'a ulaşılamadı: {type(exc).__name__}")
    sys.exit(1)
if not data.get("ok"):
    print("Token yanlış görünüyor:", data.get("description"))
    sys.exit(1)
chats = {}
for u in data.get("result", []):
    chat = (u.get("message") or {}).get("chat") or {}
    if "id" in chat:
        chats[chat["id"]] = chat.get("first_name") or chat.get("title") or ""
if not chats:
    print("Hiç mesaj yok. Önce Telegram'dan botuna bir mesaj at, sonra tekrar çalıştır.")
    sys.exit(1)
for cid, name in chats.items():
    print(f"TELEGRAM_CHAT_ID={cid}   ({name})")
print("Bu satırı software/.env dosyasına ekle (TELEGRAM_BOT_TOKEN ile birlikte).")
