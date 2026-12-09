import datetime as dt
import functools
import json
import os
import unittest
from unittest import mock

from tests.failure_notification.support import TempDirTestCase
from tests.runner.handoff_support import JST, attempt

import failure_notification
from digest_runner import handoff, state
from failure_notification import writer


class 実行係の引き渡し口から本物の失敗通知を呼ぶ(TempDirTestCase):
    """実行係は handoff.notify で失敗通知の判定関数を呼び、返り値の形を確かめて実行状態に残す。
    偽の関数ではなく本物を通し、通知した・通知済み・書き出し失敗の3つが受け入れられ、契約違反は「通知の失敗」になることを確かめる。
    書き出し先は一時の設定ファイルに向け、本物の投稿先には書かない。"""

    def setUp(self):
        super().setUp()
        self.folder = self.path("digest-monitor")
        os.makedirs(self.folder)
        profiles = self.path("project-profiles.json")
        with open(profiles, "w", encoding="utf-8") as f:
            json.dump({"user": {"teams": {"destinations": {"Digest監視": {"folder_path": self.folder}}}}}, f,
                      ensure_ascii=False)
        fake_write = functools.partial(writer.write_post, profiles_path=profiles, sleep=lambda _: None,
                                       set_policy=lambda: None)
        patcher = mock.patch.object(writer, "write_post", fake_write)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.judge = handoff.resolve_judge_fn({})

    def built(self, notified=False, **over):
        data = state.empty("news-digest", "publish", "2026-11-06", None, 4)
        for no in range(1, 5):
            state.add_attempt(data, attempt(no, ended="2026-11-06T18:42:05+09:00",
                                            log=f"/d/logs/publish/2026-11-06-{no}.log"))
        state.set_status(data, "failed", "exhausted")
        data["notified"] = notified
        failure = handoff.build({"manual": False}, data, "temporary_failure", "exhausted",
                                dt.datetime(2026, 11, 6, 18, 42, 5, tzinfo=JST), "/d/logs/publish/2026-11-06-4.log")
        failure.update(over)
        return failure

    def test_既定のモジュール名で本物の判定関数が読み込まれる(self):
        self.assertEqual(handoff.module_name({}), "failure_notification")
        self.assertIs(handoff.FUNCTION_NAME, "judge_and_notify")
        self.assertTrue(callable(failure_notification.judge_and_notify))

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_通知したときは通知したとして受け入れられ投稿先にファイルができる(self):
        """否定確認: 判定関数が契約外の理由を返すと落ちる。"""
        self.assertEqual(handoff.notify(self.judge, self.built()), {"notified": True, "reason": "notified"})
        self.assertEqual(len(os.listdir(self.folder)), 1)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_通知済みのときは通知済みのため見送りとして受け入れられる(self):
        self.assertEqual(handoff.notify(self.judge, self.built(notified=True)),
                         {"notified": False, "reason": "already_notified"})
        self.assertEqual(os.listdir(self.folder), [])

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_書き出せないときは書き出し失敗として受け入れられる(self):
        os.rmdir(self.folder)
        self.assertEqual(handoff.notify(self.judge, self.built()), {"notified": False, "reason": "write_failed"})

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の判定-6
    def test_契約に合わない12項目は通知の失敗になり記録に値が残らない(self):
        """前日以前の締めで失敗日時の無い記録が渡る経路(failedAt が None)も含める。"""
        cases = {
            "項目の欠け": lambda f: f.pop("logPath"),
            "型の誤り": lambda f: f.update(alreadyNotified="no"),
            "系統の値の誤り": lambda f: f.update(kind="daily"),
            "確定の理由の値の誤り": lambda f: f.update(finalReason="retrying"),
            "失敗日時が読めない": lambda f: f.update(failedAt=None),
        }
        for name, breaker in cases.items():
            with self.subTest(name=name):
                failure = self.built()
                breaker(failure)
                result = handoff.notify(self.judge, failure)
                self.assertEqual((result["notified"], result["reason"]), (False, "notify_error"))
                self.assertTrue(result["error"].startswith("ValueError: failure-notification:"))
                self.assertNotIn("/d/logs", result["error"])
        self.assertEqual(os.listdir(self.folder), [])


if __name__ == "__main__":
    unittest.main()
