"""失敗通知のテストで使う小道具。

失敗通知に渡る12項目の正は specs/batch-runner/appendix.md「失敗通知に渡す項目と返る項目」。
"""

import os
import shutil
import tempfile
import unittest

FINAL_REASONS = ("exhausted", "permanent", "last_chance", "expired", "missed", "manual", "corrupt", "warning")


def failure(**over):
    """契約どおりの12項目(記事公開の上限到達)を返す。over で値を差し替える。"""
    data = {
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
    data.update(over)
    return data


class RecordingWriter:
    """投稿用ファイルの書き出しの偽物。渡された本文を控え、決めた結果を返す。"""

    def __init__(self, result=True):
        self.result = result
        self.contents = []

    def __call__(self, content):
        self.contents.append(content)
        return self.result


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="failure-notification-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)
