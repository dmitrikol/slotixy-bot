import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")

# Telegram ID администраторов: список через запятую в .env, например ADMINS=111,222
ADMINS = [
    int(admin_id)
    for admin_id in (os.getenv("ADMINS") or "").replace(";", ",").split(",")
    if admin_id.strip().isdigit()
]

# Прокси для доступа к Telegram API (пусто = без прокси).
# Примеры: http://127.0.0.1:10809  или  socks5://127.0.0.1:10808
PROXY_URL = (os.getenv("PROXY_URL") or "").strip() or None