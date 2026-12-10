# -*- coding: utf-8 -*-
"""
修理受付LINEボット 試作 - LINE接続部（Flask）

環境変数:
  LINE_CHANNEL_SECRET       署名検証用（未設定なら検証をスキップ＝ローカル試作用）
  LINE_CHANNEL_ACCESS_TOKEN 返信用（未設定なら返信は標準出力に表示するだけ）
  BOT_DB                    DBファイル（既定 bot.db）

起動:  python app.py   →  http://localhost:8080/callback にWebhookを設定
"""
import base64
import hashlib
import hmac
import json
import os

import requests
from flask import Flask, abort, request

from bot_engine import BotEngine

app = Flask(__name__)
engine = BotEngine(os.environ.get("BOT_DB", "bot.db"))
SECRET = os.environ.get("LINE_CHANNEL_SECRET", "")
TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "")


def verify_signature(body: bytes, signature: str) -> bool:
    if not SECRET:
        return True  # ローカル試作モード
    mac = hmac.new(SECRET.encode(), body, hashlib.sha256).digest()
    return hmac.compare_digest(base64.b64encode(mac).decode(), signature or "")


def line_reply(reply_token, messages, user_id=None):
    payload_messages = []
    for m in messages:
        item = {"type": "text", "text": m["text"]}
        if m.get("quick_reply"):
            item["quickReply"] = {
                "items": [
                    {"type": "action", "action": {"type": "message", "label": label[:20], "text": label}}
                    for label in m["quick_reply"]
                ]
            }
        payload_messages.append(item)
    if not TOKEN:
        print("[DRY-RUN] reply:", json.dumps(payload_messages, ensure_ascii=False), flush=True)
        return
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"}
    res = requests.post(
        "https://api.line.me/v2/bot/message/reply",
        headers=headers,
        json={"replyToken": reply_token, "messages": payload_messages[:5]},
        timeout=10,
    )
    # Render無料枠の起床待ち等で応答トークンが切れた場合は、プッシュで送り直す
    # （プッシュは通数課金対象だが、返事が届かないよりはよい。頻度は低い想定）
    if res.status_code != 200 and user_id:
        print(f"[WARN] reply failed ({res.status_code}); falling back to push", flush=True)
        requests.post(
            "https://api.line.me/v2/bot/message/push",
            headers=headers,
            json={"to": user_id, "messages": payload_messages[:5]},
            timeout=10,
        )


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/callback")
def callback():
    body = request.get_data()
    if not verify_signature(body, request.headers.get("X-Line-Signature", "")):
        abort(400)
    payload = json.loads(body.decode("utf-8"))
    for event in payload.get("events", []):
        if event.get("type") != "message":
            continue
        user_id = event.get("source", {}).get("userId", "unknown")
        message = event.get("message", {})
        if message.get("type") == "text":
            replies = engine.handle(user_id, text=message.get("text", ""))
        elif message.get("type") == "image":
            replies = engine.handle(user_id, is_image=True)
        else:
            continue
        if event.get("replyToken"):
            line_reply(event["replyToken"], replies, user_id=user_id)
    return "OK"


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
