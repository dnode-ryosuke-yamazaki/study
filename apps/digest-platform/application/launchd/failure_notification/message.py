"""監視スレッドに載せる本文(件名と4要素)の組み立て。書式の正は specs/failure-notification/appendix.md「本文」。

載せるのはアプリ名・ジョブ名・失敗日時・ログの場所だけ。失敗の種類・確定の理由・回数・手動かどうかの値は載せない。
値はすべて HTML のエスケープをかけ、ログの場所はリンクにしない(このMacのパスは Teams から開けないため)。
"""

import datetime as dt
import html
import os

JST = dt.timezone(dt.timedelta(hours=9))
KIND_NAMES = {"publish": "記事公開", "review": "月次見直し"}
WARNING_NOTE = "(公開は成功、新着の送り出しに失敗)"


def _failed_at(value):
    stamp = dt.datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=JST)
    return stamp.astimezone(JST).strftime("%Y-%m-%d %H:%M")


def _short_path(path, home):
    """ホームフォルダで始まるパスを ~ に置き換える(利用者名を Teams に出さない)。"""
    if home and (path == home or path.startswith(home.rstrip("/") + "/")):
        return "~" + path[len(home.rstrip("/")):]
    return path


def build_message(failure, home=None):
    """12項目から本文の HTML断片を返す。home はテスト用(既定はこのMacのホームフォルダ)。"""
    home = os.path.expanduser("~") if home is None else home
    warning = failure["finalReason"] == "warning"
    job = f"{KIND_NAMES[failure['kind']]} {failure['date']}"
    if failure.get("edition"):
        job += f" {failure['edition']}"
    if warning:
        job += WARNING_NOTE
    lines = [
        f"<b>{'【警告】' if warning else '【失敗】'}{html.escape(failure['app'])}</b>",
        "ジョブ: " + html.escape(job),
        "失敗日時: " + _failed_at(failure["failedAt"]),
        "ログ: " + html.escape(_short_path(failure["logPath"], home)),
    ]
    return "<br>".join(lines)
