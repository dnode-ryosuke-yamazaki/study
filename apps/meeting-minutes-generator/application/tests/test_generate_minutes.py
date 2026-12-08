"""未処理VTTの検知(タスク3)とバッチ本体の結合(タスク7)のテスト。"""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import json

import claude_runner
import config
import writer
import generate_minutes
import meeting_profile
import state

通常の性質 = meeting_profile.見極める("定例会議.vtt", "WEBVTT", ("デイリー",))
デイリーの性質 = meeting_profile.見極める("デイリーMTG.vtt", "WEBVTT", ("デイリー",))


def _議事録(性質=通常の性質) -> str:
    return "\n".join(f"## {見出し}\n\n- なし\n" for 見出し in 性質.必須見出し)


整った議事録 = _議事録()


class バッチのテスト基盤(unittest.TestCase):
    """一時フォルダを作業フォルダ・状態フォルダに差し替える共通のsetUp。

    実物のOneDrive同期フォルダに触れるとPower Automateフローが検知して
    誤投稿につながるため、テストは必ず差し替えて動かす。
    """

    def setUp(self):
        self.一時ディレクトリ = tempfile.TemporaryDirectory()
        self.addCleanup(self.一時ディレクトリ.cleanup)
        ルート = Path(self.一時ディレクトリ.name)
        # PJプロファイルも一時フォルダへ差し替える。実物を読むと実在の案件チャネルへの
        # 振り分けがテストに混ざる。
        self.設定 = config.load(
            作業フォルダ=ルート / "auto",
            状態フォルダ=ルート / "app-support",
            pjプロファイル=ルート / "project-profiles.json",
        )
        self.設定.入力フォルダ.mkdir(parents=True)

    def vttを置く(self, 名前: str, 中身: str = "WEBVTT\n<v 山田>おはようございます") -> Path:
        パス = self.設定.入力フォルダ / 名前
        パス.write_text(中身, encoding="utf-8")
        return パス

    def 空の状態を保存する(self) -> None:
        state.保存する(state.状態(), self.設定.状態ファイル)


class 未処理VTTの検知(バッチのテスト基盤):
    """入力フォルダと状態の突き合わせで、処理すべきVTTだけが選ばれることを検証する。"""

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#新規トランスクリプトの検知-1
    def test_状態に記録のないVTTが未処理として選ばれること(self):
        self.vttを置く("会議A.vtt")
        一覧 = generate_minutes.未処理のvtt一覧(self.設定.入力フォルダ, state.状態())
        self.assertEqual([p.name for p in 一覧], ["会議A.vtt"])

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#新規トランスクリプトの検知-2
    def test_処理済みと対象外のVTTが選ばれないこと(self):
        self.vttを置く("処理済み.vtt")
        self.vttを置く("対象外.vtt")
        self.vttを置く("未処理.vtt")
        状態 = state.状態()
        状態.処理済みにする("処理済み.vtt", datetime.now(timezone.utc))
        状態.対象外にする("対象外.vtt", datetime.now(timezone.utc))
        一覧 = generate_minutes.未処理のvtt一覧(self.設定.入力フォルダ, 状態)
        self.assertEqual([p.name for p in 一覧], ["未処理.vtt"])

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#定期実行と未処理vttの検知
    def test_vtt以外の拡張子のファイルが対象にならないこと(self):
        (self.設定.入力フォルダ / "メモ.txt").write_text("対象外", encoding="utf-8")
        一覧 = generate_minutes.未処理のvtt一覧(self.設定.入力フォルダ, state.状態())
        self.assertEqual(一覧, [])


class 初回実行(バッチのテスト基盤):
    """導入時に溜まっている過去分VTTを議事録化しない(遡及処理はスコープ外)ことを
    検証する。初回に全件生成すると過去会議の議事録が一斉にTeamsへ投稿されてしまう。
    """

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#新規トランスクリプトの検知-3
    def test_状態ファイルが無い初回は既存VTTを処理済み登録だけして生成しないこと(self):
        self.vttを置く("過去の会議.vtt")
        with mock.patch("generate_minutes.claude_runner.生成する") as 生成モック:
            with self.assertLogs(level="INFO"):
                結果 = generate_minutes.実行する(self.設定)
        生成モック.assert_not_called()
        self.assertTrue(結果.初回初期化した)
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertTrue(読んだ状態.処理済みか("過去の会議.vtt"))


class 生成から投稿までの通し(バッチのテスト基盤):
    """成功パスで、議事録の保存 → 処理済み記録 → 投稿用ファイルの書き出しが
    この順で揃うことを検証する。
    """

    def setUp(self):
        super().setUp()
        self.空の状態を保存する()

    def _成功する生成(self):
        return mock.patch(
            "generate_minutes.claude_runner.生成する",
            return_value=claude_runner.生成の結果(成功=True, 本文=整った議事録),
        )

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#議事録のローカル控え
    def test_成功すると同期フォルダの外の控えにも同じ内容が書かれること(self):
        self.vttを置く("会議A.vtt")
        with self._成功する生成(), self.assertLogs(level="INFO"):
            generate_minutes.実行する(self.設定)
        控え = self.設定.控えフォルダ / "会議A.md"
        self.assertTrue(控え.is_file())
        self.assertEqual(
            控え.read_text(encoding="utf-8"),
            (self.設定.議事録フォルダ / "会議A.md").read_text(encoding="utf-8"),
        )
        self.assertNotIn("CloudStorage", str(self.設定.控えフォルダ))

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#控えのバックフィル
    def test_控えに無い議事録が実行の最初にバックフィルされること(self):
        self.設定.議事録フォルダ.mkdir(parents=True, exist_ok=True)
        (self.設定.議事録フォルダ / "過去の会議__01.md").write_text("過去の本文", encoding="utf-8")
        with self.assertLogs(level="INFO"):
            結果 = generate_minutes.実行する(self.設定)
        self.assertEqual(結果.控えを写した件数, 1)
        self.assertEqual(
            (self.設定.控えフォルダ / "過去の会議__01.md").read_text(encoding="utf-8"),
            "過去の本文",
        )

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#議事録のローカル控え
    def test_控えの書き出しに失敗しても議事録は保存され処理済みになること(self):
        self.vttを置く("会議A.vtt")
        本来の保存 = writer.議事録を保存する

        def 控えだけ失敗する(本文, vtt名, 議事録フォルダ, 控えフォルダ=None):
            # 控えを書かずに保存し、控えの失敗として返す(許可が無くて書けない状況)
            return writer.保存の結果(
                保存先=本来の保存(本文, vtt名, 議事録フォルダ).保存先,
                控えの失敗="operation not permitted",
            )

        with self._成功する生成(), mock.patch(
            "generate_minutes.writer.議事録を保存する", 控えだけ失敗する
        ), self.assertLogs(level="WARNING") as ログ:
            結果 = generate_minutes.実行する(self.設定)
        self.assertEqual(結果.成功件数, 1)
        self.assertEqual(結果.控え失敗件数, 1)
        self.assertIn("控えの書き出し失敗", "".join(ログ.output))
        self.assertTrue(state.読み込む(self.設定.状態ファイル).処理済みか("会議A.vtt"))
        self.assertFalse((self.設定.控えフォルダ / "会議A.md").exists())

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#議事録の保存
    def test_成功すると議事録が保存され処理済みになり投稿用ファイルが書き出されること(self):
        self.vttを置く("会議A.vtt")
        with self._成功する生成(), self.assertLogs(level="INFO"):
            結果 = generate_minutes.実行する(self.設定)
        self.assertEqual(結果.成功件数, 1)
        self.assertTrue((self.設定.議事録フォルダ / "会議A.md").exists())
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertTrue(読んだ状態.処理済みか("会議A.vtt"))
        投稿ファイル = list(self.設定.投稿フォルダ.glob("minutes-*.txt"))
        self.assertEqual(len(投稿ファイル), 1)
        self.assertIn("全文", 投稿ファイル[0].read_text(encoding="utf-8"))

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#定期実行と未処理vttの検知
    def test_定期実行の入口が取得したロックを処理に渡すこと(self):
        """`実行する`へのロックの受け渡しが抜けると、時刻が更新されず今回直した
        バグが黙って戻る。入口を通した配線をここで固定する。

        設定とログの初期化を差し替えるのは、入口が本来は実物のOneDriveフォルダと
        実物の状態ファイルを見に行くため。差し替えないとテストが実環境を触る。
        """
        self.vttを置く("会議A.vtt")
        with self._成功する生成(), mock.patch(
            "generate_minutes.config.load", return_value=self.設定
        ), mock.patch("generate_minutes.ログを設定する"), mock.patch.object(
            state.ロック, "時刻を更新する"
        ) as 更新のモック:
            終了コード = generate_minutes.main()
        self.assertEqual(終了コード, 0)
        self.assertEqual(更新のモック.call_count, 1)
        self.assertTrue((self.設定.議事録フォルダ / "会議A.md").exists())

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#定期実行と未処理vttの検知
    def test_1件処理するごとにロックの時刻が更新されること(self):
        """処理に時間がかかっても、動作中のロックが古いと誤判定されないようにする。"""
        self.vttを置く("会議A.vtt")
        self.vttを置く("会議B.vtt")
        ロックのモック = mock.Mock()
        with self._成功する生成(), self.assertLogs(level="INFO"):
            generate_minutes.実行する(self.設定, ロック=ロックのモック)
        self.assertEqual(ロックのモック.時刻を更新する.call_count, 2)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#生成手段claude--pの制約への対処-2
    def test_ログにトランスクリプトと議事録の本文が出ないこと(self):
        self.vttを置く("会議A.vtt", 中身="WEBVTT\n<v 山田>ひみつの発言です")
        with self._成功する生成(), self.assertLogs(level="INFO") as ログ:
            generate_minutes.実行する(self.設定)
        全ログ = "\n".join(ログ.output)
        self.assertNotIn("ひみつの発言です", 全ログ)
        self.assertNotIn("なし", 全ログ)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#投稿用ファイルの書き出し
    def test_投稿用ファイルの書き出しに失敗しても処理済みのままになること(self):
        """議事録の二重生成(と再投稿)の防止を投稿の確実さより優先する。"""
        self.vttを置く("会議A.vtt")
        with self._成功する生成(), mock.patch(
            "generate_minutes.writer.投稿用に書き出す", side_effect=OSError("書けない")
        ), self.assertLogs(level="WARNING"):
            結果 = generate_minutes.実行する(self.設定)
        self.assertEqual(結果.投稿失敗件数, 1)
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertTrue(読んだ状態.処理済みか("会議A.vtt"))


class 会議種別ごとの通し(バッチのテスト基盤):
    """会議の性質の判定結果が、構成指示・検証・投稿する見出しの3箇所へ
    同じ内容で渡ることを検証する。
    """

    def setUp(self):
        super().setUp()
        self.空の状態を保存する()

    def _生成モック(self, 本文: str):
        return mock.patch(
            "generate_minutes.claude_runner.生成する",
            return_value=claude_runner.生成の結果(成功=True, 本文=本文),
        )

    def _投稿の中身(self) -> str:
        投稿ファイル = list(self.設定.投稿フォルダ.glob("minutes-*.txt"))
        self.assertEqual(len(投稿ファイル), 1)
        return 投稿ファイル[0].read_text(encoding="utf-8")

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#会議種別による構成の切り替え-1
    def test_デイリー系のVTTではデイリー系の性質が生成に渡ること(self):
        self.vttを置く("[AI FaaS] デイリーMTG-20260727.vtt")
        with self._生成モック(_議事録(デイリーの性質)) as 生成モック, self.assertLogs(
            level="INFO"
        ):
            generate_minutes.実行する(self.設定)
        性質 = 生成モック.call_args.kwargs["性質"]
        self.assertTrue(性質.デイリー系)
        self.assertIn("進捗", 性質.必須見出し)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-1
    def test_デイリー系では投稿に進捗が含まれること(self):
        self.vttを置く("デイリーMTG.vtt")
        with self._生成モック(_議事録(デイリーの性質)), self.assertLogs(level="INFO"):
            generate_minutes.実行する(self.設定)
        self.assertIn("<h3>進捗</h3>", self._投稿の中身())

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#会議種別による構成の切り替え-4
    def test_通常の会議では投稿に進捗が含まれないこと(self):
        self.vttを置く("定例会議.vtt")
        with self._生成モック(整った議事録), self.assertLogs(level="INFO"):
            generate_minutes.実行する(self.設定)
        self.assertNotIn("進捗", self._投稿の中身())

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-2
    def test_投稿に議事録全文へのリンクが入ること(self):
        self.vttを置く("定例会議.vtt")
        with self._生成モック(整った議事録), self.assertLogs(level="INFO"):
            generate_minutes.実行する(self.設定)
        中身 = self._投稿の中身()
        self.assertIn('<a href="', 中身)
        self.assertIn("onedrive.aspx", 中身)
        self.assertIn(">定例会議.md</a>", 中身)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#ログ
    def test_ログに会議種別と実尺が残ること(self):
        self.vttを置く(
            "デイリーMTG.vtt",
            中身="WEBVTT\n\n00:00:00.000 --> 00:28:13.000\n<v 山田>おはようございます\n",
        )
        with self._生成モック(_議事録(デイリーの性質)), self.assertLogs(level="INFO") as ログ:
            generate_minutes.実行する(self.設定)
        全ログ = "\n".join(ログ.output)
        self.assertIn("デイリー系", 全ログ)
        self.assertIn("28", 全ログ)


class 失敗時の挙動(バッチのテスト基盤):
    """生成失敗・読み取り失敗・状態破損のそれぞれで、仕様どおりの側に倒れることを
    検証する。
    """

    def setUp(self):
        super().setUp()
        self.空の状態を保存する()

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#議事録の生成-4
    def test_生成に失敗すると再試行回数が増え処理済みにならないこと(self):
        self.vttを置く("会議A.vtt")
        失敗 = claude_runner.生成の結果(成功=False, 失敗の分類="検証NG")
        with mock.patch(
            "generate_minutes.claude_runner.生成する", return_value=失敗
        ), self.assertLogs(level="WARNING"):
            結果 = generate_minutes.実行する(self.設定)
        self.assertEqual(結果.生成失敗件数, 1)
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertFalse(読んだ状態.処理済みか("会議A.vtt"))
        self.assertEqual(読んだ状態.再試行回数("会議A.vtt"), 1)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#議事録の生成-5
    def test_再試行が上限に達すると対象外になること(self):
        self.vttを置く("会議A.vtt")
        状態 = state.状態()
        状態.生成失敗を記録する("会議A.vtt")
        状態.生成失敗を記録する("会議A.vtt")
        state.保存する(状態, self.設定.状態ファイル)
        失敗 = claude_runner.生成の結果(成功=False, 失敗の分類="タイムアウト")
        with mock.patch(
            "generate_minutes.claude_runner.生成する", return_value=失敗
        ), self.assertLogs(level="WARNING"):
            結果 = generate_minutes.実行する(self.設定)
        self.assertEqual(結果.対象外化件数, 1)
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertTrue(読んだ状態.対象外か("会議A.vtt"))

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#新規トランスクリプトの検知-4
    def test_読み取り失敗は状態を変えず次回に持ち越されること(self):
        """OneDrive同期の実体化待ちは一時的なもの。生成失敗と区別し、
        再試行回数を消費しない。
        """
        self.vttを置く("会議A.vtt")
        with mock.patch(
            "generate_minutes.vttを読む", side_effect=OSError("実体化待ち")
        ), self.assertLogs(level="INFO"):
            結果 = generate_minutes.実行する(self.設定)
        self.assertEqual(結果.読めなかった件数, 1)
        読んだ状態 = state.読み込む(self.設定.状態ファイル)
        self.assertFalse(読んだ状態.処理済みか("会議A.vtt"))
        self.assertEqual(読んだ状態.再試行回数("会議A.vtt"), 0)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#エラーハンドリング
    def test_1件の失敗が他のVTTの処理に影響しないこと(self):
        self.vttを置く("失敗する.vtt")
        self.vttを置く("成功する.vtt")

        def 生成(トランスクリプト, vtt名, *, タイムアウト秒, 性質):
            if vtt名 == "失敗する.vtt":
                return claude_runner.生成の結果(成功=False, 失敗の分類="検証NG")
            return claude_runner.生成の結果(成功=True, 本文=整った議事録)

        with mock.patch(
            "generate_minutes.claude_runner.生成する", side_effect=生成
        ), self.assertLogs(level="INFO"):
            結果 = generate_minutes.実行する(self.設定)
        self.assertEqual(結果.成功件数, 1)
        self.assertEqual(結果.生成失敗件数, 1)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#エラーハンドリング
    def test_状態ファイルの一時的な読み取り失敗は破損と区別され次回に持ち越されること(self):
        self.vttを置く("会議A.vtt")
        with mock.patch(
            "generate_minutes.state.読み込む",
            side_effect=state.状態を読めなかった("実体化待ち"),
        ), mock.patch("generate_minutes.claude_runner.生成する") as 生成モック:
            with self.assertLogs(level="INFO") as ログ:
                結果 = generate_minutes.実行する(self.設定)
        self.assertTrue(結果.中断した)
        生成モック.assert_not_called()
        # 破損時のERRORではなくINFOで、手動復旧へ誘導しないこと
        self.assertFalse(any(行.startswith("ERROR") for 行 in ログ.output))

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#エラーハンドリング
    def test_状態ファイルが壊れている場合は初期化せず中断すること(self):
        self.設定.状態ファイル.parent.mkdir(parents=True, exist_ok=True)
        self.設定.状態ファイル.write_text("{壊れている", encoding="utf-8")
        self.vttを置く("会議A.vtt")
        with mock.patch("generate_minutes.claude_runner.生成する") as 生成モック:
            with self.assertLogs(level="ERROR"):
                結果 = generate_minutes.実行する(self.設定)
        self.assertTrue(結果.中断した)
        生成モック.assert_not_called()
        # 壊れた状態ファイルが上書き・初期化されていないこと
        self.assertEqual(
            self.設定.状態ファイル.read_text(encoding="utf-8"), "{壊れている"
        )


if __name__ == "__main__":
    unittest.main()


class 投稿先の振り分けの通し(バッチのテスト基盤):
    """録画元サイトに応じて、投稿用ファイルの書き出し先が変わることを検証する。"""

    案件のサイト = "https://contoso.sharepoint.com/sites/ProjectTeam"

    def setUp(self):
        super().setUp()
        self.空の状態を保存する()
        self.案件の投稿フォルダ = self.設定.作業フォルダ / "teamsNotice/minutesNoticeProject"
        self.案件の投稿フォルダ.mkdir(parents=True)
        self.設定.pjプロファイル.write_text(
            json.dumps(
                {
                    "user": {"teams": {"destinations": {"案件議事録": {
                        "folder_path": str(self.案件の投稿フォルダ), "channel_type": "shared"}}}},
                    "profiles": {"案件": {"skills": {"meeting-minutes-generator": {
                        "transcript_sites": [self.案件のサイト],
                        "teams_destination": "案件議事録"}}}},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def vttと出どころを置く(self, 名前: str, 出どころ: str) -> None:
        self.vttを置く(名前)
        (self.設定.入力フォルダ / (名前 + ".source.json")).write_text(出どころ, encoding="utf-8")

    def _成功する生成(self):
        return mock.patch(
            "generate_minutes.claude_runner.生成する",
            return_value=claude_runner.生成の結果(成功=True, 本文=整った議事録),
        )

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-3
    def test_登録されたサイトの録画の要約は案件の投稿フォルダへ書き出されること(self):
        self.vttと出どころを置く(
            "案件定例.vtt", json.dumps({"siteUrl": self.案件のサイト, "source": "channel"})
        )
        with self._成功する生成(), self.assertLogs(level="INFO") as ログ:
            結果 = generate_minutes.実行する(self.設定)
        self.assertEqual(結果.成功件数, 1)
        self.assertEqual(len(list(self.案件の投稿フォルダ.glob("minutes-*.txt"))), 1)
        self.assertEqual(list(self.設定.投稿フォルダ.glob("minutes-*.txt")), [])
        # 仕様: requirements.md#teamsへの共有-8(どこへ出たかを後から追える)
        self.assertIn("案件議事録", "".join(ログ.output))

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_出どころが無い録画の要約は既定の投稿フォルダへ書き出されること(self):
        self.vttを置く("個人の会議.vtt")
        with self._成功する生成(), self.assertLogs(level="INFO"):
            generate_minutes.実行する(self.設定)
        self.assertEqual(len(list(self.設定.投稿フォルダ.glob("minutes-*.txt"))), 1)
        self.assertEqual(list(self.案件の投稿フォルダ.glob("minutes-*.txt")), [])

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_設定の不整合で振り分けられないときは既定へ書き出し警告を残すこと(self):
        self.vttと出どころを置く("案件定例.vtt", "{壊れている")
        with self._成功する生成(), self.assertLogs(level="WARNING") as ログ:
            generate_minutes.実行する(self.設定)
        self.assertEqual(len(list(self.設定.投稿フォルダ.glob("minutes-*.txt"))), 1)
        self.assertIn("出どころファイルを読めない", "".join(ログ.output))

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#新規トランスクリプトの検知
    def test_出どころファイルそのものは議事録生成の対象にならないこと(self):
        self.vttと出どころを置く(
            "案件定例.vtt", json.dumps({"siteUrl": self.案件のサイト, "source": "channel"})
        )
        with self._成功する生成() as 生成, self.assertLogs(level="INFO"):
            generate_minutes.実行する(self.設定)
        self.assertEqual(生成.call_count, 1)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#投稿用ファイルの書き出し
    def test_振り分け先への書き出しに失敗しても既定へ書き直さないこと(self):
        """同じ要約が本人用と案件用の両方に出る(片方は誤送出に見える)のを避ける。"""
        self.vttと出どころを置く(
            "案件定例.vtt", json.dumps({"siteUrl": self.案件のサイト, "source": "channel"})
        )
        with self._成功する生成(), mock.patch(
            "generate_minutes.writer.投稿用に書き出す",
            side_effect=PermissionError(13, "Permission denied", str(self.案件の投稿フォルダ)),
        ), self.assertLogs(level="WARNING") as ログ:
            結果 = generate_minutes.実行する(self.設定)
        self.assertEqual(結果.投稿失敗件数, 1)
        self.assertFalse(self.設定.投稿フォルダ.exists() and any(self.設定.投稿フォルダ.iterdir()))
        self.assertTrue(state.読み込む(self.設定.状態ファイル).処理済みか("案件定例.vtt"))
        # 失敗のログに投稿先の表示名を残し、投稿先のフォルダのパスは出さない
        出力 = "".join(ログ.output)
        self.assertIn("案件議事録", 出力)
        self.assertNotIn(str(self.案件の投稿フォルダ), 出力)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#セキュリティ
    def test_振り分けのログに投稿先のフォルダのパスが出ないこと(self):
        self.vttと出どころを置く(
            "案件定例.vtt", json.dumps({"siteUrl": self.案件のサイト, "source": "channel"})
        )
        with self._成功する生成(), self.assertLogs(level="INFO") as ログ:
            generate_minutes.実行する(self.設定)
        self.assertNotIn(str(self.案件の投稿フォルダ), "".join(ログ.output))
