"""録画元サイトによる、Teams投稿先(投稿フォルダ)の振り分け。

上流(teams-transcript-fetcher)がVTTの隣に置く出どころファイルの録画元サイトを、
PJプロファイルの `skills.meeting-minutes-generator.transcript_sites` と照合し、一致した
PJの `teams_destination` が指す `user.teams.destinations` のフォルダへ振り分ける。

**判定できないときは必ず既定の投稿フォルダへ倒す。** 既定の投稿先は運用者本人用の
チャネルで、内容が意図しない共有先へ出ない。逆に、ある案件の会議の要約を別の案件の
チャネルへ出すのが最悪の失敗なので、曖昧なとき(複数一致)も振り分けない。

対応する仕様: apps/meeting-minutes-generator/specs/minutes-auto-generation/
requirements.md#Teamsへの共有 [3]〜[8] / design.md#投稿用ファイルの書き出し
"""

from __future__ import annotations

import json
import stat
from dataclasses import dataclass
from pathlib import Path

#: 上流が書く出どころファイルの接尾辞(VTTファイル名の後ろに付く)。上流の
#: teams-transcript-fetcher の writer.py と同じ値でなければならない。
出どころの接尾辞 = ".source.json"

#: PJプロファイルの中で、このバッチの設定を置くキー。
skill名 = "meeting-minutes-generator"


@dataclass(frozen=True)
class 振り分け結果:
    投稿フォルダ: Path
    #: 振り分けた投稿先の表示名。既定の投稿フォルダのときは None。
    表示名: str | None
    #: ログに残す理由。
    理由: str
    #: 設定の不整合など、運用者が直すべき状態か(ログをWARNINGにする)。
    警告か: bool = False


def サイトurlを正規化する(url: str) -> str:
    """前後の空白・末尾のスラッシュ・大文字小文字の違いを無視するための正規化。

    仕様: requirements.md#Teamsへの共有 [7]
    """
    return url.strip().rstrip("/").lower()


def 投稿先を決める(
    vttパス: Path, 既定の投稿フォルダ: Path, pjプロファイル: Path
) -> 振り分け結果:
    def 既定(理由: str, 警告か: bool) -> 振り分け結果:
        return 振り分け結果(既定の投稿フォルダ, None, 理由, 警告か)

    出どころパス = vttパス.with_name(vttパス.name + 出どころの接尾辞)
    # exists() で先に確かめない。exists() は権限エラーなどの OSError を飲み込んで
    # False を返すため、同期フォルダの読み取り失敗を「無い」(通常)と取り違える。
    try:
        出どころ = json.loads(出どころパス.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 既定("出どころファイルが無い", False)
    except OSError as 例外:
        return 既定(f"出どころファイルを読めない: {type(例外).__name__}", True)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 既定("出どころファイルを読めない: JSONとして不正", True)
    サイト = 出どころ.get("siteUrl") if isinstance(出どころ, dict) else None
    if not isinstance(サイト, str) or not サイト.strip():
        return 既定("出どころファイルに録画元サイトが無い", True)

    try:
        プロファイル = json.loads(pjプロファイル.read_text(encoding="utf-8"))
    except OSError as 例外:
        return 既定(f"PJプロファイルを読めない: {type(例外).__name__}", True)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 既定("PJプロファイルを読めない: JSONとして不正", True)
    if not isinstance(プロファイル, dict):
        return 既定("PJプロファイルの形式が不正", True)

    一致したPJ = _サイトに一致するPJ(プロファイル, サイトurlを正規化する(サイト))
    if not 一致したPJ:
        return 既定(f"録画元サイトに一致するPJが無い: {サイト}", False)
    if len(一致したPJ) > 1:
        名前 = "・".join(pj名 for pj名, _ in 一致したPJ)
        return 既定(f"録画元サイトに複数のPJが一致した: {名前}", True)

    pj名, 表示名 = 一致したPJ[0]
    投稿先一覧 = _辿る(プロファイル, "user", "teams", "destinations")
    投稿先 = 投稿先一覧.get(表示名) if isinstance(表示名, str) and isinstance(投稿先一覧, dict) else None
    if not isinstance(投稿先, dict):
        return 既定(f"PJ {pj名} の投稿先 {表示名!r} が user.teams.destinations に無い", True)
    フォルダ = 投稿先.get("folder_path")
    if not isinstance(フォルダ, str) or not フォルダ.strip():
        return 既定(f"投稿先 {表示名!r} の folder_path が空", True)
    フォルダのパス = Path(フォルダ)
    if not フォルダのパス.is_absolute():
        # 設定値を他のパスに結合して使わない(design.md#セキュリティ)。
        return 既定(f"投稿先 {表示名!r} の folder_path が絶対パスでない", True)
    # is_dir() で確かめない。is_dir() は権限エラーなどの OSError を飲み込むため、
    # 確認できないのか無いのかを運用者が切り分けられなくなる。
    # フォルダを作らない。フォルダが無い=Power Automateフローが未設定の見込みで、作っても
    # 投稿されず、要約が誰にも届かないまま「成功」に見えてしまう。
    # フォルダのパスは理由(=ログ)に出さない。表示名から引ける。
    try:
        フォルダの情報 = フォルダのパス.stat()
    except FileNotFoundError:
        return 既定(f"投稿先 {表示名!r} のフォルダが存在しない", True)
    except OSError as 例外:
        return 既定(f"投稿先 {表示名!r} のフォルダを確認できない: {type(例外).__name__}", True)
    if not stat.S_ISDIR(フォルダの情報.st_mode):
        return 既定(f"投稿先 {表示名!r} のフォルダが存在しない", True)
    return 振り分け結果(フォルダのパス, 表示名, f"PJ {pj名} の録画元サイトに一致")


def _サイトに一致するPJ(プロファイル: dict, 正規化したサイト: str) -> list[tuple[str, object]]:
    一致 = []
    pj一覧 = プロファイル.get("profiles")
    if not isinstance(pj一覧, dict):
        return 一致
    for pj名, pj in pj一覧.items():
        設定 = _辿る(pj, "skills", skill名)
        if not isinstance(設定, dict):
            continue
        サイト一覧 = 設定.get("transcript_sites")
        if not isinstance(サイト一覧, list):
            continue
        if any(
            isinstance(候補, str) and サイトurlを正規化する(候補) == 正規化したサイト
            for 候補 in サイト一覧
        ):
            一致.append((pj名, 設定.get("teams_destination")))
    return 一致


def _辿る(値: object, *キー: str) -> object:
    for 一つ in キー:
        if not isinstance(値, dict):
            return None
        値 = 値.get(一つ)
    return 値
