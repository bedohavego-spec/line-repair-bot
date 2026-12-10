# -*- coding: utf-8 -*-
"""
修理受付LINEボット 試作（プロトタイプ）- 会話エンジン
「修理受付LINEボット_詳細設計.md」v0.1 に基づく実装。
LINEへの送信は行わず、返信文（テキスト＋ボタン候補）を返すだけなので、
LINEアカウントなしで会話フロー全体をテストできる。
"""
import json
import sqlite3
import threading
from datetime import datetime, timezone, timedelta

JST = timezone(timedelta(hours=9))

DANGER_KEYWORDS = [
    "発煙", "煙が出", "異臭", "焦げ臭い", "焦げた臭い", "焦げたにおい",
    "灯油漏れ", "ガス漏れ", "火花", "異常に熱い",
]

SAFETY_MESSAGE = (
    "それは危険な状態の可能性があります。まず使用を止めて、換気してください。"
    "そのまま使い続けたり、繰り返し点火したりしないでください。"
    "内容を確認して、こちらからご連絡します。"
)

DEVICES = ["パソコン", "ファンヒーター", "スマホ・タブレット", "その他"]

EXTRA_QUESTIONS = {
    "パソコン": [
        ("since", "いつ頃からですか？", ["今日", "数日前から", "だんだん悪くなった", "わからない"]),
        ("power", "電源は入りますか？", ["入る", "入らない", "わからない"]),
    ],
    "ファンヒーター": [
        ("error_code", "エラー表示の文字が分かれば教えてください（写真でも大丈夫です）。なければ「わからない」で進めます。", None),
        ("safety_check", "今、煙・異臭・灯油漏れはありますか？", ["ある", "ない", "わからない"]),
    ],
    "スマホ・タブレット": [
        ("screen", "画面はつきますか？", ["つく", "つかない", "割れている", "わからない"]),
        ("water", "水に濡らしましたか？", ["はい", "いいえ", "わからない"]),
    ],
    "その他": [
        ("since", "いつ頃からですか？", ["今日", "数日前から", "だんだん悪くなった", "わからない"]),
        ("in_use", "今も使っている状態ですか？", ["使っている", "止めている", "わからない"]),
    ],
}

HANDOVER_OPTIONS = ["持ち込み", "引き取りを相談したい", "まだ未定"]

STATUS_DISPLAY = {
    "受付完了": "受付しました。内容を確認しています",
    "確認中": "内容を確認中です",
    "連絡済み": "ご連絡をお送りしています。ご確認ください",
    "対応中": "修理・対応を進めています",
    "完了": "完了しました",
    "緊急": "危険な状態の可能性があるため、確認してご連絡します",
    "取消": "受付は取り消されています",
}


def msg(text, quick_reply=None):
    m = {"text": text}
    if quick_reply:
        m["quick_reply"] = quick_reply
    return m


class BotEngine:
    def __init__(self, db_path="bot.db"):
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self._lock = threading.Lock()
        self.db.execute("CREATE TABLE IF NOT EXISTS user_state (user_id TEXT PRIMARY KEY, state TEXT, data TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS cases (case_no TEXT PRIMARY KEY, user_id TEXT, device TEXT, model TEXT, symptom TEXT, request TEXT, handover TEXT, status TEXT, extra TEXT, created_at TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, case_no TEXT, urgent INTEGER, body TEXT, created_at TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS counters (day TEXT PRIMARY KEY, seq INTEGER)")
        self.db.commit()

    def _get(self, user_id):
        row = self.db.execute("SELECT state, data FROM user_state WHERE user_id=?", (user_id,)).fetchone()
        if row is None:
            return "idle", {}
        return row[0], json.loads(row[1] or "{}")

    def _set(self, user_id, state, data):
        self.db.execute(
            "INSERT INTO user_state(user_id, state, data) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET state=excluded.state, data=excluded.data",
            (user_id, state, json.dumps(data, ensure_ascii=False)),
        )
        self.db.commit()

    def _next_case_no(self):
        day = datetime.now(JST).strftime("%Y%m%d")
        row = self.db.execute("SELECT seq FROM counters WHERE day=?", (day,)).fetchone()
        seq = (row[0] + 1) if row else 1
        self.db.execute("INSERT INTO counters(day, seq) VALUES(?,?) ON CONFLICT(day) DO UPDATE SET seq=excluded.seq", (day, seq))
        self.db.commit()
        return f"R-{day}-{seq:02d}"

    def _create_case(self, user_id, data, status):
        case_no = self._next_case_no()
        symptom = "／".join(data.get("symptom_parts", []))
        if data.get("symptom_photos"):
            symptom += f"（写真{data['symptom_photos']}枚）"
        self.db.execute(
            "INSERT INTO cases VALUES(?,?,?,?,?,?,?,?,?,?)",
            (case_no, user_id, data.get("device", "不明"), data.get("model", "不明"),
             symptom or "不明", data.get("request", "不明"), data.get("handover", "不明"),
             status, json.dumps(data.get("extra", {}), ensure_ascii=False),
             datetime.now(JST).isoformat(timespec="seconds")),
        )
        urgent = 1 if status == "緊急" else 0
        body = (
            f"【LINE修理受付{'・緊急' if urgent else ''}】{case_no}\n"
            f"機器：{data.get('device', '不明')}／{data.get('model', '不明')}\n"
            f"症状：{symptom or '不明'}\n"
            f"希望：{data.get('request', '不明')}\n"
            f"受け渡し：{data.get('handover', '不明')}"
        )
        self.db.execute("INSERT INTO notifications(case_no, urgent, body, created_at) VALUES(?,?,?,?)",
                        (case_no, urgent, body, datetime.now(JST).isoformat(timespec="seconds")))
        self.db.commit()
        return case_no

    def _latest_case(self, user_id):
        return self.db.execute("SELECT case_no, status FROM cases WHERE user_id=? ORDER BY created_at DESC, case_no DESC LIMIT 1", (user_id,)).fetchone()

    def get_notifications(self):
        return self.db.execute("SELECT case_no, urgent, body FROM notifications ORDER BY id").fetchall()

    def get_case(self, case_no):
        return self.db.execute("SELECT case_no, device, model, symptom, request, handover, status FROM cases WHERE case_no=?", (case_no,)).fetchone()

    def _safety_gate(self, user_id, data, trigger_text):
        parts = list(data.get("symptom_parts", []))
        if trigger_text and trigger_text not in parts:
            parts.append(trigger_text)
        data["symptom_parts"] = parts
        case_no = self._create_case(user_id, data, "緊急")
        self._set(user_id, "human", {})
        return [msg(SAFETY_MESSAGE), msg(f"受付番号は {case_no} です。確認のうえ、こちらからご連絡します。")]

    @staticmethod
    def _has_danger(text):
        return bool(text) and any(k in text for k in DANGER_KEYWORDS)

    def handle(self, user_id, text=None, is_image=False):
        with self._lock:
            return self._handle(user_id, text=text, is_image=is_image)

    def _handle(self, user_id, text=None, is_image=False):
        state, data = self._get(user_id)
        text = (text or "").strip()

        if state == "human":
            return [msg("確認中です。折り返しご連絡しますので、少々お待ちください。")]

        if not is_image and self._has_danger(text) and state != "idle":
            return self._safety_gate(user_id, data, text)

        if not is_image and text in ("人に相談", "人と話したい"):
            self._set(user_id, "human", {})
            return [msg("分かりました。確認して折り返しご連絡します。")]
        if not is_image and text in ("状況確認", "修理の状況確認"):
            row = self._latest_case(user_id)
            if row is None:
                return [msg("現在、受付中の修理はありません。", ["修理を頼む"])]
            return [msg(f"受付番号 {row[0]}：{STATUS_DISPLAY.get(row[1], row[1])}")]
        if not is_image and text == "受付を取り消す":
            row = self._latest_case(user_id)
            if row and row[1] not in ("完了", "取消"):
                self.db.execute("UPDATE cases SET status='取消' WHERE case_no=?", (row[0],))
                self.db.commit()
                return [msg(f"受付番号 {row[0]} の受付を取り消しました。")]
            return [msg("取り消せる受付がありませんでした。")]
        if not is_image and text == "やめる" and state.startswith("repair"):
            data["paused_from"] = state
            self._set(user_id, "paused", data)
            return [msg("受付を中断しました。次に話しかけていただくと、続きから再開できます。")]

        if state == "paused":
            if text in ("続ける", "続き"):
                self._set(user_id, data.get("paused_from", "repair_S1"), data)
                return [msg("受付を再開します。"), self._ask_current(user_id)]
            if text == "最初から":
                return self._start(user_id)
            if text == "終了する":
                self._set(user_id, "idle", {})
                return [msg("受付を終了しました。")]
            return [msg("修理の受付の途中です。どうしますか？", ["続ける", "最初から", "終了する"])]

        if state == "idle":
            if is_image:
                return [msg("写真を受け取りました。修理の受付を始める場合は「修理を頼む」と送ってください。", ["修理を頼む", "状況確認", "人に相談"])]
            if any(k in text for k in ("修理を頼む", "修理", "故障", "点検")):
                return self._start(user_id)
            if self._has_danger(text):
                return self._safety_gate(user_id, {"symptom_parts": []}, text)
            return [msg("こんにちは。ご用件を選んでください。", ["修理を頼む", "状況確認", "人に相談"])]

        handler = getattr(self, f"_step_{state}", None)
        if handler is None:
            self._set(user_id, "idle", {})
            return [msg("最初からやり直します。ご用件を選んでください。", ["修理を頼む", "状況確認", "人に相談"])]
        return handler(user_id, data, text, is_image)

    def _start(self, user_id):
        self._set(user_id, "repair_S1", {"symptom_parts": [], "symptom_photos": 0, "extra": {}, "attempts": 0})
        return [msg("修理の受付を始めます。まず、機器の種類を教えてください。", DEVICES)]

    def _ask_current(self, user_id):
        state, data = self._get(user_id)
        prompts = {
            "repair_S1": msg("機器の種類を教えてください。", DEVICES),
            "repair_S2": msg("型番が分かれば教えてください。本体のラベルの写真でも大丈夫です。分からなければ「わからない」で進めます。"),
            "repair_S3": msg("症状を教えてください。送り終わったら「終わり」と送ってください。"),
            "repair_S5": msg("ご希望を教えてください（例：根本的に直してほしい／○日までに使いたい）。"),
            "repair_S6": msg("機器の受け渡しは、どの形がご希望ですか。", HANDOVER_OPTIONS),
        }
        return prompts.get(state, msg("ご用件を教えてください。", ["修理を頼む"]))

    def _bad_input(self, user_id, data, state, question_msg):
        data["attempts"] = data.get("attempts", 0) + 1
        if data["attempts"] >= 3:
            self._set(user_id, "human", {})
            return [msg("うまく受け取れませんでした。確認して折り返しご連絡します。")]
        self._set(user_id, state, data)
        return [msg("ボタンから選んでください。"), question_msg]

    def _step_repair_S1(self, user_id, data, text, is_image):
        if text in DEVICES:
            data["attempts"] = 0
            if text == "その他":
                self._set(user_id, "repair_S1_other", data)
                return [msg("機器の名前を教えてください。")]
            data["device"] = text
            if data.get("return_confirm"):
                data["return_confirm"] = False
                self._set(user_id, "repair_S7", data)
                return [self._confirm_msg(data)]
            self._set(user_id, "repair_S2", data)
            return [msg("型番が分かれば教えてください。本体のラベルの写真を送っていただいても大丈夫です。分からなければ「わからない」で進めます。")]
        return self._bad_input(user_id, data, "repair_S1", msg("機器の種類を教えてください。", DEVICES))

    def _step_repair_S1_other(self, user_id, data, text, is_image):
        data["device"] = text or "その他（不明）"
        if data.get("return_confirm"):
            data["return_confirm"] = False
            self._set(user_id, "repair_S7", data)
            return [self._confirm_msg(data)]
        self._set(user_id, "repair_S2", data)
        return [msg("型番が分かれば教えてください。写真でも大丈夫です。分からなければ「わからない」で進めます。")]

    def _step_repair_S2(self, user_id, data, text, is_image):
        if is_image:
            data["model"] = "写真あり"
        elif text == "わからない":
            data["model"] = "不明"
        else:
            data["model"] = text
        if data.get("return_confirm"):
            data["return_confirm"] = False
            self._set(user_id, "repair_S7", data)
            return [self._confirm_msg(data)]
        self._set(user_id, "repair_S3", data)
        return [msg("症状を教えてください。画面にエラー表示（例：HHH4）が出ていれば、その文字や写真も送ってください。送り終わったら「終わり」と送ってください。")]

    def _step_repair_S3(self, user_id, data, text, is_image):
        if is_image:
            data["symptom_photos"] = data.get("symptom_photos", 0) + 1
            self._set(user_id, "repair_S3", data)
            return [msg("写真を受け取りました。他にもあれば送ってください。終わったら「終わり」と送ってください。")]
        if text == "終わり":
            if data.get("return_confirm"):
                data["return_confirm"] = False
                self._set(user_id, "repair_S7", data)
                return [self._confirm_msg(data)]
            data["extra_idx"] = 0
            self._set(user_id, "repair_S4", data)
            return [self._extra_question(data)]
        data["symptom_parts"].append(text)
        self._set(user_id, "repair_S3", data)
        return [msg("受け付けました。他にもあれば送ってください。終わったら「終わり」と送ってください。")]

    def _extra_question(self, data):
        questions = EXTRA_QUESTIONS.get(data.get("device"), EXTRA_QUESTIONS["その他"])
        idx = data.get("extra_idx", 0)
        if idx >= len(questions):
            return None
        _, q, options = questions[idx]
        return msg(q, options)

    def _step_repair_S4(self, user_id, data, text, is_image):
        questions = EXTRA_QUESTIONS.get(data.get("device"), EXTRA_QUESTIONS["その他"])
        idx = data.get("extra_idx", 0)
        key, _, options = questions[idx]
        if is_image:
            data["extra"][key] = "写真あり"
        else:
            if options and text not in options and text != "わからない":
                return self._bad_input(user_id, data, "repair_S4", self._extra_question(data))
            data["extra"][key] = text
        if key == "safety_check" and text == "ある":
            return self._safety_gate(user_id, data, "安全確認：煙・異臭・灯油漏れあり")
        data["extra_idx"] = idx + 1
        nxt = self._extra_question(data)
        if nxt is not None:
            self._set(user_id, "repair_S4", data)
            return [nxt]
        self._set(user_id, "repair_S5", data)
        return [msg("ご希望を教えてください。例：「根本的に直してほしい」「週末までに使いたい」「直るか見てほしいだけ」など、そのままで大丈夫です。")]

    def _step_repair_S5(self, user_id, data, text, is_image):
        data["request"] = text or "（写真のみ）"
        if data.get("return_confirm"):
            data["return_confirm"] = False
            self._set(user_id, "repair_S7", data)
            return [self._confirm_msg(data)]
        self._set(user_id, "repair_S6", data)
        return [msg("機器の受け渡しは、どの形がご希望ですか。今の時点の希望で大丈夫です（確定は後ほどご連絡します）。", HANDOVER_OPTIONS)]

    def _step_repair_S6(self, user_id, data, text, is_image):
        if text in HANDOVER_OPTIONS:
            data["handover"] = text
            data["attempts"] = 0
            self._set(user_id, "repair_S7", data)
            return [self._confirm_msg(data)]
        return self._bad_input(user_id, data, "repair_S6", msg("受け渡しの希望を選んでください。", HANDOVER_OPTIONS))

    def _confirm_msg(self, data):
        symptom = "／".join(data.get("symptom_parts", [])) or "不明"
        if data.get("symptom_photos"):
            symptom += f"（写真{data['symptom_photos']}枚）"
        text = (
            "受付内容を確認してください。\n"
            f"【機器】{data.get('device', '不明')}\n"
            f"【型番】{data.get('model', '不明')}\n"
            f"【症状】{symptom}\n"
            f"【ご希望】{data.get('request', '不明')}\n"
            f"【受け渡し】{data.get('handover', '不明')}\n"
            "この内容で受付しますか？"
        )
        return msg(text, ["これで受付する", "直す"])

    def _step_repair_S7(self, user_id, data, text, is_image):
        if text == "これで受付する":
            case_no = self._create_case(user_id, data, "受付完了")
            self._set(user_id, "idle", {})
            return [msg(f"受付しました。受付番号は {case_no} です。\n内容を確認のうえ、折り返しご連絡します。お急ぎの場合は、この番号をお知らせください。")]
        if text == "直す":
            self._set(user_id, "repair_S7_fix", data)
            return [msg("直す項目を選んでください。", ["機器", "型番", "症状", "希望", "受け渡し"])]
        return self._bad_input(user_id, data, "repair_S7", self._confirm_msg(data))

    def _step_repair_S7_fix(self, user_id, data, text, is_image):
        data["return_confirm"] = True
        data["attempts"] = 0
        if text == "機器":
            self._set(user_id, "repair_S1", data)
            return [msg("機器の種類を教えてください。", DEVICES)]
        if text == "型番":
            self._set(user_id, "repair_S2", data)
            return [msg("型番を教えてください。写真でも大丈夫です。分からなければ「わからない」で進めます。")]
        if text == "症状":
            data["symptom_parts"] = []
            data["symptom_photos"] = 0
            self._set(user_id, "repair_S3", data)
            return [msg("症状を改めて教えてください。終わったら「終わり」と送ってください。")]
        if text == "希望":
            self._set(user_id, "repair_S5", data)
            return [msg("ご希望を改めて教えてください。")]
        if text == "受け渡し":
            self._set(user_id, "repair_S6", data)
            return [msg("受け渡しの希望を選んでください。", HANDOVER_OPTIONS)]
        return self._bad_input(user_id, data, "repair_S7_fix", msg("直す項目を選んでください。", ["機器", "型番", "症状", "希望", "受け渡し"]))
