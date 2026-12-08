"""投稿先の振り分け(録画元サイトによる)のテスト。

振り分けを誤ると、ある案件の会議の要約が別の案件(や社外を含む)チャネルへ出る。
判定できないときは必ず既定の投稿先(運用者本人用のチャネル)へ倒れることを重点的に見る。

否定確認: 複数一致の判定を外すと「複数のPJが同じサイトに一致したら」が、バッチが振り分け
結果を使わず既定へ書くようにすると test_generate_minutes の振り分けの通しが失敗することを
確認済み。
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import notice_routing

案件のサイト = "https://contoso.sharepoint.com/sites/ProjectTeam"


class 振り分けのテスト基盤(unittest.TestCase):
    def setUp(self):
        self.一時ディレクトリ = tempfile.TemporaryDirectory()
        self.addCleanup(self.一時ディレクトリ.cleanup)
        ルート = Path(self.一時ディレクトリ.name)
        self.vttフォルダ = ルート / "vtt"
        self.vttフォルダ.mkdir()
        self.既定 = ルート / "teamsNotice/minutesNotice"
        self.案件の投稿フォルダ = ルート / "teamsNotice/minutesNoticeProject"
        self.案件の投稿フォルダ.mkdir(parents=True)
        self.プロファイル = ルート / "project-profiles.json"
        self.vtt = self.vttフォルダ / "定例__20261208T0100__01.vtt"
        self.vtt.write_text("WEBVTT\n", encoding="utf-8")

    def 出どころを置く(self, 中身) -> None:
        本文 = 中身 if isinstance(中身, str) else json.dumps(中身, ensure_ascii=False)
        (self.vttフォルダ / (self.vtt.name + ".source.json")).write_text(本文, encoding="utf-8")

    def プロファイルを置く(self, サイト一覧=(案件のサイト,), 表示名="案件議事録", 投稿先=None, 追加のPJ=None):
        if 投稿先 is None:
            投稿先 = {表示名: {"folder_path": str(self.案件の投稿フォルダ), "channel_type": "shared"}}
        中身 = {
            "user": {"teams": {"destinations": 投稿先}},
            "profiles": {
                "案件": {
                    "skills": {
                        "meeting-minutes-generator": {
                            "transcript_sites": list(サイト一覧),
                            "teams_destination": 表示名,
                        }
                    }
                },
                "別案件": {"skills": {}},
            },
        }
        if 追加のPJ:
            中身["profiles"].update(追加のPJ)
        self.プロファイル.write_text(json.dumps(中身, ensure_ascii=False), encoding="utf-8")

    def 決める(self):
        return notice_routing.投稿先を決める(self.vtt, self.既定, self.プロファイル)


class 振り分けられる場合(振り分けのテスト基盤):
    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-3
    def test_録画元サイトが登録されたPJの投稿先へ振り分けられること(self):
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.プロファイルを置く()
        結果 = self.決める()
        self.assertEqual(結果.投稿フォルダ, self.案件の投稿フォルダ)
        self.assertEqual(結果.表示名, "案件議事録")
        self.assertFalse(結果.警告か)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-7
    def test_末尾のスラッシュと大文字小文字と前後の空白の違いを無視すること(self):
        self.出どころを置く({"siteUrl": " HTTPS://CONTOSO.sharepoint.com/sites/projectteam/ ", "source": "channel"})
        self.プロファイルを置く(サイト一覧=(案件のサイト + "/",))
        self.assertEqual(self.決める().投稿フォルダ, self.案件の投稿フォルダ)


class 既定の投稿先へ倒れる場合(振り分けのテスト基盤):
    def 既定になること(self, 警告か: bool):
        結果 = self.決める()
        self.assertEqual(結果.投稿フォルダ, self.既定)
        self.assertIsNone(結果.表示名)
        self.assertEqual(結果.警告か, 警告か)
        self.assertTrue(結果.理由)
        return 結果

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_出どころファイルが無ければ既定になり警告しないこと(self):
        """導入前のVTTや個人の会議のVTTは出どころが無い/一致しないのが通常。"""
        self.プロファイルを置く()
        self.既定になること(警告か=False)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_どのPJにも一致しなければ既定になり警告しないこと(self):
        self.出どころを置く({"siteUrl": "https://contoso-my.sharepoint.com/personal/me", "source": "personal"})
        self.プロファイルを置く()
        self.既定になること(警告か=False)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_出どころファイルを権限などで読めなければ既定になり警告すること(self):
        """同期フォルダの読み取り失敗を「無い」(通常)と取り違えない。"""
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.プロファイルを置く()
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("operation not permitted")):
            結果 = self.既定になること(警告か=True)
        self.assertIn("読めない", 結果.理由)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_出どころの有無の確認自体が権限で失敗しても無いとは扱わないこと(self):
        """exists() は OSError を飲み込んで False を返すので、それに頼らないことを確かめる。

        否定確認: 読む前に exists() で確かめる実装に戻すと、このテストが失敗する。
        """
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.プロファイルを置く()
        with mock.patch.object(Path, "exists", return_value=False), mock.patch.object(
            Path, "read_text", side_effect=PermissionError("operation not permitted")
        ):
            self.既定になること(警告か=True)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-3
    def test_サイトが前方一致するだけでは振り分けないこと(self):
        self.出どころを置く({"siteUrl": 案件のサイト + "2", "source": "channel"})
        self.プロファイルを置く()
        self.既定になること(警告か=False)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-3
    def test_サイト一覧の形が不正なPJは読み飛ばし別のPJには一致すること(self):
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.プロファイルを置く(
            追加のPJ={
                "壊れたPJ1": {"skills": {"meeting-minutes-generator": {"transcript_sites": 案件のサイト}}},
                "壊れたPJ2": {"skills": {"meeting-minutes-generator": {"transcript_sites": [123, None]}}},
            }
        )
        self.assertEqual(self.決める().投稿フォルダ, self.案件の投稿フォルダ)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#セキュリティ
    def test_理由に投稿先のフォルダのパスを含めないこと(self):
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.案件の投稿フォルダ.rmdir()
        self.プロファイルを置く()
        結果 = self.既定になること(警告か=True)
        self.assertNotIn(str(self.案件の投稿フォルダ), 結果.理由)
        self.assertIn("案件議事録", 結果.理由)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_出どころファイルがJSONとして不正なら既定になり警告すること(self):
        self.出どころを置く("{壊れている")
        self.プロファイルを置く()
        self.既定になること(警告か=True)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_出どころにサイトが無ければ既定になり警告すること(self):
        self.出どころを置く({"source": "channel"})
        self.プロファイルを置く()
        self.既定になること(警告か=True)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_PJプロファイルが無ければ既定になり警告すること(self):
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.既定になること(警告か=True)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_PJプロファイルがJSONとして不正なら既定になり警告すること(self):
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.プロファイル.write_text("{", encoding="utf-8")
        self.既定になること(警告か=True)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_投稿先の表示名が登録されていなければ既定になり警告すること(self):
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.プロファイルを置く(投稿先={})
        self.既定になること(警告か=True)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_投稿先のフォルダが空なら既定になり警告すること(self):
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.プロファイルを置く(投稿先={"案件議事録": {"folder_path": "", "channel_type": "shared"}})
        self.既定になること(警告か=True)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/design.md#セキュリティ
    def test_投稿先のフォルダが絶対パスでなければ既定になり警告すること(self):
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.プロファイルを置く(投稿先={"案件議事録": {"folder_path": "teamsNotice/x", "channel_type": "shared"}})
        self.既定になること(警告か=True)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_投稿先のフォルダが存在しなければ作らずに既定になり警告すること(self):
        """フォルダが無い=Power Automateフローが未設定の見込みで、作っても投稿されない。"""
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.案件の投稿フォルダ.rmdir()
        self.プロファイルを置く()
        self.既定になること(警告か=True)
        self.assertFalse(self.案件の投稿フォルダ.exists())

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-5
    def test_投稿先のフォルダを権限で確認できなければ存在しないとは言わず警告すること(self):
        """is_dir() は OSError を飲み込むため、権限の問題を「無い」と取り違えない。

        否定確認: is_dir() で判定する実装に戻すと、このテストが失敗する。
        """
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.プロファイルを置く()
        本来のstat = Path.stat

        def 投稿先だけ拒否(self_, *引数, **名前付き):
            if self_ == 投稿先:
                raise PermissionError("operation not permitted")
            return 本来のstat(self_, *引数, **名前付き)

        投稿先 = self.案件の投稿フォルダ
        with mock.patch.object(Path, "stat", 投稿先だけ拒否):
            結果 = self.既定になること(警告か=True)
        self.assertIn("確認できない", 結果.理由)
        self.assertNotIn("存在しない", 結果.理由)

    # 仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/requirements.md#teamsへの共有-6
    def test_複数のPJが同じサイトに一致したら既定になり警告すること(self):
        self.出どころを置く({"siteUrl": 案件のサイト, "source": "channel"})
        self.プロファイルを置く(
            追加のPJ={
                "重複案件": {
                    "skills": {
                        "meeting-minutes-generator": {
                            "transcript_sites": [案件のサイト],
                            "teams_destination": "案件議事録",
                        }
                    }
                }
            }
        )
        結果 = self.既定になること(警告か=True)
        self.assertIn("複数", 結果.理由)
