# 会議後の議事録自動生成 付録(書式)

## 出どころファイルとPJプロファイルの読む項目

出どころファイル `auto/transcript/vtt/<VTTファイル名>.source.json`(上流 teams-transcript-fetcher の `writer.出どころを書き出す` がVTTより先に書く。UTF-8のJSON)。

```json
{"siteUrl": "https://example.sharepoint.com/sites/ExampleTeam", "source": "channel"}
```

| キー | 使い方 |
|---|---|
| `siteUrl` | 録画元サイトのURL。正規化してPJプロファイルの `transcript_sites` と比べる。空でない文字列でなければ「出どころファイルに録画元サイトが無い」 |
| `source` | 本機能では読まない(上流の仕様が値を決める。null のこともある) |

PJプロファイル `~/.claude/config/project-profiles.json`(環境変数 `MINUTES_GENERATOR_PROFILES_PATH` で差し替え可)のうち読むところ:

```json
{
  "user": {
    "teams": {
      "destinations": {
        "<表示名>": { "folder_path": "/Users/<ユーザー>/Library/CloudStorage/<OneDrive>/00_root/auto/teamsNotice/<投稿先の名前>" }
      }
    }
  },
  "profiles": {
    "<案件のPJ>": {
      "skills": {
        "meeting-minutes-generator": {
          "transcript_sites": ["https://example.sharepoint.com/sites/ExampleTeam"],
          "teams_destination": "<表示名>"
        }
      }
    }
  }
}
```

キーの経路: 出どころファイルの `siteUrl` → `profiles.<案件のPJ>.skills.meeting-minutes-generator.transcript_sites` のどれかと一致 → 同じPJの `teams_destination`(表示名) → `user.teams.destinations.<表示名>.folder_path`(投稿フォルダ。例 `teamsNotice/projectA/`)。

- 上の値はダミー。案件名・お客様チーム名・実際のサイトURLはリポジトリに書かない
- サイトURLの正規化: 前後の空白を除く → 末尾の `/` を除く → 小文字にする

## 設定

| 設定 | 既定 | 差し替え |
|---|---|---|
| 既定の投稿フォルダ | `<作業フォルダ>/teamsNotice/minutesNotice` | 作業フォルダの環境変数 `MINUTES_GENERATOR_WORK_DIR` |
| PJプロファイルのパス | `~/.claude/config/project-profiles.json` | 環境変数 `MINUTES_GENERATOR_PROFILES_PATH`(テストが実物のプロファイルを読まないため) |

## ログの書式

| タイミング | 内容 | レベル |
|---|---|---|
| バッチ開始・終了 | 対象VTT件数(本文は出さない) | INFO |
| 初回実行の初期化 | 既存VTTを処理済みとして登録した件数 | INFO |
| 議事録の保存成功 | VTTファイル名・議事録ファイル名・生成にかかった時間 | INFO |
| VTT読み取りの一時的失敗 | VTTファイル名・次回に持ち越す旨 | INFO |
| 生成失敗(claude -p 失敗・検証NG) | VTTファイル名・失敗理由の分類・再試行回数 | WARNING |
| 再試行上限到達(対象外化) | VTTファイル名 | WARNING |
| 控えの書き出し失敗 | 議事録ファイル名・失敗理由の分類 | WARNING |
| 控えのバックフィル | 写した件数・飛ばした件数 | INFO |
| 控えのバックフィルで議事録フォルダを読めない | アクセス許可で読めない旨 | INFO |
| 投稿先を振り分けた | `投稿先を振り分けた: <VTTファイル名> -> <表示名>(PJ <PJ名> の録画元サイトに一致)` | INFO |
| 既定へ出す(通常) | `既定の投稿先へ出す: <VTTファイル名>: <理由>` | INFO |
| 既定へ出す(設定の不整合) | `投稿先を振り分けられないため既定へ出す: <VTTファイル名>: <理由>` | WARNING |
| 投稿用ファイルの組み立て失敗 | `投稿用ファイルの組み立て失敗: <議事録ファイル名>: <例外>` | WARNING |
| 投稿用ファイルの書き出し失敗 | `投稿用ファイルの書き出し失敗: <議事録ファイル名> 投稿先=<表示名 または 既定>: <例外の型名> <strerror>`(例外の文字列はフォルダのパスを含むため、型名と理由だけを出す) | WARNING |
| 状態ファイル破損・想定外の例外 | トレースバック | ERROR |

振り分けの理由の文言:

| 理由 | レベル |
|---|---|
| `出どころファイルが無い` | INFO |
| `録画元サイトに一致するPJが無い: <siteUrl>` | INFO |
| `出どころファイルを読めない: <例外>` | WARNING |
| `出どころファイルに録画元サイトが無い` | WARNING |
| `PJプロファイルを読めない: <例外>` | WARNING |
| `PJプロファイルの形式が不正` | WARNING |
| `録画元サイトに複数のPJが一致した: <PJ名>・<PJ名>` | WARNING |
| `PJ <PJ名> の投稿先 '<表示名>' が user.teams.destinations に無い` | WARNING |
| `投稿先 '<表示名>' の folder_path が空` | WARNING |
| `投稿先 '<表示名>' の folder_path が絶対パスでない` | WARNING |
| `投稿先 '<表示名>' のフォルダが存在しない` | WARNING |
| `投稿先 '<表示名>' のフォルダを確認できない: <例外の型名>`(権限などで存在を確かめられないとき) | WARNING |

- `folder_path` の値はどの行にも出さない
- 会議名はVTT・議事録のファイル名の一部としてだけ出る(どの会議の要約がどこへ出たかを追うため)。トランスクリプト・議事録・要約の本文は出さない
- `siteUrl` は「一致するPJが無い」の理由にだけ出す(このMacのローカルログのみ。どのサイトが未登録かを運用者が判断するため)
