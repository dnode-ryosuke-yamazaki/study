import unittest

from tests.failure_notification.support import RecordingWriter, failure

import failure_notification


class 実行係から受け取った12項目の確かめ(unittest.TestCase):
    """契約に合わない項目が来たとき、黙って通知も見送りもせず例外にする。
    実行係はそれを「通知の失敗」として記録し、渡し直すので、実行係側の不具合に気づける。"""

    def judge(self, data):
        return failure_notification.judge_and_notify(data, write_post=RecordingWriter())

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_12項目がそろって型が合っていれば例外にならない(self):
        result = self.judge(failure())
        self.assertEqual(result, {"notified": True, "reason": "notified"})

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_契約に無い項目が多く付いていても無視して通知する(self):
        result = self.judge(failure(extra="x"))
        self.assertTrue(result["notified"])

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_項目が1つでも欠けていれば欠けた項目名を挙げて例外にする(self):
        data = failure()
        del data["logPath"]
        with self.assertRaises(ValueError) as ctx:
            self.judge(data)
        self.assertIn("logPath", str(ctx.exception))

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_系統が記事公開と月次見直しのどちらでもなければ例外にする(self):
        """否定確認: 系統の値の照合を外すと落ちる。"""
        with self.assertRaises(ValueError) as ctx:
            self.judge(failure(kind="daily"))
        self.assertIn("kind", str(ctx.exception))

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_確定の理由が契約の8種のどれでもなければ例外にする(self):
        """否定確認: 確定の理由の値の照合を外すと落ちる。"""
        with self.assertRaises(ValueError) as ctx:
            self.judge(failure(finalReason="retrying"))
        self.assertIn("finalReason", str(ctx.exception))

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_既に通知済みかと手動実行かが真偽値でなければ例外にする(self):
        """否定確認: 真偽値の確かめを外すと落ちる。"""
        for key in ("alreadyNotified", "manual"):
            with self.subTest(key=key), self.assertRaises(ValueError) as ctx:
                self.judge(failure(**{key: "false"}))
            self.assertIn(key, str(ctx.exception))

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_文字列の項目が空や文字列でなければ例外にする(self):
        """前日以前の締めで失敗日時の無い記録が渡る経路があるため、None も確かめる。否定確認: 文字列かどうかと空かどうかの確かめを外す(None だけを弾く)と落ちる。"""
        for key, value in (("app", ""), ("date", None), ("failedAt", None), ("logPath", 3)):
            with self.subTest(key=key), self.assertRaises(ValueError) as ctx:
                self.judge(failure(**{key: value}))
            self.assertIn(key, str(ctx.exception))

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_失敗日時が日時として読めなければ例外にする(self):
        """否定確認: 日時としての読み取りを外すと落ちる。"""
        with self.assertRaises(ValueError) as ctx:
            self.judge(failure(failedAt="きのうの夕方"))
        self.assertIn("failedAt", str(ctx.exception))

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_例外のメッセージには項目の値を入れない(self):
        """値にはログのパス(ホームフォルダ名)が入りうるため、要約ログへ写る文に値を残さない。否定確認: メッセージに項目の値を添えると落ちる。"""
        with self.assertRaises(ValueError) as ctx:
            self.judge(failure(kind="secret-kind-value", failedAt="secret-date-value"))
        self.assertNotIn("secret-kind-value", str(ctx.exception))
        self.assertNotIn("secret-date-value", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
