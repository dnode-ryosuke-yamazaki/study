# meeting-minutes-generator アーキテクチャ

## 概要

teams-transcript-fetcherが蓄積するTeams会議のトランスクリプト(WEBVTT)から、議事録Markdownを全自動生成してOneDriveへ書き出し、要約をTeamsチャネルに自動投稿するローカル実行バッチ。会議後の議事録作成を人手ゼロにする。上流のteams-transcript-fetcherとはOneDriveのフォルダ(`auto/transcript/vtt/`)だけで疎結合につながる。議事録は同期フォルダの外のローカル控えにも書き出し、同期フォルダを読めない下流のツールから使えるようにする 〔合意〕

要約の投稿先は既定では本人用のチャネルで、案件のチームのチャネル会議は、録画元サイトをPJプロファイル(案件ごとの設定をまとめたこのMacの設定ファイル。読むだけ)と照合して、その案件のチャネル(スレッド)へ振り分ける 〔提案〕

Python 3(標準ライブラリのみ)+ launchd + `claude -p`(ヘッドレス)+ Power Automate(Teams投稿)で構成する。specは1つ(minutes-auto-generation)。全体像は[コンテキスト図](#コンテキスト図)・[システム構成図](#システム構成図)を参照 〔合意〕

## コンテキスト図

```mermaid
flowchart LR
    user["会議参加者<br>ユーザー本人"]
    fetcher["teams-transcript-fetcher<br>上流バッチ"]
    system["meeting-minutes-generator<br>本システム"]
    claude["claude CLI<br>ヘッドレス実行"]
    onedrive[("OneDrive<br>同期フォルダ")]
    profile[("PJプロファイル<br>読むだけ")]
    mirror[("ローカル控え<br>同期フォルダの外")]
    tool["議事録TODOのJIRA起票<br>下流のツール"]
    pa["Power Automate<br>投稿フォルダごとのフロー"]
    teams["Teams<br>本人用チャネル・案件のスレッド"]

    fetcher -- トランスクリプトと出どころファイルを蓄積する --> onedrive
    onedrive -- VTTと出どころファイルを読み取る --> system
    profile -- 録画元サイトと投稿先を引く --> system
    system -- 議事録の生成を依頼する --> claude
    system -- 議事録と投稿用ファイルを書き出す --> onedrive
    onedrive -- 既定または振り分け先の投稿フォルダを検知する --> pa
    pa -- 要約を投稿する --> teams
    teams --> user
    onedrive -- 議事録全文を読む --> user
    system -- 議事録の控えを書き出す --> mirror
    mirror -- 控えから議事録を読む --> tool
```

正となる文章は[minutes-auto-generation/requirements.md](minutes-auto-generation/requirements.md)。

## システム構成図

```mermaid
flowchart TB
    launchd["launchd<br>vtt/ の変化で即時<br>+ 10分間隔で起動"]
    batch["generate_minutes.py<br>バッチ本体"]
    state[("state.json<br>処理済み・再試行の記録")]
    vtt[("auto/transcript/vtt/<br>VTTと出どころファイル")]
    profile[("project-profiles.json<br>PJプロファイル・読むだけ")]
    minutes[("auto/minutes/<br>議事録Markdown")]
    notice[("auto/teamsNotice/minutesNotice/<br>既定の投稿フォルダ")]
    routed[("auto/teamsNotice/投稿先の名前/<br>振り分け先の投稿フォルダ")]
    mirror[("Application Support/minutes/<br>議事録のローカル控え")]
    claude["claude -p"]

    launchd --> batch
    batch --> state
    vtt --> batch
    profile --> batch
    batch --> claude
    claude --> batch
    batch --> minutes
    batch --> mirror
    batch --> notice
    batch --> routed
```

正となる文章は[minutes-auto-generation/design.md](minutes-auto-generation/design.md)の処理フロー。

## アーキテクチャ概要

launchdが起動するPythonバッチが唯一の実行主体で、議事録の生成だけを `claude -p` に委ね、検証・保存・投稿先の決定・投稿用ファイルの書き出しはバッチが決定的に行う 〔提案〕

<details><summary>詳細を開く</summary>

launchdが起動するPythonバッチが唯一の実行主体(`vtt/` の変化による即時起動と10分間隔の定期起動を併用する)。未処理VTTの検知は状態ファイルとの突き合わせで行い、議事録の生成だけを `claude -p` に委ね、検証・保存・投稿用ファイルの書き出しはバッチが決定的に行う。投稿フォルダは、VTTの隣の出どころファイルの録画元サイトをPJプロファイルと照合して決める。Teamsへの投稿はバッチ自身は行わず、OneDriveへのファイル書き出しを既存方式(OneDrive検知のPower Automateフロー。投稿フォルダごとに1本)に検知させる。

</details>

## 採用技術

Python 3(標準ライブラリのみ)・launchd・claude CLI・Power Automate の4つで構成する 〔合意〕

<details><summary>詳細を開く</summary>

| 技術 | 用途 |
|---|---|
| Python 3(標準ライブラリのみ) | バッチ本体(teams-transcript-fetcherと同じ構成) |
| launchd | 即時起動(WatchPaths)と定期実行(create-automation-batch Skillの検証済み方式) |
| claude CLI(`claude -p`) | 議事録本文の生成 |
| Power Automate | OneDriveファイル作成の検知とTeamsチャネルへの投稿 |

</details>

## 機能一覧表(機能マップ)

| spec | 機能(利用者から見て) | 役割 | 依存 | 状態 |
|---|---|---|---|---|
| minutes-auto-generation | 会議後に議事録が自動で作られ、案件のチャネル会議は案件のチャネルへ共有される | VTT検知・議事録生成・OneDrive書き出し・ローカル控え書き出し・録画元サイトによる投稿先の振り分け・投稿用ファイル書き出し | teams-transcript-fetcher/transcript-auto-fetch の成果物(vtt/ と出どころファイル)を参照、PJプロファイル(~/.claude/config/project-profiles.json)を参照 | リリース済み |

## 外部サービス

OneDrive(受け渡し)・Claude(生成)・Power Automate + Teams(投稿)の3つを使い、PJプロファイルは読むだけ 〔提案〕

<details><summary>詳細を開く</summary>

| サービス | 用途 |
|---|---|
| OneDrive(組織アカウントの同期フォルダ) | 入力(vtt/ と出どころファイル)・成果物(minutes/)・投稿連携(teamsNotice/ 配下の既定と振り分け先の投稿フォルダ)の受け渡し。読み取りにはアプリへのアクセス許可が必要 |
| Claude(claude CLI経由) | 議事録本文の生成 |
| Power Automate + Teams | 投稿用ファイルの検知と、既定のチャネル(本人用)または録画元サイトで決まる案件のチャネル(スレッド)への投稿 |
| PJプロファイル(`~/.claude/config/project-profiles.json`) | 録画元サイトと案件・投稿先の対応の読み取り(読むだけで書き換えない) |

</details>

## セキュリティ

会議内容の置き場所は組織のOneDrive・TeamsとこのMacのユーザー専用フォルダに限り、本文はログに出さない。誤ったチャネルへの投稿を避けるため、振り分けは1つのPJとサイトが完全に一致したときだけ行い、判定できないものは本人用チャネルへ出す 〔提案〕

<details><summary>詳細を開く</summary>

- トランスクリプト・議事録(会議内容を含む)を置く場所は、組織のOneDrive・Teamsと、このMacのユーザー専用フォルダにある議事録の控えに限る。ログに本文を出さない
- 誤ったチャネルへの投稿を避けるため、振り分けは録画元サイトが1つのPJのサイトと完全に一致したとき(前後の空白・末尾のスラッシュ・大文字小文字の違いだけを無視)に限る。出どころファイルが無い・複数のPJが一致した・投稿先を引けないなど、判定できないものは本人用チャネルへ出す
- 詳細は[minutes-auto-generation/design.md](minutes-auto-generation/design.md)のセキュリティを参照

</details>

## 技術的制約

`claude -p` の失敗の見えにくさ・定期実行のPATH・OneDrive同期フォルダの実体化待ちとアクセス許可・`auto/` 直下の禁止・共有ストレージのURL形式が制約になる 〔合意〕

<details><summary>詳細を開く</summary>

- `claude -p` はMCPを使えず、exit 0でも失敗しうる(create-automation-batch Skillで確認済み)。生成結果の検証をバッチ側で行う
- 定期実行の環境はログインシェルのPATHを継承しないため、claudeを名前で起動できない。バッチが既知のインストール先を探索して絶対パスで起動する
- OneDrive同期フォルダのファイルは実体化待ちで読めないことがある。読み取り失敗は一時的失敗として次回実行に委ねる
- OneDrive同期フォルダは、macOSが項目ごとに管理するアプリへのアクセス許可が付いた項目しか読めない。許可の無いプロセスからは、ファイルが存在していても一覧・読み取りが拒否される(許可の付与は端末の管理設定により行えない)。このため議事録を入力に使うツールは、同期フォルダではなくローカル控えを読む
- OneDriveの `auto/` 直下にはファイルを置かない(既存のTeams投稿用フローが検知するため)
- 共有ストレージ(OneDrive / SharePoint Online)のファイルを直接指すURLはブラウザ内で表示されずダウンロードになる。Teams投稿から議事録を開くリンクはファイルビューアで開く形式のURLを組み立てる

</details>
