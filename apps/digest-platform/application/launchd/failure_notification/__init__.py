"""失敗通知(failure-notification)。

実行係(digest_runner/handoff.py)が同じ起動の中で judge_and_notify を呼び、確定した失敗と警告の12項目を渡す。
通知済みでなければ4要素の本文を Digestチャネルの監視スレッドの投稿先フォルダへ書き出し、結果の2項目を返す。
契約の正は specs/batch-runner/appendix.md「失敗通知に渡す項目と返る項目」。
"""

import datetime as dt

from . import message

KINDS = ("publish", "review")
FINAL_REASONS = ("exhausted", "permanent", "last_chance", "expired", "missed", "manual", "corrupt", "warning")
_REQUIRED = (
    "app", "kind", "date", "edition", "attempt", "maxAttempts", "manual",
    "failureKind", "finalReason", "failedAt", "alreadyNotified", "logPath",
)
_TEXTS = ("app", "kind", "date", "finalReason", "failedAt", "logPath")
_FLAGS = ("alreadyNotified", "manual")


def validate(failure):
    """契約に合わなければ ValueError。メッセージには項目名だけを入れ、値は入れない(値にパスが入るため)。"""
    if not isinstance(failure, dict):
        raise ValueError("failure-notification: 12項目が dict で渡されていない")
    missing = [key for key in _REQUIRED if key not in failure]
    if missing:
        raise ValueError("failure-notification: 項目が欠けている: " + ", ".join(missing))
    wrong = [key for key in _TEXTS if not isinstance(failure[key], str) or not failure[key]]
    wrong += [key for key in _FLAGS if not isinstance(failure[key], bool)]
    if "kind" not in wrong and failure["kind"] not in KINDS:
        wrong.append("kind")
    if "finalReason" not in wrong and failure["finalReason"] not in FINAL_REASONS:
        wrong.append("finalReason")
    if "failedAt" not in wrong:
        try:
            dt.datetime.fromisoformat(failure["failedAt"])
        except ValueError:
            wrong.append("failedAt")
    if wrong:
        raise ValueError("failure-notification: 項目の値が契約に合わない: " + ", ".join(wrong))


def judge_and_notify(failure, write_post=None):
    """12項目を受け取り {"notified": bool, "reason": "notified" | "already_notified" | "write_failed"} を返す。

    通知済みかどうかは実行係が渡す印だけで決め、確定の理由・試行回数・上限回数では見送らない。
    write_post は本文を受け取って書けたかを返す関数(既定は監視スレッドの投稿先へ書き出す)。
    """
    validate(failure)
    if failure["alreadyNotified"]:
        return {"notified": False, "reason": "already_notified"}
    if write_post is None:
        from .writer import write_post
    if write_post(message.build_message(failure)):
        return {"notified": True, "reason": "notified"}
    return {"notified": False, "reason": "write_failed"}
