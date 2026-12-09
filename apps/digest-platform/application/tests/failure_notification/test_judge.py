import unittest

from tests.failure_notification.support import FINAL_REASONS, RecordingWriter, failure

import failure_notification


class 確定済みの失敗を通知するかの判定(unittest.TestCase):
    """実行係は再実行を使い切った・直らない・手動実行の失敗と、成功したバッチの警告だけを渡してくる。
    失敗通知は回数で見送らず、同じ配信日・編で通知済みのときだけ見送る(失敗と警告で印は別)。"""

    def judge(self, writer=None, **over):
        self.writer = writer or RecordingWriter()
        return failure_notification.judge_and_notify(failure(**over), write_post=self.writer)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-1
    def test_再実行の無い月次見直しは1回目の失敗で通知する(self):
        """否定確認: 1回目の失敗を見送る分岐を足すと落ちる。"""
        result = self.judge(kind="review", attempt=1, maxAttempts=1, finalReason="exhausted")
        self.assertEqual(result, {"notified": True, "reason": "notified"})
        self.assertEqual(len(self.writer.contents), 1)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-2、apps/digest-platform/specs/failure-notification/requirements.md#通知のタイミング-1
    def test_確定の理由がどれでも試行回数が上限未満でも通知済みでなければ通知する(self):
        """最後の機会・前日以前の締めは上限未満のまま渡るため、回数で見送ると通知が出ない。
        否定確認: 試行回数が上限未満なら見送る分岐を足すと落ちる。"""
        for reason in FINAL_REASONS:
            with self.subTest(reason=reason):
                result = self.judge(finalReason=reason, attempt=1, maxAttempts=4)
                self.assertEqual(result, {"notified": True, "reason": "notified"})
                self.assertEqual(len(self.writer.contents), 1)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-3
    def test_再試行しても直らない失敗は上限に達していなくても通知する(self):
        result = self.judge(failureKind="permanent_failure", finalReason="permanent", attempt=1, maxAttempts=4)
        self.assertTrue(result["notified"])

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-4
    def test_手動実行の失敗は直ちに通知する(self):
        """否定確認: 手動実行の失敗を見送る分岐を足すと落ちる。"""
        result = self.judge(manual=True, finalReason="manual", attempt=0)
        self.assertEqual(result, {"notified": True, "reason": "notified"})

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-4、apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-5
    def test_手動実行の失敗でも同じ配信日で通知済みなら見送る(self):
        """否定確認: 手動実行なら通知済みの印を見ないようにすると落ちる。"""
        result = self.judge(manual=True, finalReason="manual", alreadyNotified=True)
        self.assertEqual(result, {"notified": False, "reason": "already_notified"})

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-5、apps/digest-platform/specs/failure-notification/requirements.md#通知のタイミング-3
    def test_通知済みなら書き出さずに通知済みのため見送りを返す(self):
        """否定確認: 通知済みの確かめを外すと落ちる。"""
        result = self.judge(alreadyNotified=True)
        self.assertEqual(result, {"notified": False, "reason": "already_notified"})
        self.assertEqual(self.writer.contents, [])

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-5、apps/digest-platform/specs/failure-notification/requirements.md#通知のタイミング-3
    def test_失敗を通知した日でも警告の印が偽なら警告を通知する(self):
        """実行係は警告なら警告用の印を渡すので、失敗通知は渡された印だけを見る。"""
        result = self.judge(finalReason="warning", failureKind="broadcast_failed", alreadyNotified=False)
        self.assertEqual(result, {"notified": True, "reason": "notified"})

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-6
    def test_書き出せなかったら書き出し失敗を返す(self):
        """否定確認: 書き出しの結果を見ずに通知したと返すと落ちる。"""
        result = self.judge(writer=RecordingWriter(result=False))
        self.assertEqual(result, {"notified": False, "reason": "write_failed"})


if __name__ == "__main__":
    unittest.main()
