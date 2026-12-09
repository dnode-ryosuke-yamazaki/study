import datetime as dt
import io
import json
import os
import unittest
from contextlib import redirect_stderr

from tests.failure_notification.support import TempDirTestCase

from failure_notification import writer

NOW = dt.datetime(2026, 11, 6, 18, 42, 5)
BODY = "<b>【失敗】news-digest</b><br>ジョブ: 記事公開 2026-11-06"


class 監視スレッドの投稿先への書き出し(TempDirTestCase):
    """teams-post と同じ規則(投稿先フォルダに post-<日時>.txt を新規作成)で書き、Power Automate がそのまま投稿できるようにする。
    一瞬の書き込みの失敗はその場で10秒おきに最大3回やり直し、設定やフォルダが無いときは試し直しても変わらないので1回で諦める。
    設定ファイルは project-profiles.example.json の destinations の形から機微値を除いて作る。"""

    def setUp(self):
        super().setUp()
        self.folder = self.path("teamsNotice", "digest-monitor")
        os.makedirs(self.folder)
        self.profiles = self.path("project-profiles.json")
        self.write_profiles({"Digest監視": {"folder_path": self.folder, "channel_type": "private"}})
        self.sleeps = []

    def write_profiles(self, destinations):
        with open(self.profiles, "w", encoding="utf-8") as f:
            json.dump({"user": {"teams": {"destinations": destinations}}, "profiles": {}}, f, ensure_ascii=False)

    def write(self, content=BODY, **kwargs):
        kwargs.setdefault("profiles_path", self.profiles)
        kwargs.setdefault("now", NOW)
        kwargs.setdefault("sleep", self.sleeps.append)
        kwargs.setdefault("set_policy", lambda: None)
        self.err = io.StringIO()
        with redirect_stderr(self.err):
            return writer.write_post(content, **kwargs)

    def posted(self):
        return sorted(os.listdir(self.folder))

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-4
    def test_投稿先フォルダに日時の名前で本文のファイルを新規に作る(self):
        self.assertTrue(self.write())
        self.assertEqual(self.posted(), ["post-20261106-184205.txt"])
        with open(os.path.join(self.folder, "post-20261106-184205.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), BODY)
        self.assertEqual(self.sleeps, [])

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-6
    def test_同じ秒の名前が埋まっていれば連番を付けて上書きせずに書く(self):
        """上書きすると Power Automate の新規作成のきっかけが出ないため。否定確認: 新規作成を上書きに変えると落ちる。"""
        self.assertTrue(self.write("1つ目"))
        self.assertTrue(self.write("2つ目"))
        self.assertEqual(self.posted(), ["post-20261106-184205-2.txt", "post-20261106-184205.txt"])
        with open(os.path.join(self.folder, "post-20261106-184205.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "1つ目")

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-6
    def test_投稿先の設定が無い壊れている表示名やフォルダの指定が無いときは試し直さずに諦める(self):
        """否定確認: 設定が無いときも10秒待ってから諦めるようにすると落ちる。"""
        cases = {
            "設定ファイルが無い": lambda: os.remove(self.profiles),
            "JSONが壊れている": lambda: open(self.profiles, "w").write("{"),
            "表示名が無い": lambda: self.write_profiles({"プライベート(自分用)": {"folder_path": self.folder}}),
            "フォルダの指定が無い": lambda: self.write_profiles({"Digest監視": {"channel_type": "private"}}),
        }
        for name, breaker in cases.items():
            with self.subTest(name=name):
                self.write_profiles({"Digest監視": {"folder_path": self.folder, "channel_type": "private"}})
                breaker()
                self.sleeps.clear()
                self.assertFalse(self.write())
                self.assertEqual(self.sleeps, [])
                self.assertEqual(self.posted(), [])

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-6
    def test_投稿先フォルダが無いときは作らずに1回で諦める(self):
        """同期が外れているのにローカルにだけフォルダを作って成功扱いにしないため。否定確認: フォルダを作るようにすると落ちる。"""
        os.rmdir(self.folder)
        self.assertFalse(self.write())
        self.assertFalse(os.path.exists(self.folder))
        self.assertEqual(self.sleeps, [])

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-6
    def test_書き込みに3回とも失敗したら10秒おきに試して諦め例外の種類だけを標準エラーに出す(self):
        """否定確認: やり直しの回数を1回にすると落ちる。"""
        calls = []

        def broken_open(path, mode, encoding):
            calls.append(path)
            raise PermissionError(13, "denied", path)

        self.assertFalse(self.write(opener=broken_open))
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.sleeps, [10, 10])
        self.assertEqual(self.err.getvalue(), "failure-notification: write_failed PermissionError\n")
        self.assertNotIn(self.folder, self.err.getvalue())

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-6
    def test_2回目で書ければ通知したとして返す(self):
        """否定確認: やり直しで書けたときに書き出し失敗と返すと落ちる。"""
        state = {"n": 0}

        def flaky_open(path, mode, encoding):
            state["n"] += 1
            if state["n"] == 1:
                raise OSError(11, "Resource deadlock avoided")
            return open(path, mode, encoding=encoding)

        self.assertTrue(self.write(opener=flaky_open))
        self.assertEqual(self.sleeps, [10])
        self.assertEqual(len(self.posted()), 1)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-6
    def test_作ったあとの書き込みで失敗したらそのファイルを消してからやり直す(self):
        """書きかけのファイルが Power Automate に拾われて不完全な本文が投稿されないようにする。
        否定確認: 失敗したファイルを消さないと落ちる。"""
        state = {"n": 0}

        class BrokenFile(io.StringIO):
            def write(self, _):
                raise OSError(28, "No space left on device")

        def half_open(path, mode, encoding):
            state["n"] += 1
            if state["n"] == 1:
                open(path, mode, encoding=encoding).close()
                return BrokenFile()
            return open(path, mode, encoding=encoding)

        self.assertTrue(self.write(opener=half_open))
        self.assertEqual(self.posted(), ["post-20261106-184205.txt"])
        with open(os.path.join(self.folder, "post-20261106-184205.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), BODY)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-6
    def test_同じ秒の名前が1000件まで埋まっていれば書き出し失敗にする(self):
        """否定確認: 連番の上限を1001にすると落ちる。"""
        names = ["post-20261106-184205.txt"] + [f"post-20261106-184205-{n}.txt" for n in range(2, 1001)]
        for name in names:
            open(os.path.join(self.folder, name), "w").close()
        self.assertFalse(self.write())
        self.assertEqual(len(self.posted()), 1000)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#通知の本文と投稿-4
    def test_書き出しの前にデータレスのファイルを実体化するIO方針に切り替える(self):
        """launchd から OneDrive の同期フォルダへ書くと EDEADLK になる例への備え。切り替えに失敗しても書き出しは続ける。
        否定確認: IO方針の切り替えの呼び出しを外すと落ちる。"""
        called = []

        def failing_policy():
            called.append(True)
            raise OSError("not supported")

        self.assertTrue(self.write(set_policy=failing_policy))
        self.assertEqual(called, [True])
        self.assertEqual(len(self.posted()), 1)


if __name__ == "__main__":
    unittest.main()
