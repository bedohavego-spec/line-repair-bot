# -*- coding: utf-8 -*-
"""
修理受付LINEボット 試作 - 会話シミュレーション／自動テスト

LINEなしで、設計書のテストシナリオ R1〜R10 相当を流して結果を表示する。
実行:  python simulate.py
"""
from bot_engine import BotEngine

PASS, FAIL = "PASS", "FAIL"
results = []


def say(engine, user, text=None, is_image=False, show=True):
    replies = engine.handle(user, text=text, is_image=is_image)
    if show:
        you = "（写真）" if is_image else text
        print(f"  お客様: {you}")
        for r in replies:
            btns = f"  [ボタン: {' / '.join(r['quick_reply'])}]" if r.get("quick_reply") else ""
            print(f"  ボット: {r['text']}{btns}")
    return replies


def check(name, cond, detail=""):
    results.append((name, cond))
    print(f"  -> {PASS if cond else FAIL} {name} {detail}")


def all_text(replies):
    return "\n".join(r["text"] for r in replies)


def scenario_r1(engine):
    print("\n=== R1 通常受付（LC-32D / HHH4） ===")
    u = "r1"
    say(engine, u, "修理を頼む")
    say(engine, u, "ファンヒーター")
    say(engine, u, "トヨトミ LC-32D")
    say(engine, u, "HHH4")
    say(engine, u, "終わり")
    say(engine, u, "HHH4")          # 追加質問1：エラー表示
    say(engine, u, "ない")          # 追加質問2：安全確認
    say(engine, u, "根本的に直してほしい")
    replies = say(engine, u, "持ち込み")
    check("確認画面に3項目が揃う", all(k in all_text(replies) for k in ("LC-32D", "HHH4", "根本的に直してほしい")))
    replies = say(engine, u, "これで受付する")
    txt = all_text(replies)
    case_no = txt.split("受付番号は ")[1].split(" です")[0] if "受付番号は " in txt else None
    check("受付番号が発行される", case_no is not None, case_no or "")
    case = engine.get_case(case_no) if case_no else None
    check("案件が記録される", case is not None and case[1] == "ファンヒーター" and "HHH4" in case[3])
    notifs = engine.get_notifications()
    check("高島さんへの通知が作られる", any(n[0] == case_no and n[1] == 0 for n in notifs))
    replies = say(engine, u, "状況確認")
    check("R9 状況確認は金額・予定日なしで状態だけ返す", "受付しました。内容を確認しています" in all_text(replies))


def scenario_r2_r3(engine):
    print("\n=== R2 写真だけの型番 / R3 全部「わからない」 ===")
    u = "r2"
    say(engine, u, "修理を頼む")
    say(engine, u, "パソコン")
    say(engine, u, is_image=True)   # 型番ラベル写真
    say(engine, u, "電源が入らない")
    say(engine, u, "終わり")
    say(engine, u, "わからない")
    say(engine, u, "わからない")
    say(engine, u, "わからない")
    replies = say(engine, u, "まだ未定")
    check("R2 写真で型番を代替できる", "写真あり" in all_text(replies))
    replies = say(engine, u, "これで受付する")
    check("R2/R3 詰まらず受付完了する", "受付番号は " in all_text(replies))

    u = "r3"
    say(engine, u, "修理を頼む")
    say(engine, u, "ファンヒーター")
    say(engine, u, "わからない")
    say(engine, u, "わからない")
    say(engine, u, "終わり")
    say(engine, u, "わからない")
    say(engine, u, "わからない")
    say(engine, u, "わからない")
    say(engine, u, "持ち込み")
    replies = say(engine, u, "これで受付する")
    check("R3 「わからない」連打でも受付完了", "受付番号は " in all_text(replies))


def scenario_r4(engine):
    print("\n=== R4 安全ゲート（異臭） ===")
    u = "r4"
    say(engine, u, "修理を頼む")
    say(engine, u, "ファンヒーター")
    say(engine, u, "わからない")
    replies = say(engine, u, "点火すると異臭がします")
    check("安全ゲートが割り込む", "使用を止めて" in all_text(replies))
    notifs = engine.get_notifications()
    check("緊急通知が作られる", any(n[1] == 1 for n in notifs))
    replies = say(engine, u, "どうすればいいですか")
    check("緊急後は人対応モード（自動で約束しない）", "折り返しご連絡します" in all_text(replies))


def scenario_r5_r6(engine):
    print("\n=== R5 中断と再開 / R6 確認画面で直す ===")
    u = "r5"
    say(engine, u, "修理を頼む")
    say(engine, u, "パソコン")
    say(engine, u, "やめる")
    replies = say(engine, u, "こんにちは")
    check("R5 中断後に再開を聞く", "途中です" in all_text(replies))
    say(engine, u, "続ける")
    say(engine, u, "わからない")
    say(engine, u, "遅い")
    say(engine, u, "終わり")
    say(engine, u, "今日")
    say(engine, u, "入る")
    say(engine, u, "早く直したい")
    say(engine, u, "持ち込み")
    say(engine, u, "直す")
    say(engine, u, "症状")
    say(engine, u, "起動に時間がかかる")
    replies = say(engine, u, "終わり")
    check("R6 症状だけ直して確認画面に戻る", "起動に時間がかかる" in all_text(replies) and "早く直したい" in all_text(replies))
    replies = say(engine, u, "これで受付する")
    check("R6 修正後に受付完了", "受付番号は " in all_text(replies))


def scenario_r8(engine):
    print("\n=== R8 人に相談 ===")
    u = "r8"
    say(engine, u, "修理を頼む")
    replies = say(engine, u, "人に相談")
    check("人への切り替え文が返る", "折り返しご連絡します" in all_text(replies))
    replies = say(engine, u, "パソコンです")
    check("切替後はボットが割り込まない", "確認中です" in all_text(replies))


def main():
    engine = BotEngine(":memory:")
    scenario_r1(engine)
    scenario_r2_r3(engine)
    scenario_r4(engine)
    scenario_r5_r6(engine)
    scenario_r8(engine)
    print("\n===== 結果 =====")
    passed = sum(1 for _, ok in results if ok)
    for name, ok in results:
        print(f"{PASS if ok else FAIL}  {name}")
    print(f"{passed}/{len(results)} passed")
    raise SystemExit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
