import re
import unittest

from tests.failure_notification.support import failure

from failure_notification import message

HOME = "/Users/someone"


def build(**over):
    return message.build_message(failure(**over), home=HOME)


def parts(text):
    return text.split("<br>")


class 監視スレッドに載せる本文(unittest.TestCase):
    """運営者がログを開かなくても何が失敗したか分かるよう、件名とアプリ名・ジョブ名・失敗日時・ログの場所の4要素だけを載せる。
    エラーの中身や回数・理由の生の値は載せず、Teams に機微情報が流れる経路を作らない。"""

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-1、apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-3
    def test_失敗の本文は件名とジョブ名と失敗日時とログの場所の4行だけになる(self):
        """否定確認: 行を1つ足すと落ちる。"""
        self.assertEqual(parts(build()), [
            "<b>【失敗】news-digest</b>",
            "ジョブ: 記事公開 2026-11-06",
            "失敗日時: 2026-11-06 18:42",
            "ログ: ~/Library/Application Support/digest/news-digest/logs/publish/2026-11-06-4.log",
        ])

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-1、apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-3
    def test_警告の本文は件名が警告になりジョブ名のあとに公開は成功の定型句が付く(self):
        """否定確認: 確定の理由が警告かどうかの分岐を外すと落ちる。"""
        lines = parts(build(finalReason="warning", failureKind="broadcast_failed"))
        self.assertEqual(lines[0], "<b>【警告】news-digest</b>")
        self.assertEqual(lines[1], "ジョブ: 記事公開 2026-11-06(公開は成功、新着の送り出しに失敗)")
        self.assertEqual(len(lines), 4)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-1
    def test_月次見直しで編があればジョブ名に系統の日本語名と編が入る(self):
        """否定確認: ジョブ名に編を足す行を外すと落ちる。"""
        self.assertEqual(parts(build(kind="review", edition="am"))[1], "ジョブ: 月次見直し 2026-11-06 am")

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-1
    def test_失敗日時はほかの時差で渡されても日本時間で書く(self):
        """否定確認: 日本時間に直さずに書くと落ちる。"""
        self.assertEqual(parts(build(failedAt="2026-11-06T09:42:05+00:00"))[2], "失敗日時: 2026-11-06 18:42")

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-1
    def test_協定世界時では前日でも日本時間で翌日になる失敗日時は日本時間の日付で書く(self):
        """否定確認: 日付だけ日本時間に直さずに書く(時刻だけ直す)と落ちる。"""
        for value in ("2026-11-05T21:30:00Z", "2026-11-05T21:30:00+00:00"):
            with self.subTest(value=value):
                self.assertEqual(parts(build(failedAt=value))[2], "失敗日時: 2026-11-06 06:30")

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-1
    def test_時差の無い失敗日時は日本時間とみなして書く(self):
        """否定確認: 時差の無い値を協定世界時とみなすと落ちる。"""
        self.assertEqual(parts(build(failedAt="2026-11-06T18:42:05"))[2], "失敗日時: 2026-11-06 18:42")

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-2、apps/digest-platform/specs/failure-notification/requirements.md#本文に載せないもの-1
    def test_失敗の種類と確定の理由と回数と手動かどうかの値は本文に載せない(self):
        text = build(failureKind="permanent_failure", finalReason="permanent", attempt=3, maxAttempts=7, manual=True)
        for value in ("permanent", "3", "7", "True", "手動"):
            with self.subTest(value=value):
                self.assertNotIn(value, text)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-5
    def test_改行は改行タグで書きログの場所はリンクにしない(self):
        text = build()
        self.assertNotIn("\n", text)
        self.assertNotIn("<a", text)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-5
    def test_アプリ名やログの場所に山かっこがあってもHTMLとして崩れない(self):
        """否定確認: エスケープを外すと落ちる。"""
        text = build(app="a<b>", logPath="/tmp/x<script>.log")
        self.assertIn("【失敗】a&lt;b&gt;", text)
        self.assertIn("/tmp/x&lt;script&gt;.log", text)
        self.assertEqual(re.findall(r"<(/?\w+)", text), ["b", "/b", "br", "br", "br"])

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-5
    def test_ホームフォルダの外のログの場所はそのまま書く(self):
        """ホームフォルダ名と前方一致するだけの別のフォルダは置き換えない。否定確認: ホームフォルダの前方一致を区切りの / なしで比べると落ちる。"""
        self.assertEqual(parts(build(logPath="/Users/someone2/x.log"))[3], "ログ: /Users/someone2/x.log")


if __name__ == "__main__":
    unittest.main()
