import json
import os
import httpx
import tenant


def _api(token=None):
    token = token or tenant.tg_token()
    if not token:
        raise RuntimeError("Telegram-бот не подключён (Настройки → Отправка в Telegram)")
    return f"https://api.telegram.org/bot{token}"


async def _call(method, payload, token=None):
    async with httpx.AsyncClient(timeout=20) as cl:
        r = await cl.post(f"{_api(token)}/{method}", json=payload)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(data.get("description", "telegram error"))
    return data["result"]


def decision_keyboard(trade_id, chosen=None):
    mark = {"took": "✓ ", "skipped": "✓ "}
    return {"inline_keyboard": [[
        {"text": f"{mark['took'] if chosen == 'took' else ''}Взял", "callback_data": f"d:took:{trade_id}"},
        {"text": f"{mark['skipped'] if chosen == 'skipped' else ''}Пропустил", "callback_data": f"d:skipped:{trade_id}"},
    ]]}


async def answer_callback(cb_id, text):
    return await _call("answerCallbackQuery", {"callback_query_id": cb_id, "text": text})


async def edit_markup(chat_id, message_id, markup):
    return await _call("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": message_id, "reply_markup": markup})


async def edit_text(chat_id, message_id, text, markup=None):
    payload = {"chat_id": chat_id, "message_id": message_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if markup is not None:
        payload["reply_markup"] = markup
    return await _call("editMessageText", payload)


async def set_webhook(url, secret):
    return await _call("setWebhook", {"url": url, "secret_token": secret, "allowed_updates": ["message", "callback_query", "channel_post", "my_chat_member", "pre_checkout_query"]})


async def webhook_info():
    return await _call("getWebhookInfo", {})


async def send_text(chat_id, text, reply_to=None, markup=None):
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if markup:
        payload["reply_markup"] = markup
    if reply_to:
        payload["reply_to_message_id"] = reply_to
        payload["allow_sending_without_reply"] = True
    async with httpx.AsyncClient(timeout=20) as cl:
        r = await cl.post(f"{_api()}/sendMessage", json=payload)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(data.get("description", "telegram error"))
    return data["result"]["message_id"]


async def send_photo(chat_id, img, caption="", markup=None, reply_to=None):
    data = {"chat_id": str(chat_id), "caption": caption[:1000], "parse_mode": "HTML"}
    if markup:
        data["reply_markup"] = json.dumps(markup)
    if reply_to:
        data["reply_to_message_id"] = str(reply_to)
        data["allow_sending_without_reply"] = "true"
    async with httpx.AsyncClient(timeout=60) as cl:
        r = await cl.post(f"{_api()}/sendPhoto", data=data, files={"photo": ("chart.png", img, "image/png")})
    res = r.json()
    if not res.get("ok"):
        raise RuntimeError(res.get("description", "telegram error"))
    return res["result"]["message_id"]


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


def chat_of(u):
    m = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or (u.get("callback_query") or {}).get("message") or {}
    ch = m.get("chat")
    if not ch:
        return None
    return {"id": ch["id"], "title": ch.get("title") or ch.get("username") or ch.get("first_name"), "type": ch.get("type")}


async def get_updates():
    """Fails with 409 when a webhook is set; caller falls back to stored chats."""
    res = await _call("getUpdates", {})
    chats = {}
    for u in res:
        ch = chat_of(u)
        if ch:
            chats[ch["id"]] = ch
    return list(chats.values())
