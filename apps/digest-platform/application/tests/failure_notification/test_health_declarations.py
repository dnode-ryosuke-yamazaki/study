import datetime as dt
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout

from tests.failure_notification.support import TempDirTestCase

import make_health_declarations as decl
import make_plists
from digest_runner import registry


def _publish(enabled, weekdays, max_attempts=4):
    return {
        "enabled": enabled,
        "weekdays": weekdays,
        "editionByWeekday": None,
        "maxAttempts": max_attempts,
        "command": ["{node}", "publish.ts"],
        "artifacts": ["out/{date}{edition}/index.html"],
    }


def _review(day):
    return {"dayOfMonth": day, "maxAttempts": 1, "command": ["{node}", "review.ts"], "artifacts": ["reviews/{yearMonth}.md"]}


# 有効で毎日・有効で週1回(土曜)・無効・見直しの日ありとなしを並べたテスト用の登録表
REGISTRY = {
    "apps": {
        "daily-digest": {"publish": _publish(True, list(range(7))), "review": _review(None)},
        "weekly-digest": {"publish": _publish(True, [6]), "review": _review(15)},
        "off-digest": {"publish": _publish(False, list(range(7))), "review": _review(None)},
    }
}

PUBLISH_TIMES = ["06:30", "10:30", "14:30", "18:30"]


def entries():
    return {e["label"]: e for e in decl.build_entries(registry.Registry(REGISTRY))}


class 登録表から作るヘルスチェックの宣言の条目(TempDirTestCase):
    """plist と同じ登録表から宣言を作り、起動時刻と点検の時刻の一覧がずれないようにする。
    否定確認: 記事公開の有効の印を見ずに登録表の生の値から条目を作ると、無効なアプリの条目が出て落ちる"""

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-1
    def test_有効な記事公開と見直しの日が決まった月次見直しだけが条目になり無効なアプリと日が未定の見直しは出ない(self):
        self.assertEqual(
            sorted(entries()),
            sorted([
                "com.example.digest-daily-digest-publish",
                "com.example.digest-weekly-digest-publish",
                "com.example.digest-weekly-digest-review",
            ]),
        )

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-1
    def test_有効なアプリが1つも無い登録表では条目が1つもできず配信サーバーの条目も作らない(self):
        data = {"apps": {"off-digest": {"publish": _publish(False, [0]), "review": _review(None)}}}
        self.assertEqual(decl.build_entries(registry.Registry(data)), [])


class 毎日のジョブと毎日は動かないジョブの点検のさせ方(TempDirTestCase):
    """毎日のアプリは定時の起動時刻すべてで稼働を点検させ、週1回と月次見直しは登録の有無だけを点検させる。
    否定確認: 毎日の判定を「配信曜日が7曜日すべて」から「1曜日以上」にゆるめると、週1回のアプリに印が付かず落ちる"""

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-2
    def test_毎日のアプリの記事公開は時刻4つの定時ジョブで毎日動くとは限らない印を付けない(self):
        entry = entries()["com.example.digest-daily-digest-publish"]
        self.assertEqual(entry["trigger"], {"type": "calendar", "times": PUBLISH_TIMES})
        self.assertNotIn("notAlwaysScheduled", entry)
        self.assertEqual(entry["name"], "digest daily-digest 記事公開")
        self.assertEqual(entry["description"], "daily-digest の記事を作って公開する(失敗すると監視スレッドに届く)")

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-2
    def test_週1回のアプリの記事公開と月次見直しは毎日動くとは限らない印と理由の注記が付く(self):
        weekly = entries()["com.example.digest-weekly-digest-publish"]
        review = entries()["com.example.digest-weekly-digest-review"]
        for entry in (weekly, review):
            self.assertIs(entry["notAlwaysScheduled"], True)
            self.assertTrue(entry["_notAlwaysScheduledComment"])
        self.assertEqual(weekly["trigger"]["times"], PUBLISH_TIMES)
        self.assertEqual(weekly["description"], "weekly-digest の記事を作って公開する(土曜日)")
        self.assertEqual(review["trigger"], {"type": "calendar", "times": ["07:30"]})
        self.assertEqual(review["name"], "digest weekly-digest 月次見直し")
        self.assertEqual(review["description"], "weekly-digest の月次見直し案を作る(毎月15日)")

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-2
    def test_識別名と時刻がplistの生成スクリプトが作る起動の識別名と時刻に一致する(self):
        binaries = {"node": "/n", "claude": "/c", "python": "/p"}
        plists = make_plists.generate(registry.Registry(REGISTRY), binaries, self.tmp)
        made = entries()
        self.assertEqual(sorted(p["Label"] for p in plists.values()), sorted(made))
        for plist in plists.values():
            times = sorted({f"{i['Hour']:02d}:{i['Minute']:02d}" for i in plist["StartCalendarInterval"]})
            self.assertEqual(sorted(made[plist["Label"]]["trigger"]["times"]), times, plist["Label"])


class 宣言が読む実行係のログと印(TempDirTestCase):
    """実行係の要約ログに出る成功の印を最終成功日時、失敗の印を失敗として読ませる。
    否定確認: 読むファイルを runner-<系統>.log から launchd の標準出力のログに変えると落ちる"""

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-3
    def test_条目は系統ごとの要約ログを成功の印と失敗の印で読む(self):
        for label, entry in entries().items():
            app, kind = label[len("com.example.digest-"):].rsplit("-", 1)
            self.assertEqual(
                entry["evidence"],
                {
                    "format": "log",
                    "path": f"~/Library/Application Support/digest/{app}/runner-{kind}.log",
                    "doneMarker": "RUN-SUCCEEDED",
                    "failureMarkers": ["RUN-FAILED"],
                },
                label,
            )


class 引数なしの実行は条目を見せるだけ(TempDirTestCase):
    """--apply を付けなければ宣言ファイルを変えずに、作った条目を標準出力に出す。
    否定確認: 引数なしでも反映の処理に進めると、条目が標準出力に出ず落ちる"""

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-1
    def test_引数なしなら条目のJSONを標準出力に出し宣言ファイルには触らない(self):
        reg_path = self.path("apps.json")
        with open(reg_path, "w", encoding="utf-8") as f:
            json.dump(REGISTRY, f)
        target = self.path("automation-health-check.json")
        with open(target, "w", encoding="utf-8") as f:
            json.dump({"jobs": []}, f)
        before = os.stat(target).st_mtime_ns
        out = io.StringIO()
        with redirect_stdout(out):
            code = decl.main([], registry_path=reg_path, declarations_path=target)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(e["label"] for e in json.loads(out.getvalue())), sorted(entries()))
        self.assertEqual(os.stat(target).st_mtime_ns, before)
        self.assertEqual(sorted(os.listdir(self.tmp)), ["apps.json", "automation-health-check.json"])


NOW = dt.datetime(2026, 11, 10, 9, 5, 7)
OTHER_JOB = {"name": "夜間バッチ", "label": "com.example.night-batch", "trigger": {"type": "calendar", "times": ["01:00"]}}
STALE_JOB = {"name": "digest old-digest 記事公開", "label": "com.example.digest-old-digest-publish"}


class 宣言ファイルへの反映(TempDirTestCase):
    """アプリを有効・無効にするたびに流しても同じ結果になり、無効にしたアプリの条目も消えるようにする。
    書き換える前の宣言ファイルは控えとして残し、他のジョブの条目と注記のキーには触らない。
    否定確認: 既存の条目を取り除く処理を外すと、2回目の反映で digest の条目が重なって落ちる"""

    def setUp(self):
        super().setUp()
        self.registry_path = self.path("apps.json")
        with open(self.registry_path, "w", encoding="utf-8") as f:
            json.dump(REGISTRY, f)
        self.target = self.path("automation-health-check.json")
        self.original = {"_comment": "宣言の説明", "jobs": [OTHER_JOB, STALE_JOB]}
        with open(self.target, "w", encoding="utf-8") as f:
            json.dump(self.original, f, ensure_ascii=False)

    def apply(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = decl.main(["--apply"], registry_path=self.registry_path, declarations_path=self.target, now=NOW)
        self.out, self.err = out.getvalue(), err.getvalue()
        return code

    def read(self, path=None):
        with open(path or self.target, encoding="utf-8") as f:
            return json.load(f)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-1
    def test_digestの条目を作り直した条目に置き換え無効にしたアプリの条目は消え他のジョブと注記は残る(self):
        self.assertEqual(self.apply(), 0)
        data = self.read()
        self.assertEqual(data["_comment"], "宣言の説明")
        self.assertEqual(data["jobs"][0], OTHER_JOB)
        self.assertEqual(data["jobs"][1:], decl.build_entries(registry.Registry(REGISTRY)))
        self.assertNotIn(STALE_JOB["label"], [j["label"] for j in data["jobs"]])

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-1
    def test_2回流しても宣言ファイルの内容は1回目と同じになる(self):
        self.apply()
        first = self.read()
        self.assertEqual(self.apply(), 0)
        self.assertEqual(self.read(), first)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-1
    def test_書き換える前の宣言ファイルが日時付きの控えとして残り控えの名前と反映した識別名を標準出力に出す(self):
        self.apply()
        backup = self.target + ".bak-20261110-090507"
        self.assertEqual(self.read(backup), self.original)
        self.assertIn(os.path.basename(backup), self.out)
        for label in entries():
            self.assertIn(label, self.out)


class 宣言ファイルが使えないときは書き換えない(TempDirTestCase):
    """宣言ファイルが無い・JSON として読めないときに作り直すと、日次ヘルスチェックの他のジョブの宣言を失う。
    否定確認: 読めないときに空の宣言から作り直すようにすると、終了コードが0になり落ちる"""

    def setUp(self):
        super().setUp()
        self.registry_path = self.path("apps.json")
        with open(self.registry_path, "w", encoding="utf-8") as f:
            json.dump(REGISTRY, f)
        self.target = self.path("automation-health-check.json")

    def apply(self):
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = decl.main(["--apply"], registry_path=self.registry_path, declarations_path=self.target, now=NOW)
        self.err = err.getvalue()
        return code

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-1
    def test_宣言ファイルが無ければ作らずに終了コード1で終わる(self):
        self.assertEqual(self.apply(), 1)
        self.assertEqual(sorted(os.listdir(self.tmp)), ["apps.json"])
        self.assertTrue(self.err)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#ヘルスチェックの宣言への追加-1
    def test_JSONとして読めない宣言ファイルは書き換えず控えも作らずに終了コード1で終わる(self):
        for broken in ("{ 壊れた", json.dumps({"jobs": "一覧でない"}), json.dumps([1, 2])):
            with self.subTest(broken=broken):
                with open(self.target, "w", encoding="utf-8") as f:
                    f.write(broken)
                self.assertEqual(self.apply(), 1)
                with open(self.target, encoding="utf-8") as f:
                    self.assertEqual(f.read(), broken)
                self.assertEqual(sorted(os.listdir(self.tmp)), ["apps.json", "automation-health-check.json"])
