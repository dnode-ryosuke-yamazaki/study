"""1回の実行の組み立て(T13〜T15, T17, T19, T20)のテスト。"""

import errno
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import config
import downloader
import fetch_transcripts
import state
import sync_monitor

基準時刻 = datetime(2026, 8, 19, 10, 40, tzinfo=timezone.utc)


def 発行時刻(分前: int = 0) -> str:
    return (基準時刻 - timedelta(minutes=分前)).isoformat(timespec="milliseconds")


class 実行の土台(unittest.TestCase):
    """各テストが実物の同期フォルダに触れないよう、一時ディレクトリで組み立てる。"""

    def setUp(self):
        self.一時ディレクトリ = tempfile.TemporaryDirectory()
        self.作業フォルダ = Path(self.一時ディレクトリ.name) / "transcript"
        self.状態フォルダ = Path(self.一時ディレクトリ.name) / "state"
        self.addCleanup(self.一時ディレクトリ.cleanup)
        self.状態パッチ = mock.patch.object(config, "状態フォルダ", self.状態フォルダ)
        self.状態パッチ.start()
        self.addCleanup(self.状態パッチ.stop)
        self.設定 = config.load(作業フォルダ=self.作業フォルダ)
        self.設定.台帳フォルダ.mkdir(parents=True)
        self.設定.urlフォルダ.mkdir(parents=True)

    def 台帳を置く(self, 録画の識別子="01ABCDEF", **上書き) -> Path:
        中身 = {
            "meetingName": "定例会議.mp4",
            "siteUrl": "https://example.sharepoint.com/sites/Team",
            "driveId": "b!dummy",
            "recordingId": 録画の識別子,
            "recordingCreatedAt": "2026-08-19T10:30:00.000Z",
            "source": "channel",
            "issuedAt": 発行時刻(1),
            "urls": ["https://example.sharepoint.com/dl1"],
        }
        中身.update(上書き)
        中身 = {キー: 値 for キー, 値 in 中身.items() if 値 is not ...}
        パス = self.設定.台帳フォルダ / f"{録画の識別子}.json"
        パス.write_text(json.dumps(中身, ensure_ascii=False), encoding="utf-8")
        return パス

    def urlファイルを置く(self, 録画の識別子="01ABCDEF", **上書き) -> Path:
        中身 = {
            "recordingId": 録画の識別子,
            "issuedAt": 発行時刻(0),
            "urls": [
                "https://example.sharepoint.com/dl1",
                "https://example.sharepoint.com/dl2",
            ],
        }
        中身.update(上書き)
        パス = self.設定.urlフォルダ / f"{録画の識別子}.json"
        パス.write_text(json.dumps(中身, ensure_ascii=False), encoding="utf-8")
        return パス

    def 取得を差し替える(self, 戻り値):
        return mock.patch.object(downloader, "取得する", return_value=戻り値)

    def 実行する(self, 現在時刻=None):
        return fetch_transcripts.実行する(self.設定, 現在時刻=現在時刻 or 基準時刻)


class 正常に取得できる場合(実行の土台):
    """1件のトランスクリプトが保存され、台帳が片付けられることを検証する。"""

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#トランスクリプトの取得と保存-2
    def test_保存されて台帳とurlファイルが削除されること(self):
        台帳のパス = self.台帳を置く()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            結果 = self.実行する()
        self.assertEqual(結果.成功件数, 1)
        self.assertFalse(台帳のパス.exists())
        # 出力置き場にはVTTと、その隣の出どころファイルだけが残る(一時ファイルの残骸が
        # 無い)。仕様: requirements.md#トランスクリプトの取得と保存 [6]
        保存されたファイル = list(self.設定.出力フォルダ.glob("*.vtt"))
        self.assertEqual(len(保存されたファイル), 1)
        self.assertEqual(
            {p.name for p in self.設定.出力フォルダ.iterdir()},
            {保存されたファイル[0].name, 保存されたファイル[0].name + ".source.json"},
        )

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#トランスクリプトの取得と保存-3
    def test_取得済みとして記録されること(self):
        self.台帳を置く()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            self.実行する()
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertTrue(読んだ状態.取得済みか(state.トランスクリプトの識別子("01ABCDEF", 0)))

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#トランスクリプトの取得と保存-2
    def test_2回実行しても重複して取得しないこと(self):
        self.台帳を置く()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")) as 呼び出し:
            self.実行する()
            self.実行する()
        self.assertEqual(呼び出し.call_count, 1)


class 件数の正がurlファイル側にある場合(実行の土台):
    """台帳よりURLファイルの件数が多い場合に、その件数が正になることを検証する。

    台帳の件数を正にすると、フロー②が2件発行しても台帳が1件なら1件保存した
    時点で完了と判定し、台帳を消して2件目を永久に取りこぼす。
    """

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#トランスクリプトの列挙-1
    def test_台帳1件でurlファイル2件なら2件取得されること(self):
        self.台帳を置く()
        self.urlファイルを置く()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")) as 呼び出し:
            結果 = self.実行する()
        self.assertEqual(呼び出し.call_count, 2)
        self.assertEqual(結果.成功件数, 2)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#トランスクリプトの列挙-3
    def test_1件だけ保存できた時点では台帳が削除されないこと(self):
        台帳のパス = self.台帳を置く()
        self.urlファイルを置く()
        # 1件目は成功、2件目は一時的失敗にする。
        戻り値たち = [
            downloader.成功(本文=b"WEBVTT\n"),
            downloader.一時的失敗(理由="HTTP 503", ステータス=503),
        ]
        with mock.patch.object(downloader, "取得する", side_effect=戻り値たち):
            結果 = self.実行する()
        self.assertEqual(結果.成功件数, 1)
        self.assertTrue(台帳のパス.exists())


class フェーズ2の主経路(実行の土台):
    """台帳にURLがなくURLファイルだけがある状態で消費できることを検証する。

    これはフェーズ2の通常経路。台帳側に比較対象の発行時刻がないため、
    新旧比較の分岐に含めると条件が成立せず発行されたURLを永久に消費しない。
    """

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/design.md#台帳の読み取りと使用するurlの一覧の決定バッチ
    def test_urlを持たない台帳とurlファイルの組み合わせで取得できること(self):
        self.台帳を置く(urls=[], issuedAt=...)
        self.urlファイルを置く(urls=["https://example.sharepoint.com/dl1"])
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            結果 = self.実行する()
        self.assertEqual(結果.成功件数, 1)


class トランスクリプトが0件の場合(実行の土台):
    """URLを持たない台帳が要発行として扱われ、記録に残ることを検証する。

    実運用で「要手動確認」に至る大半がこのケース(会議で文字起こしが
    有効でなかった場合)。
    """

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-7
    def test_要発行として扱われ台帳が残ること(self):
        台帳のパス = self.台帳を置く(urls=[], issuedAt=...)
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")) as 呼び出し:
            結果 = self.実行する()
        self.assertEqual(結果.要発行件数, 1)
        呼び出し.assert_not_called()
        self.assertTrue(台帳のパス.exists())

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#ダウンロードurlの発行要求-1
    def test_記録に残すのではなく発行を要求すること(self):
        """フェーズ1は記録が終端だったが、フェーズ2では再発行を依頼する。
        これによりトランスクリプトの生成が遅れても後から取得できる。
        """
        self.台帳を置く(urls=[], issuedAt=...)
        結果 = self.実行する()
        self.assertEqual(結果.発行要求件数, 1)
        self.assertTrue((self.設定.要求フォルダ / "01ABCDEF.json").exists())

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理結果の記録-3
    def test_自動で解消しうる状態は記録しないこと(self):
        """再発行で回復する見込みがあるうちは記録しない。5分ごとに同じ行が
        積み上がると、記録を見て気づくという目的が損なわれる。
        """
        self.台帳を置く(urls=[], issuedAt=...)
        self.実行する()
        self.assertFalse(self.設定.記録ファイル.exists())


class 期限しきい値を超えている場合(実行の土台):
    """古いURLはアクセスを試みず要発行にすることを検証する。

    確実に失敗する通信を省ける。
    """

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/design.md#台帳の読み取りと使用するurlの一覧の決定バッチ
    def test_アクセスを試みず要発行になること(self):
        self.台帳を置く(issuedAt=発行時刻(120))
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")) as 呼び出し:
            結果 = self.実行する()
        呼び出し.assert_not_called()
        self.assertEqual(結果.要発行件数, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#ダウンロードurlの発行要求-1
    def test_期限切れでも発行を要求すること(self):
        self.台帳を置く(issuedAt=発行時刻(120))
        結果 = self.実行する()
        self.assertEqual(結果.発行要求件数, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/design.md#台帳と要求のライフサイクル
    def test_古いurlファイルが削除されること(self):
        self.台帳を置く(issuedAt=発行時刻(120))
        urlのパス = self.urlファイルを置く(issuedAt=発行時刻(120))
        self.実行する()
        self.assertFalse(urlのパス.exists())


class 恒久的失敗の扱い(実行の土台):
    """同じURLを再試行せず、回数を録画単位で数えることを検証する。"""

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-3
    def test_台帳が削除されず残ること(self):
        台帳のパス = self.台帳を置く()
        with self.取得を差し替える(downloader.恒久的失敗(理由="HTTP 403", ステータス=403)):
            結果 = self.実行する()
        self.assertEqual(結果.恒久的失敗件数, 1)
        self.assertTrue(台帳のパス.exists())

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-1
    def test_次の実行で同じurlを再試行しないこと(self):
        """発行時刻を記録して除外する。しないと期限しきい値に達するまで
        5分ごとに死んだURLへアクセスし続ける。
        """
        self.台帳を置く()
        with self.取得を差し替える(
            downloader.恒久的失敗(理由="HTTP 403", ステータス=403)
        ) as 呼び出し:
            self.実行する()
            self.実行する()
        self.assertEqual(呼び出し.call_count, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-6
    def test_同一実行内の複数失敗で加算が1回だけであること(self):
        """一覧がまとめて期限切れになった場合に、1回の実行で即座に上限へ
        達して人手案件に落ちるのを防ぐ。
        """
        self.台帳を置く()
        self.urlファイルを置く()
        with self.取得を差し替える(downloader.恒久的失敗(理由="HTTP 403", ステータス=403)):
            self.実行する()
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertEqual(読んだ状態.録画の状態("01ABCDEF").恒久的失敗の回数, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理の順序と上限-3
    def test_上限に達した録画が処理対象から除外されること(self):
        self.台帳を置く()
        読んだ状態 = state.状態()
        読んだ状態.録画の状態("01ABCDEF").恒久的失敗の回数 = 3
        state.保存する(読んだ状態, self.設定.状態ファイル)
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")) as 呼び出し:
            結果 = self.実行する()
        呼び出し.assert_not_called()
        self.assertEqual(結果.要手動確認件数, 1)


class 一時的失敗の扱い(実行の土台):
    """状態を変えずに次回へ委ねることを検証する。"""

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-4
    def test_回数が加算されず台帳も残ること(self):
        台帳のパス = self.台帳を置く()
        with self.取得を差し替える(downloader.一時的失敗(理由="HTTP 503", ステータス=503)):
            結果 = self.実行する()
        self.assertEqual(結果.一時的失敗件数, 1)
        self.assertTrue(台帳のパス.exists())
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertEqual(読んだ状態.録画の状態("01ABCDEF").恒久的失敗の回数, 0)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-4
    def test_次の実行でリトライされること(self):
        self.台帳を置く()
        with self.取得を差し替える(
            downloader.一時的失敗(理由="HTTP 503", ステータス=503)
        ) as 呼び出し:
            self.実行する()
            self.実行する()
        self.assertEqual(呼び出し.call_count, 2)


class 発行要求の書き出し(実行の土台):
    """有効なURLがない録画について要求が作られることを検証する(T23・T24)。"""

    def setUp(self):
        super().setUp()
        self.台帳を置く(urls=[], issuedAt=...)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#ダウンロードurlの発行要求-1
    def test_録画1件につき1つの要求が作られること(self):
        """ファイル名が録画の識別子なので、台帳・URLと同じ規則で対応が取れる。"""
        self.実行する()
        要求たち = sorted(パス.name for パス in self.設定.要求フォルダ.iterdir())
        self.assertEqual(要求たち, ["01ABCDEF.json"])

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#ダウンロードurlの発行要求-3
    def test_要求に発行に必要な情報が含まれること(self):
        """要求だけで発行できるようにする。フロー②が台帳を読まなくて済む。"""
        self.実行する()
        中身 = json.loads(
            (self.設定.要求フォルダ / "01ABCDEF.json").read_text(encoding="utf-8")
        )
        self.assertEqual(中身["recordingId"], "01ABCDEF")
        self.assertTrue(中身["siteUrl"])
        self.assertTrue(中身["driveId"])
        self.assertTrue(中身["createdAt"])

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#ダウンロードurlの発行要求-3
    def test_要求にダウンロードurlが含まれないこと(self):
        """URLは実質ベアラトークンなので必要のない場所に置かない。"""
        self.実行する()
        中身 = json.loads(
            (self.設定.要求フォルダ / "01ABCDEF.json").read_text(encoding="utf-8")
        )
        self.assertNotIn("urls", 中身)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#ダウンロードurlの発行要求-2
    def test_すでに要求済みなら重複して要求しないこと(self):
        self.実行する()
        結果 = self.実行する()
        self.assertEqual(結果.発行要求件数, 0)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-7
    def test_要求を出すたびに進捗なしの回数が増えること(self):
        self.実行する()
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertEqual(読んだ状態.録画の状態("01ABCDEF").進捗なし発行要求の回数, 1)


class 発行されたurlの消費(実行の土台):
    """フロー②が書いたURLファイルで取得できることを検証する(T24)。

    これがフェーズ2の主経路。台帳にURLがない状態で発行されたURLを使う。
    """

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#トランスクリプトの列挙-1
    def test_要求の次のサイクルで取得できること(self):
        self.台帳を置く(urls=[], issuedAt=...)
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")) as 呼び出し:
            self.実行する()
        呼び出し.assert_not_called()

        self.urlファイルを置く(urls=["https://example.sharepoint.com/dl1"])

        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            結果 = self.実行する()
        self.assertEqual(結果.成功件数, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-7
    def test_保存が進んだら進捗なしの回数が0に戻ること(self):
        """回復した対象が打ち切られないようにする。"""
        self.台帳を置く(urls=[], issuedAt=...)
        self.実行する()
        self.urlファイルを置く(urls=["https://example.sharepoint.com/dl1"])
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            self.実行する()
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertEqual(読んだ状態.録画の状態("01ABCDEF").進捗なし発行要求の回数, 0)


class 進捗のない発行要求の打ち切り(実行の土台):
    """要求を繰り返しても保存が進まない録画を打ち切ることを検証する(T27)。

    恒久的失敗にならないまま要求と発行を無限に繰り返す経路があり、上限3回の
    打ち切りが届かない。実運用で最も多いのは「その会議で文字起こしが有効でなく
    トランスクリプトが永久に0件」のケース。
    """

    def setUp(self):
        super().setUp()
        self.台帳を置く(urls=[], issuedAt=...)

    def 上限まで要求させる(self):
        for _ in range(self.設定.進捗なし発行要求の上限):
            self.実行する()
            # フロー②が処理したことにして、次の要求を出せる状態に戻す
            (self.設定.要求フォルダ / "01ABCDEF.json").unlink()

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-7
    def test_上限に達したら要求を出さなくなること(self):
        self.上限まで要求させる()
        with self.assertLogs(level="ERROR"):
            結果 = self.実行する()
        self.assertEqual(結果.発行要求件数, 0)
        self.assertEqual(結果.要手動確認件数, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理結果の記録-5
    def test_トランスクリプト0件のラベルで記録されること(self):
        """実運用で最も多い原因。日常的に出る想定なので他と区別できるようにする。"""
        self.上限まで要求させる()
        with self.assertLogs(level="ERROR"):
            self.実行する()
        self.assertIn(
            "[トランスクリプト0件]", self.設定.記録ファイル.read_text(encoding="utf-8")
        )

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理結果の記録-3
    def test_打ち切りの記録が繰り返されないこと(self):
        self.上限まで要求させる()
        with self.assertLogs(level="ERROR"):
            self.実行する()
        self.実行する()
        書かれた内容 = self.設定.記録ファイル.read_text(encoding="utf-8")
        self.assertEqual(書かれた内容.count("[トランスクリプト0件]"), 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/design.md#台帳と要求のライフサイクル
    def test_打ち切っても台帳が残ること(self):
        """人が対処するまで保持する。削除すると取得できたはずのものを捨てる。"""
        self.上限まで要求させる()
        with self.assertLogs(level="ERROR"):
            self.実行する()
        self.assertTrue((self.設定.台帳フォルダ / "01ABCDEF.json").exists())


class 滞留した要求の退避(実行の土台):
    """長く未処理の要求を退避して対象を解放することを検証する(T25)。

    フロー②が解析できない要求は削除されない。放置するとその録画は
    「要求済み」扱いのまま永久に再要求されなくなる。
    """

    def setUp(self):
        super().setUp()
        self.しきい値超え = 基準時刻 + timedelta(minutes=self.設定.要求滞留しきい値分 + 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#ダウンロードurlの発行要求-5
    def test_しきい値を超えた要求が退避されること(self):
        self.台帳を置く(urls=[], issuedAt=...)
        self.実行する()
        結果 = self.実行する(現在時刻=self.しきい値超え)
        self.assertEqual(結果.要求の退避件数, 1)
        self.assertFalse((self.設定.要求フォルダ / "01ABCDEF.json").exists())
        self.assertTrue((self.設定.退避フォルダ / "01ABCDEF.json").exists())

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#ダウンロードurlの発行要求-5
    def test_しきい値内の要求は退避しないこと(self):
        """境界値。正常な処理中に退避すると重複要求が増える。"""
        self.台帳を置く(urls=[], issuedAt=...)
        self.実行する()
        結果 = self.実行する(現在時刻=基準時刻 + timedelta(minutes=1))
        self.assertEqual(結果.要求の退避件数, 0)
        self.assertTrue((self.設定.要求フォルダ / "01ABCDEF.json").exists())

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#ダウンロードurlの発行要求-5
    def test_退避後に再要求できること(self):
        """退避の目的は対象の解放。これができないと永久に止まる。"""
        self.台帳を置く(urls=[], issuedAt=...)
        self.実行する()
        self.実行する(現在時刻=self.しきい値超え)
        結果 = self.実行する(現在時刻=self.しきい値超え + timedelta(minutes=1))
        self.assertEqual(結果.発行要求件数, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理結果の記録-4
    def test_退避が記録に残ること(self):
        """フロー②が動いていない可能性に気づけるようにする。"""
        self.台帳を置く(urls=[], issuedAt=...)
        self.実行する()
        self.実行する(現在時刻=self.しきい値超え)
        self.assertIn("[長期滞留]", self.設定.記録ファイル.read_text(encoding="utf-8"))

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#ダウンロードurlの発行要求-5
    def test_解析できない要求も退避されること(self):
        """フロー②が解析できず削除しないため、これが残ると対象が解放されない。"""
        self.設定.要求フォルダ.mkdir(parents=True, exist_ok=True)
        パス = self.設定.要求フォルダ / "01BROKEN.json"
        パス.write_text("{壊れている", encoding="utf-8")
        # 解析できない要求の滞留はファイルのmtimeで判定される。実際の書き込み時刻の
        # ままではテストを実行する日によって結果が変わるため、基準時刻に固定する。
        os.utime(パス, (基準時刻.timestamp(), 基準時刻.timestamp()))
        結果 = self.実行する(現在時刻=基準時刻 + timedelta(days=1))
        self.assertEqual(結果.要求の退避件数, 1)


class 要手動確認の録画は要求しない(実行の土台):
    """恒久的失敗の上限に達した録画に要求を出さないことを検証する(T26)。"""

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-5
    def test_恒久的失敗の上限に達した録画は要求されないこと(self):
        self.台帳を置く(urls=[], issuedAt=...)
        読んだ状態 = state.状態()
        読んだ状態.録画の状態("01ABCDEF").恒久的失敗の回数 = 3
        state.保存する(読んだ状態, self.設定.状態ファイル)
        結果 = self.実行する()
        self.assertEqual(結果.発行要求件数, 0)
        self.assertFalse((self.設定.要求フォルダ / "01ABCDEF.json").exists())


class 待っても直らない失敗の記録(実行の土台):
    """ローカルの設定不足が記録ファイルに残ることを検証する。

    通常の一時的失敗は記録しない(次回に自然とリトライされるため)。しかし
    証明書の設定漏れのような「待っても直らない」失敗を記録しないと、
    利用者には「何も起きない」ことしか分からず原因に到達できない。
    実際に証明書の設定漏れで気づけなかったことがある(2026-08-19)。
    """

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理結果の記録-1
    def test_設定の問題が記録ファイルに残ること(self):
        self.台帳を置く()
        with self.取得を差し替える(
            downloader.一時的失敗(理由="接続できない: 証明書の検証に失敗", 設定の問題=True)
        ):
            with self.assertLogs(level="ERROR"):
                結果 = self.実行する()
        self.assertEqual(結果.一時的失敗件数, 1)
        self.assertIn("[設定の問題]", self.設定.記録ファイル.read_text(encoding="utf-8"))

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-3
    def test_設定の問題でも台帳とurlが残ること(self):
        """URLを使い潰さない。設定を直せばそのまま取得できるようにする。"""
        台帳のパス = self.台帳を置く()
        with self.取得を差し替える(
            downloader.一時的失敗(理由="証明書の検証に失敗", 設定の問題=True)
        ):
            with self.assertLogs(level="ERROR"):
                self.実行する()
        self.assertTrue(台帳のパス.exists())
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertEqual(読んだ状態.録画の状態("01ABCDEF").恒久的失敗の回数, 0)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理結果の記録-3
    def test_設定の問題が繰り返し追記されないこと(self):
        self.台帳を置く()
        with self.取得を差し替える(
            downloader.一時的失敗(理由="証明書の検証に失敗", 設定の問題=True)
        ):
            with self.assertLogs(level="ERROR"):
                self.実行する()
                self.実行する()
        書かれた内容 = self.設定.記録ファイル.read_text(encoding="utf-8")
        self.assertEqual(書かれた内容.count("[設定の問題]"), 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理結果の記録-3
    def test_通常の一時的失敗は記録されないこと(self):
        """一時的なネットワーク断で記録が埋まらないようにする。"""
        self.台帳を置く()
        with self.取得を差し替える(downloader.一時的失敗(理由="HTTP 503", ステータス=503)):
            self.実行する()
        self.assertFalse(self.設定.記録ファイル.exists())


class 不正な台帳の退避(実行の土台):
    """壊れた台帳が退避され、他の録画の処理が止まらないことを検証する。"""

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/design.md#台帳と要求のライフサイクル
    def test_不正な台帳が退避されて他は処理されること(self):
        (self.設定.台帳フォルダ / "01BROKEN.json").write_text("{壊れている", encoding="utf-8")
        self.台帳を置く()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            結果 = self.実行する()
        self.assertEqual(結果.退避件数, 1)
        self.assertEqual(結果.成功件数, 1)
        self.assertTrue((self.設定.退避フォルダ / "01BROKEN.json").exists())


class 読めなかった台帳の持ち越し(実行の土台):
    """読み取れなかった台帳が退避されず、次回に処理されることを検証する。

    実機で、中身が完全に正常な台帳がOneDriveの実体化待ちで読み取れず、
    「台帳が不正」として `invalid/` へ退避された(2026-08-19)。退避されると
    人手による終端になり、取得できたはずのトランスクリプトを黙って捨てる。
    """

    def 実体化に失敗させる(self, 対象の名前: str):
        """指定した名前のファイルだけ読み取りが失敗する状況を作る。"""
        本来の読み取り = Path.read_text

        def 読み取り(自身, *引数, **名前付き引数):
            if 自身.name == 対象の名前:
                raise OSError(errno.EDEADLK, "Resource deadlock avoided")
            return 本来の読み取り(自身, *引数, **名前付き引数)

        return mock.patch.object(Path, "read_text", 読み取り)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-10
    def test_読めなかった台帳が退避されないこと(self):
        台帳のパス = self.台帳を置く()
        with self.実体化に失敗させる("01ABCDEF.json"):
            with self.assertLogs(level="WARNING"):
                結果 = self.実行する()
        self.assertEqual(結果.退避件数, 0)
        self.assertEqual(結果.読めなかった件数, 1)
        self.assertTrue(台帳のパス.exists())
        self.assertFalse((self.設定.退避フォルダ / "01ABCDEF.json").exists())

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-10
    def test_読めなかった台帳が次回の実行で取得されること(self):
        """持ち越しの目的は、次サイクルで自動的に取得されること。"""
        self.台帳を置く()
        with self.実体化に失敗させる("01ABCDEF.json"):
            with self.assertLogs(level="WARNING"):
                self.実行する()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            結果 = self.実行する()
        self.assertEqual(結果.成功件数, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-9
    def test_1件が読めなくても他の録画は処理されること(self):
        self.台帳を置く("01UNREADABLE")
        self.台帳を置く("01ABCDEF")
        with self.実体化に失敗させる("01UNREADABLE.json"):
            with self.assertLogs(level="WARNING"):
                with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
                    結果 = self.実行する()
        self.assertEqual(結果.成功件数, 1)
        self.assertEqual(結果.読めなかった件数, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-11
    def test_読み取り失敗が続いた場合に記録されること(self):
        """権限異常などで永久に読めない台帳に気づく手段が他にない。"""
        self.台帳を置く()
        with self.実体化に失敗させる("01ABCDEF.json"):
            with self.assertLogs(level="WARNING"):
                for 回 in range(self.設定.読み取り失敗を記録するしきい値):
                    with self.subTest(回=回):
                        self.実行する()
        self.assertIn("[読み取り失敗]", self.設定.記録ファイル.read_text(encoding="utf-8"))

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-11
    def test_しきい値に達するまでは記録されないこと(self):
        """実体化待ちは正常運用で起こりうるため、1回目で記録すると記録が汚れる。"""
        self.台帳を置く()
        with self.実体化に失敗させる("01ABCDEF.json"):
            with self.assertLogs(level="WARNING"):
                self.実行する()
        self.assertFalse(self.設定.記録ファイル.exists())

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理結果の記録-3
    def test_読み取り失敗が繰り返し追記されないこと(self):
        self.台帳を置く()
        with self.実体化に失敗させる("01ABCDEF.json"):
            with self.assertLogs(level="WARNING"):
                for _ in range(self.設定.読み取り失敗を記録するしきい値 + 3):
                    self.実行する()
        書かれた内容 = self.設定.記録ファイル.read_text(encoding="utf-8")
        self.assertEqual(書かれた内容.count("[読み取り失敗]"), 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-11
    def test_一度読めれば連続回数が0に戻ること(self):
        """実体化待ちで1回失敗しただけの台帳が、いつか記録に出ることを防ぐ。"""
        self.台帳を置く()
        with self.実体化に失敗させる("01ABCDEF.json"):
            with self.assertLogs(level="WARNING"):
                self.実行する()
        with self.取得を差し替える(downloader.一時的失敗(理由="HTTP 503", ステータス=503)):
            self.実行する()
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertEqual(読んだ状態.録画の状態("01ABCDEF").読み取り失敗の回数, 0)


class 読めないurlファイルの持ち越し(実行の土台):
    """URLファイルが「存在するのに読めない」とき、要発行にせず持ち越すことを検証する。

    「無い」と扱って再発行を要求すると、フロー②がファイルを書き直し、同期直後の
    未実体化状態に戻って再び読めない、という収束しないループになる。実機で
    2026-08-27に発生し、約16時間停止した。
    """

    def url読み取りに失敗させる(self, 録画の識別子="01ABCDEF"):
        """URL置き場のファイルだけ読み取りが失敗する状況を作る。

        台帳とURLファイルは同名(録画の識別子.json)のため、親フォルダで区別する。
        """
        本来の読み取り = Path.read_text
        urlフォルダ = self.設定.urlフォルダ

        def 読み取り(自身, *引数, **名前付き引数):
            if 自身.parent == urlフォルダ and 自身.name == f"{録画の識別子}.json":
                raise OSError(errno.EDEADLK, "Resource deadlock avoided")
            return 本来の読み取り(自身, *引数, **名前付き引数)

        return mock.patch.object(Path, "read_text", 読み取り)

    def 読めないurlファイルの状況を作る(self) -> Path:
        """台帳はURLを持たず、URL置き場に読めないファイルがある状況(実機と同じ)。"""
        self.台帳を置く(urls=..., issuedAt=...)
        return self.urlファイルを置く()

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-12
    def test_発行要求が出ないこと(self):
        urlファイルのパス = self.読めないurlファイルの状況を作る()
        with self.url読み取りに失敗させる():
            with self.assertLogs(level="WARNING"):
                結果 = self.実行する()
        self.assertEqual(結果.発行要求件数, 0)
        self.assertEqual(list(self.設定.要求フォルダ.glob("*.json")), [])
        self.assertTrue(urlファイルのパス.exists())

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-12
    def test_次回の実行で読めれば消費されること(self):
        """持ち越しの目的は、実体化された次サイクルで自動的に取得されること。"""
        self.読めないurlファイルの状況を作る()
        with self.url読み取りに失敗させる():
            with self.assertLogs(level="WARNING"):
                self.実行する()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            結果 = self.実行する()
        self.assertEqual(結果.成功件数, 2)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-9
    def test_1件が読めなくても他の録画は処理されること(self):
        self.読めないurlファイルの状況を作る()
        self.台帳を置く("01OTHER")
        with self.url読み取りに失敗させる():
            with self.assertLogs(level="WARNING"):
                with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
                    結果 = self.実行する()
        self.assertEqual(結果.成功件数, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-13
    def test_読み取り失敗が続いた場合に記録されること(self):
        """発行要求を止めるため、記録しなければ気づく手段がなくなる。"""
        self.読めないurlファイルの状況を作る()
        with self.url読み取りに失敗させる():
            with self.assertLogs(level="WARNING"):
                for 回 in range(self.設定.読み取り失敗を記録するしきい値):
                    with self.subTest(回=回):
                        self.実行する()
        self.assertIn(
            "[URL読み取り失敗]", self.設定.記録ファイル.read_text(encoding="utf-8")
        )

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-13
    def test_しきい値に達するまでは記録されないこと(self):
        self.読めないurlファイルの状況を作る()
        with self.url読み取りに失敗させる():
            with self.assertLogs(level="WARNING"):
                self.実行する()
        self.assertFalse(self.設定.記録ファイル.exists())

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理結果の記録-3
    def test_読み取り失敗が繰り返し追記されないこと(self):
        self.読めないurlファイルの状況を作る()
        with self.url読み取りに失敗させる():
            with self.assertLogs(level="WARNING"):
                for _ in range(self.設定.読み取り失敗を記録するしきい値 + 3):
                    self.実行する()
        書かれた内容 = self.設定.記録ファイル.read_text(encoding="utf-8")
        self.assertEqual(書かれた内容.count("[URL読み取り失敗]"), 1)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-13
    def test_一度読めれば連続回数が0に戻ること(self):
        self.読めないurlファイルの状況を作る()
        with self.url読み取りに失敗させる():
            with self.assertLogs(level="WARNING"):
                self.実行する()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            self.実行する()
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertEqual(読んだ状態.録画の状態("01ABCDEF").url読み取り失敗の回数, 0)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/design.md#ログ
    def test_未実体化かどうかがログに含まれること(self):
        """原因の切り分け(実体化待ちか、権限異常などか)をログ1行で終えるため。"""
        self.読めないurlファイルの状況を作る()
        with self.url読み取りに失敗させる():
            with self.assertLogs(level="WARNING") as ログ:
                self.実行する()
        self.assertTrue(any("未実体化=" in 行 for 行 in ログ.output))


class 起動時の実体化許可(実行の土台):
    """main()が処理に入る前に実体化の許可を設定することを検証する。"""

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#実行環境-4
    def test_mainが実体化の許可を設定してから実行すること(self):
        with mock.patch.object(config, "load", return_value=self.設定):
            with mock.patch.object(
                fetch_transcripts.materialize, "実体化を許可する"
            ) as 許可:
                fetch_transcripts.main()
        許可.assert_called_once()


class 全体を中断する条件(実行の土台):
    """台帳置き場が無い場合に中断することを検証する。

    「台帳が0件」と同じ扱いにすると、同期が外れているのに
    「今日は会議がなかった」と誤認して静かに止まる。
    """

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/design.md#エラーハンドリング
    def test_台帳置き場が無い場合に中断すること(self):
        import shutil

        shutil.rmtree(self.設定.台帳フォルダ)
        with self.assertLogs(level="ERROR"):
            結果 = self.実行する()
        self.assertTrue(結果.中断した)
        self.assertEqual(結果.成功件数, 0)


class 処理の順序と上限(実行の土台):
    """新しいURLから処理し、上限件数で打ち切ることを検証する。"""

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理の順序と上限-1
    def test_発行時刻の新しい順に処理されること(self):
        # 別の録画は会議名か録画作成時刻が異なる(同じだと出力ファイル名が衝突する)。
        self.台帳を置く(
            "01OLD", issuedAt=発行時刻(20), recordingCreatedAt="2026-08-19T09:00:00.000Z"
        )
        self.台帳を置く(
            "01NEW", issuedAt=発行時刻(1), recordingCreatedAt="2026-08-19T10:30:00.000Z"
        )
        処理した順 = []

        def 記録して成功(url, **_):
            処理した順.append(url)
            return downloader.成功(本文=b"WEBVTT\n")

        with mock.patch.object(downloader, "取得する", side_effect=記録して成功):
            self.実行する()
        self.assertEqual(len(処理した順), 2)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#処理の順序と上限-2
    def test_上限件数に達した場合に残りが次回へ委ねられること(self):
        for 連番 in range(3):
            self.台帳を置く(
                f"01ID{連番}",
                issuedAt=発行時刻(連番),
                recordingCreatedAt=f"2026-08-19T1{連番}:00:00.000Z",
            )
        object.__setattr__(self.設定, "処理上限件数", 2)
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")) as 呼び出し:
            self.実行する()
        self.assertEqual(呼び出し.call_count, 2)


class 出力ファイル名が別の録画と衝突する場合(実行の土台):
    """同名ファイルで取得済み扱いにするとき、警告を残すことを検証する。

    出力ファイル名は会議名と時刻(分まで)と連番だけで決まるため、同名・同分の
    別録画では一致しうる。そのとき黙って飛ばすと、その録画のトランスクリプトを
    静かに取り逃す。名前を変えるより、気づけるようにする方を選んだ。
    """

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#未取得の判定バッチ-2
    def test_取得済み記録に無い同名ファイルがある場合に警告が残ること(self):
        self.台帳を置く("01FIRST")
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            self.実行する()

        # 会議名も録画作成時刻も同じ別の録画。出力ファイル名が完全に一致する。
        self.台帳を置く("01SECOND")
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")) as 呼び出し:
            with self.assertLogs(level="WARNING") as ログ:
                self.実行する()
        呼び出し.assert_not_called()
        self.assertIn("名前衝突の可能性", "\n".join(ログ.output))


class 想定外の例外(実行の土台):
    """1件の想定外の失敗で全体が落ちないことを検証する。"""

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#エラー時の挙動-9
    def test_想定外の例外でも全体が異常終了しないこと(self):
        self.台帳を置く()
        with mock.patch.object(downloader, "取得する", side_effect=ValueError("想定外")):
            with self.assertLogs(level="ERROR"):
                結果 = self.実行する()
        self.assertFalse(結果.中断した)


class 観測用のログ(実行の土台):
    """検証項目を実機で観測するためのログが出ることを検証する。

    事前実測をしない方針のため、これらのログが揃っていることが実装の完了条件。
    """

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/design.md#ログ
    def test_urlの出所と発行からの経過時間が記録されること(self):
        self.台帳を置く()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            with self.assertLogs(level="INFO") as ログ:
                self.実行する()
        出力 = "\n".join(ログ.output)
        self.assertIn("URLの鮮度", 出力)
        self.assertIn("出所=台帳", 出力)
        self.assertIn("発行からの経過=", 出力)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/design.md#ログ
    def test_既知件数とurl数が記録されること(self):
        self.台帳を置く()
        self.urlファイルを置く()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            with self.assertLogs(level="DEBUG") as ログ:
                self.実行する()
        出力 = "\n".join(ログ.output)
        self.assertIn("既知件数=2", 出力)
        self.assertIn("URL数=2", 出力)

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/design.md#セキュリティ
    def test_ログにurlが含まれないこと(self):
        self.台帳を置く()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            with self.assertLogs(level="DEBUG") as ログ:
                self.実行する()
        self.assertNotIn("://", "\n".join(ログ.output))


class 監視と取得の組み込み(実行の土台):
    """同期停滞の監視がバッチの1サイクルに組み込まれ、取得と相互に道連れに
    ならないことを検証する。

    監視の失敗で取得が止まると本来の仕事(トランスクリプト収集)が失われ、
    取得の失敗で監視が止まると異常に気づく手段が失われる。
    """

    def _1サイクル(self, 現在時刻=None) -> int:
        return fetch_transcripts.監視と取得の1サイクル(
            self.設定, 現在時刻=現在時刻 or 基準時刻
        )

    # 仕様: apps/teams-transcript-fetcher/specs/sync-stall-recovery/design.md#エラーハンドリング
    def test_停滞判定が例外でも取得サイクルが実行されること(self):
        self.台帳を置く()
        with mock.patch.object(
            sync_monitor, "停滞を判定する", side_effect=RuntimeError("監視の故障")
        ):
            with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
                終了コード = self._1サイクル()
        self.assertEqual(終了コード, 0)
        self.assertEqual(len(list(self.設定.出力フォルダ.glob("*.vtt"))), 1)

    # 仕様: apps/teams-transcript-fetcher/specs/sync-stall-recovery/design.md#エラーハンドリング
    def test_取得サイクルが例外でも通知の評価まで到達すること(self):
        with mock.patch.object(
            fetch_transcripts, "実行する", side_effect=RuntimeError("取得の故障")
        ):
            with mock.patch.object(sync_monitor, "通知を評価する") as 評価:
                終了コード = self._1サイクル()
        self.assertEqual(終了コード, 1)
        評価.assert_called_once()

    # 仕様: apps/teams-transcript-fetcher/specs/sync-stall-recovery/design.md#失敗警告の連続の検知バッチ取得サイクルの後
    def test_取得サイクルの想定外の例外で異常終了の連続回数が増えること(self):
        with mock.patch.object(
            fetch_transcripts, "実行する", side_effect=RuntimeError("取得の故障")
        ):
            self._1サイクル()
        記録 = sync_monitor.読み込む(self.設定.監視記録ファイル)
        self.assertEqual(記録.異常終了の連続回数, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/sync-stall-recovery/design.md#失敗警告の連続の検知バッチ取得サイクルの後
    def test_台帳置き場にアクセスできない中断でも異常終了の連続回数が増えること(self):
        import shutil

        shutil.rmtree(self.作業フォルダ)
        self._1サイクル()
        記録 = sync_monitor.読み込む(self.設定.監視記録ファイル)
        self.assertEqual(記録.異常終了の連続回数, 1)

    # 仕様: apps/teams-transcript-fetcher/specs/sync-stall-recovery/design.md#失敗警告の連続の検知バッチ取得サイクルの後
    def test_正常に終えると異常終了の連続回数が0に戻ること(self):
        sync_monitor.保存する(
            sync_monitor.監視記録(異常終了の連続回数=2),
            self.設定.監視記録ファイル,
            基準時刻,
        )
        self._1サイクル()
        記録 = sync_monitor.読み込む(self.設定.監視記録ファイル)
        self.assertEqual(記録.異常終了の連続回数, 0)

    # 仕様: apps/teams-transcript-fetcher/specs/sync-stall-recovery/design.md#同期停滞の判定バッチ毎サイクルの冒頭
    def test_サイクルの最後に前回実行時刻が監視記録へ保存されること(self):
        self._1サイクル()
        記録 = sync_monitor.読み込む(self.設定.監視記録ファイル)
        self.assertEqual(記録.前回実行時刻, 基準時刻)

    # 仕様: apps/teams-transcript-fetcher/specs/sync-stall-recovery/design.md#監視通知の書き出しバッチサイクルの最後
    def test_保留中の再起動通知が書き出しに成功すると監視記録から消えること(self):
        """通知を評価する→保存するの順序が入れ替わると、書き出しに成功しても
        保留中のまま保存され続けてしまう(実機で発生した不具合の回帰)。"""
        保留中 = sync_monitor.通知事象(
            種別=sync_monitor.事象_同期停滞, キー=sync_monitor.事象_同期停滞,
            検知時刻=基準時刻 - timedelta(minutes=10),
            要点="ハートビートの鮮度=47分 / OneDriveを再起動(通常終了・直近24時間で1回目)",
            即時=True,
        )
        sync_monitor.保存する(
            sync_monitor.監視記録(
                前回実行時刻=基準時刻 - timedelta(minutes=5),
                停滞イベント=sync_monitor.停滞イベント(
                    開始時刻=基準時刻 - timedelta(minutes=20),
                    再起動時刻=基準時刻 - timedelta(minutes=10),
                ),
                保留中の再起動通知=保留中,
            ),
            self.設定.監視記録ファイル,
            基準時刻 - timedelta(minutes=5),
        )
        with mock.patch.object(
            sync_monitor, "停滞を判定する", return_value=[保留中]
        ):
            self._1サイクル()
        通知たち = list(self.設定.監視通知フォルダ.glob("*同期停滞*.md"))
        self.assertEqual(len(通知たち), 1)
        記録 = sync_monitor.読み込む(self.設定.監視記録ファイル)
        self.assertIsNone(記録.保留中の再起動通知)

    # 仕様: apps/teams-transcript-fetcher/specs/sync-stall-recovery/requirements.md#失敗警告の連続の通知-1
    def test_要手動確認の録画が監視通知として書き出されること(self):
        """既存カウンタ(恒久的失敗)の検知から通知ファイルの書き出しまで通しで確認する。"""
        self.台帳を置く()
        # 恒久的失敗が上限に達した状態を事前に作っておく。
        読んだ状態 = state.状態()
        読んだ状態.録画の状態("01ABCDEF").恒久的失敗の回数 = 3
        state.保存する(読んだ状態, self.設定.状態ファイル)
        self._1サイクル()
        通知たち = list(self.設定.監視通知フォルダ.glob("*.md"))
        self.assertEqual(len(通知たち), 1)
        本文 = 通知たち[0].read_text(encoding="utf-8")
        self.assertIn("ダウンロード失敗の連続", 本文)
        self.assertIn("定例会議", 本文)


if __name__ == "__main__":
    unittest.main()


class 出どころの受け渡し(実行の土台):
    """VTTと一緒に、録画元サイトを記した出どころファイルが置かれることを検証する。"""

    def _出どころファイル(self):
        return sorted(self.設定.出力フォルダ.glob("*.source.json"))

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#トランスクリプトの取得と保存-6
    def test_vttの隣に台帳のサイトと由来が書かれること(self):
        self.台帳を置く()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            self.実行する()
        vtt = sorted(self.設定.出力フォルダ.glob("*.vtt"))
        出どころ = self._出どころファイル()
        self.assertEqual(len(vtt), 1)
        self.assertEqual([p.name for p in 出どころ], [vtt[0].name + ".source.json"])
        self.assertEqual(
            json.loads(出どころ[0].read_text(encoding="utf-8")),
            {"siteUrl": "https://example.sharepoint.com/sites/Team", "source": "channel"},
        )

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#トランスクリプトの取得と保存-6
    def test_vttより先に出どころファイルが書かれること(self):
        """下流はVTTの追加で即時起動するため、その時点で出どころが読めている必要がある。

        否定確認: 出どころの書き出しをVTTの書き出しの後ろへ移すと、このテストを含む
        3件が失敗することを確認済み。
        """
        self.台帳を置く()
        順番 = []
        本来の出どころ = fetch_transcripts.writer.出どころを書き出す
        本来の書き出し = fetch_transcripts.writer.書き出す

        def 出どころを記録(*引数, **名前付き):
            順番.append("出どころ")
            return 本来の出どころ(*引数, **名前付き)

        def vttを記録(*引数, **名前付き):
            順番.append("vtt")
            return 本来の書き出し(*引数, **名前付き)

        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")), mock.patch.object(
            fetch_transcripts.writer, "出どころを書き出す", 出どころを記録
        ), mock.patch.object(fetch_transcripts.writer, "書き出す", vttを記録):
            self.実行する()
        self.assertEqual(順番, ["出どころ", "vtt"])

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#トランスクリプトの取得と保存-7
    def test_出どころの書き出しに失敗してもvttは保存されること(self):
        self.台帳を置く()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")), mock.patch.object(
            fetch_transcripts.writer, "出どころを書き出す", side_effect=OSError("書けない")
        ), self.assertLogs(level="WARNING") as ログ:
            結果 = self.実行する()
        self.assertEqual(結果.成功件数, 1)
        self.assertEqual(len(list(self.設定.出力フォルダ.glob("*.vtt"))), 1)
        self.assertIn("出どころファイルの書き出しに失敗", "".join(ログ.output))

    # 仕様: apps/teams-transcript-fetcher/specs/transcript-auto-fetch/requirements.md#トランスクリプトの取得と保存-8
    def test_同名のvttがありスキップする場合は出どころを書かないこと(self):
        self.台帳を置く()
        # 1回目の実行で保存させ、取得済みの記録と出どころだけを消して同名のVTTが
        # 残った状態を作る(記録の消失と同じ状況)。
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")):
            self.実行する()
        vtt = sorted(self.設定.出力フォルダ.glob("*.vtt"))[0]
        for p in self._出どころファイル():
            p.unlink()
        self.設定.状態ファイル.unlink()
        self.台帳を置く()
        with self.取得を差し替える(downloader.成功(本文=b"WEBVTT\n")), self.assertLogs(level="WARNING"):
            self.実行する()
        self.assertTrue(vtt.exists())
        self.assertEqual(self._出どころファイル(), [])
