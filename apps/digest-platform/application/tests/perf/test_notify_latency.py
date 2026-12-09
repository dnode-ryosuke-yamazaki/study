"""1件の失敗の通知を、投稿用ファイルの書き出しまで終えるのにかかる時間を測る性能テスト。

失敗の確定から投稿用ファイルの書き出しまでを1分以内に収める要件を、数値で確かめる。
一時フォルダを投稿先にした一時の設定ファイルを作り、本物の judge_and_notify と書き出し部品で1件を通知して、
返るまでが40秒(要件の2/3)以内で、投稿用ファイルが1つできることを合格とする。
"""

import functools
import json
import os
import shutil
import time
import unittest

from failure_notification import judge_and_notify, writer

from tests.perf import support

NOTIFY_LIMIT_SECONDS = 40.0

FAILURE = {
    "app": "news-digest",
    "kind": "publish",
    "date": "2026-11-06",
    "edition": None,
    "attempt": 4,
    "maxAttempts": 4,
    "manual": False,
    "failureKind": "temporary_failure",
    "finalReason": "exhausted",
    "failedAt": "2026-11-06T18:42:05+09:00",
    "alreadyNotified": False,
    "logPath": "/Users/someone/Library/Application Support/digest/news-digest/logs/publish/2026-11-06-4.log",
}


class NotifyLatencyTest(unittest.TestCase):
    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#非機能要件-1
    def test_1件の失敗の通知が投稿用ファイルの書き出しまで40秒以内に済む(self):
        """否定確認: NOTIFY_LIMIT_SECONDS を 0.0001 にすると落ちる"""
        root = support.mkdtemp()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        folder = os.path.join(root, "teamsNotice", "digest-monitor")
        os.makedirs(folder)
        profiles = os.path.join(root, "project-profiles.json")
        with open(profiles, "w", encoding="utf-8") as f:
            json.dump({"user": {"teams": {"destinations": {writer.LABEL: {"folder_path": folder}}}}}, f,
                      ensure_ascii=False)
        write_post = functools.partial(writer.write_post, profiles_path=profiles)

        started = time.monotonic()
        result = judge_and_notify(dict(FAILURE), write_post=write_post)
        elapsed = time.monotonic() - started

        self.assertEqual(result, {"notified": True, "reason": "notified"})
        self.assertEqual(len(os.listdir(folder)), 1)
        self.assertLess(elapsed, NOTIFY_LIMIT_SECONDS, f"{elapsed:.3f}秒かかった")


if __name__ == "__main__":
    unittest.main()
