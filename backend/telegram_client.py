import json
import os
import httpx


def _api():
    return f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}"


async def send_text(chat_id, text, reply_to=None):
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if reply_to:
        payload["reply_to_message_id"] = reply_to
        payload["allow_sending_without_reply"] = True
    async with httpx.AsyncClient(timeout=20) as cl:
        r = await cl.post(f"{_api()}/sendMessage", json=payload)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(data.get("description", "telegram error"))
    return data["result"]["message_id"]


async def send_album(chat_id, images, caption="", reply_to=None):
    media = [{"type": "photo", "media": f"attach://{name}"} for name, _ in images]
    if caption:
        media[0]["caption"] = caption[:1000]
        media[0]["parse_mode"] = "HTML"
    data = {"chat_id": str(chat_id), "media": json.dumps(media)}
    if reply_to:
        data["reply_to_message_id"] = str(reply_to)
    files = {name: (f"{name}.png", img, "image/png") for name, img in images}
    async with httpx.AsyncClient(timeout=60) as cl:
        r = await cl.post(f"{_api()}/sendMediaGroup", data=data, files=files)
    res = r.json()
    if not res.get("ok"):
        raise RuntimeError(res.get("description", "telegram error"))
    return res["result"][0]["message_id"]


async def get_updates():
    async with httpx.AsyncClient(timeout=20) as cl:
        r = await cl.get(f"{_api()}/getUpdates")
    res = r.json()
    if not res.get("ok"):
        raise RuntimeError(res.get("description", "telegram error"))
    chats = {}
    for u in res["result"]:
        m = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
        ch = m.get("chat")
        if ch:
            chats[ch["id"]] = {"id": ch["id"], "title": ch.get("title") or ch.get("username") or ch.get("first_name"), "type": ch.get("type")}
    return list(chats.values())
