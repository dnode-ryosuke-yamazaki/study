---
status: approved
approved_date: 2026-12-08
version: "1.1"
---

# 会議後の議事録自動生成 タスク分解

タスク 23件(claude 23 / copilot 0)

担当: `agent-routing.json` はあるが、タスク1〜19は実装済み、20〜23も同じブランチで実装済みのため、委任の対象になる作業が無く全件 claude とした

> TDDで進める。各タスクは 🔴 Red(失敗するテストを書く) → 🟢 Green(最小実装) → 🔵 Refactor の順で進める。

テストは `apps/meeting-minutes-generator/application/tests/` に unittest で書き、`python3 -m unittest discover -s tests -t .` で実行する(teams-transcript-fetcherと同じ)。`claude -p` の呼び出し・OneDriveフォルダはテストではモック・一時ディレクトリに差し替える。

## タスク一覧

### 1. 設定モジュール(config.py) 【担当: claude】

作業フォルダ・上限値の置き場所を1か所にまとめ、テストで実際のOneDriveフォルダを触らないようにする

<details><summary>詳細を開く</summary>

- OneDriveの入力フォルダ(`auto/transcript/vtt/`)・議事録フォルダ(`auto/minutes/`)・投稿用フォルダ(`auto/teamsNotice/minutesNotice/`)・状態フォルダ(`~/Library/Application Support/meeting-minutes-generator/`)のパス定義
- 環境変数で作業フォルダ一式を差し替えられること(テスト用。teams-transcript-fetcherの `TRANSCRIPT_FETCHER_WORK_DIR` と同じ方式)
- 再試行上限(3回)・`claude -p` タイムアウト(15分)の定義

</details>

### 2. 状態ファイルの読み書き(state.py) 【担当: claude】

同じVTTからの二重生成・状態ファイルの破損・二重起動を防ぐ

<details><summary>詳細を開く</summary>

- 状態ファイルが無い場合に「初回」と判定できること
- 初回初期化: 渡されたVTT一覧を処理済みとして状態ファイルを新規作成すること
- 処理済み・対象外のVTTを判定できること
- 生成失敗の記録で再試行回数が1増えること
- 再試行回数が上限に達したVTTを対象外として記録すること
- 状態ファイルがJSONとして不正な場合、初期化せずエラーを区別して返すこと(破損検出)
- 書き込みはアトミックに行うこと(一時ファイルに書いてからリネーム)
- 二重起動防止ロックを取得・解放できること。ロックが既に存在する場合は取得失敗を返し、古いロック(30分経過)は回収して取得し直すこと(teams-transcript-fetcherのstate.pyと同じ方式)

</details>

### 3. 未処理VTTの検知(generate_minutes.py 内の走査処理) 【担当: claude】

処理すべきVTTだけを拾い、同期待ちで読めないVTTをエラー扱いにしないようにする

<details><summary>詳細を開く</summary>

- `vtt/` のVTT一覧と状態を突き合わせ、処理済み・対象外を除いた未処理一覧を返すこと
- VTT以外の拡張子のファイルを対象にしないこと
- 読み取れないVTT(OSエラー)をスキップし、状態を変更しないこと

</details>

### 4. claude -p の起動と生成結果の検証(claude_runner.py) 【担当: claude】

`claude -p` が exit 0 でも失敗する制約で、壊れた議事録を成果物にしないようにする

<details><summary>詳細を開く</summary>

- トランスクリプト本文と構成指示からプロンプトを組み立てること(会議名・日時のヒントとしてVTTファイル名を含める)。構成指示に「議事録は日本語で書く」「決定事項・TODO・未決事項が0件でも見出しを省略せず『なし』と記載する」を含めること
- subprocessで `claude -p` を起動し標準出力を受け取ること(テストではコマンドをモックする)
- タイムアウト超過を生成失敗として返すこと
- exit code 非0を生成失敗として返すこと
- 生成結果に必須見出し(会議メタ情報、要約、決定事項、TODO、議論の経緯、未決事項・次回議題)が欠けている場合、exit 0でも生成失敗として返すこと
- 失敗理由の分類(タイムアウト・exit非0・検証NG)を返すこと(ログ用)

</details>

### 5. 議事録の保存(writer.py 相当) 【担当: claude】

既存の議事録を上書きせずにOneDriveへ残す

<details><summary>詳細を開く</summary>

- 議事録MarkdownをVTTファイル名由来の `.md` ファイル名で議事録フォルダへ保存すること
- 同名ファイルが存在する場合は上書きせず連番付きファイル名で保存すること

</details>

### 6. 要約部分の抽出とHTML変換(summary_html.py) 【担当: claude】

Teamsの投稿を数行で読める分量にする

<details><summary>詳細を開く</summary>

- 議事録Markdownから会議メタ情報・要約・決定事項・TODOの見出しセクションだけを抽出すること(議論の経緯、未決事項・次回議題は含めない)
- 抽出結果をTeamsが解釈できるHTML(見出し・入れ子リスト)に変換すること
- 末尾に全文の置き場所(議事録ファイル名)を案内する一文を付けること
- 投稿用ファイル名を `minutes-YYYYMMDD-HHMMSS.txt` 形式で一意に生成すること

</details>

### 7. バッチ本体の結合(generate_minutes.py) 【担当: claude】

各部品を正しい順序でつなぎ、1件の失敗で全体を止めないようにする

<details><summary>詳細を開く</summary>

- 二重起動防止ロックが取得できない場合は何もせず終了すること
- 初回実行では既存VTTを処理済み登録だけして生成せずに終了すること
- 未処理VTTを1件ずつ直列に処理し、1件の失敗が他のVTTに影響しないこと
- 生成成功 → 保存 → 処理済み記録 → 投稿用ファイル書き出し、の順で進むこと
- 投稿用ファイルの書き出しに失敗しても処理済みのままとし、WARNINGログを残すこと
- 状態ファイル破損時は処理を中断しERRORログを残すこと
- ログにトランスクリプト・議事録・プロンプトの本文を出さないこと

</details>

### 8. launchd定義と運用ドキュメント(テスト対象外) 【担当: claude】

launchdで無人実行できるようにし、Power Automateフローの新設手順を運用者が辿れるようにする

<details><summary>詳細を開く</summary>

- `application/launchd/com.example.meeting-minutes-generator.plist`(10分間隔。create-automation-batchの検証済みテンプレートに従う)
- `README.md`: セットアップ手順(plist登録・ログの場所・トラブル対応)、Power Automateフロー(OneDrive `auto/teamsNotice/minutesNotice/` 検知 → 固定チャネルへ投稿)の新設手順

</details>

### 9. 会議の性質の判定(meeting_profile.py) 【担当: claude】

デイリー系か・実尺をバッチが決定的に判定し、見出し構成と要約の上限を導けるようにする

<details><summary>詳細を開く</summary>

- トランスクリプトのタイムスタンプ(`00:12:34.000 --> 00:12:38.000` 形式の終了時刻の最大値)から会議の実尺を求めること。タイムスタンプが1つも無い場合は「不明」を返すこと
- 実尺から要約の上限(点数・字数)を3段階で決めること(30分以下 / 30分超60分以下 / 60分超。不明は最も厳しい段)
- VTTファイル名からデイリー系会議を判定すること(判定語は引数で受け取り、大文字小文字を区別しない部分一致)
- 会議種別から必須見出しを返すこと(通常は6見出し、デイリー系は要約と決定事項の間に「進捗」を挟んだ7見出し)
- 会議種別から投稿する見出しを返すこと(必須見出しから議論の経緯・未決事項・次回議題を除いたもの。デイリー系では進捗が含まれること)

</details>

### 10. 設定項目の追加(config.py) 【担当: claude】

判定語・ビューアURLを運用で変えられるようにする

<details><summary>詳細を開く</summary>

- デイリー系の判定語を設定として持ち、環境変数で上書きできること
- 議事録フォルダのビューアURL(ビューアのURLと作業フォルダのサーバー相対パス)を設定として持ち、環境変数で上書きできること
- 議事録フォルダのサーバー相対パスを作業フォルダのサーバー相対パスから導けること

</details>

### 11. 構成指示と検証の会議種別対応(claude_runner.py) 【担当: claude】

デイリー系会議でも構成指示と見出しの検証が食い違わないようにする

<details><summary>詳細を開く</summary>

- 構成指示に、会議種別ごとの見出しの並びと要約の上限(点数・字数)を含めること
- 構成指示に、デイリー系会議の進捗の書式(担当者ごとの `###` 小見出し+作業実績/作業予定/課題、該当なしは「なし」)と、進捗報告を決定事項・TODOに混ぜない指示を含めること
- 生成結果の検証を会議種別ごとの必須見出しで行うこと(デイリー系で進捗が欠けていれば検証NG、通常の会議では進捗が無くても検証OK)
- 要約の分量は検証しないこと

</details>

### 12. 抽出・HTML変換と全文リンク(summary_html.py) 【担当: claude】

進捗の小見出しで投稿が打ち切られず、全文をブラウザで開けるリンクを付けられるようにする

<details><summary>詳細を開く</summary>

- 要約部分の抽出で、投稿する見出しを引数で受け取ること
- `###` 見出しをセクションの区切りとして扱わないこと(進捗の担当者名でセクションが打ち切られないこと)
- HTML変換で `##` を `<h3>`、`###` 以下を `<h4>` にすること
- 議事録フォルダのビューアURLを組み立てること(ビューアURLに付随するクエリの除去・エンコード済みパスの二重エンコード回避)
- 末尾に議事録ファイル名を表示テキストとするリンクを添えること
- ビューアURLの設定が欠けている場合は、リンクの代わりに議事録ファイル名を文言で案内すること

</details>

### 13. バッチ本体への結合(generate_minutes.py) 【担当: claude】

会議の性質の判定結果を構成指示・検証・投稿に一貫して使うようにする

<details><summary>詳細を開く</summary>

- 1件の処理で会議の性質を判定し、構成指示・検証・投稿する見出しに同じ判定結果を渡すこと
- ログに会議種別・実尺を残すこと(会議名はVTT・議事録のファイル名の一部としてだけローカルログに出し、トランスクリプト・議事録・要約の本文は出さない)

</details>

### 14. 運用ドキュメントの追記(README.md、テスト対象外) 【担当: claude】

判定語・ビューアURLの設定方法を運用者が辿れるようにする

<details><summary>詳細を開く</summary>

- デイリー系の判定語・ビューアURLの設定項目(環境変数での上書き)を追記する
- Power Automateフローのメッセージに履歴保存パスの行が付く場合の外し方を追記する

</details>

### 15. 動作中のロックが奪われないようにする 【担当: claude】

長い実行のロックを次の実行が残骸と誤判定して奪うのを防ぐ

<details><summary>詳細を開く</summary>

- ロックの更新時刻を今にできること。ロックが消えていても例外で止まらないこと
- バッチ本体が1件処理するごとに、成否によらずロックの時刻を更新すること

</details>

### 16. 議事録のローカル控え(config.py・writer.py) 【担当: claude】

同期フォルダを読めない下流のツールに議事録を渡せるようにする

<details><summary>詳細を開く</summary>

- 控えフォルダのパスが状態フォルダの配下に導かれること。環境変数で差し替えられること
- `議事録を保存する` が、OneDrive側と同じファイル名で控えにも同じ内容を書くこと
- OneDrive側で連番が付いた場合、控えも同じ連番の名前になること
- 控えに同じ名前のファイルがある場合は上書きすること(requirements.md#議事録のローカル控え [6])
- 控えの書き出しが失敗しても例外を投げず、失敗した旨を呼び出し元に返すこと(議事録の保存とTeams共有を止めない)
- 対応: requirements.md#議事録の生成 [6] / requirements.md#議事録のローカル控え [1][2][3][5][6]

</details>

### 17. 控えのバックフィル(writer.py・generate_minutes.py) 【担当: claude】

書き出しに失敗した控え・控えの仕組みより前の議事録を、次の実行で回復できるようにする

<details><summary>詳細を開く</summary>

- OneDrive側にあって控えに無い議事録だけを写すこと。既にあるものは触らないこと
- 議事録フォルダの一覧取得が権限で失敗した場合、例外にせず「読めなかった」として返すこと
- 個別のファイルが読めない場合はそのファイルを飛ばし、飛ばした件数を返すこと
- バッチ本体が、ロックを取得できた実行で1回だけ呼ぶこと(VTTごとに呼ばないこと)。状態ファイルが無い初回実行でも呼ぶこと(design.md#定期実行と未処理VTTの検知 手順3〜4)
- ログに写した件数・飛ばした件数を残すこと(会議名はVTT・議事録のファイル名の一部としてだけローカルログに出し、トランスクリプト・議事録・要約の本文は出さない)
- 対応: requirements.md#議事録のローカル控え [4] / design.md#控えのバックフィル

</details>

### 18. 運用ドキュメントの追記(README.md、テスト対象外) 【担当: claude】

控えの置き場所と存在理由を運用者が辿れるようにする

<details><summary>詳細を開く</summary>

- 控えの置き場所と、その存在理由(OneDriveの同期フォルダは許可の無いプロセスから読めないため、下流ツールは控えを読む)を追記する
- 控えフォルダを差し替える環境変数を追記する

</details>

---

### 19. VTTの到着による即時起動 【担当: claude】

VTTの到着から議事録までの遅延を約1〜2分に縮める

<details><summary>詳細を開く</summary>

`launchd/com.example.meeting-minutes-generator.plist` に `WatchPaths` を追加し、`vtt/` の変化でバッチが起動するようにする。`StartInterval`(600秒)は取りこぼしの回収用に残す。

- `WatchPaths` の対象は `auto/transcript/vtt/` のみ。議事録の出力先・控え・投稿用フォルダは入れない(バッチ自身の書き込みで起動が増えるだけになる)
- 実行中に届いたVTTがその実行の一覧取得に間に合わなかった場合は、既存の二重起動防止ロックにより後続が何もせず終わり、次の起動(即時または定期)で拾う
- テスト: plistの検査を行うテストを追加する(`WatchPaths` に `vtt/` が含まれること・`StartInterval` が600のまま残ること)。teams-transcript-fetcher の `test_launchd_plist.py` と同じ方式にする
- README(`apps/meeting-minutes-generator/README.md`)の登録手順に、`WatchPaths` の対象フォルダが登録前に存在している必要があることを追記する
- 仕様: [requirements.md#新規トランスクリプトの検知](requirements.md#新規トランスクリプトの検知) [1] / [design.md#定期実行と未処理vttの検知](design.md#定期実行と未処理vttの検知) 手順1

</details>

### 20. 投稿先の振り分け: 出どころファイルの読み取りとサイトURLの正規化(notice_routing.py・config.py) 【担当: claude】

VTTの録画元サイトを、表記ゆれに左右されずにPJプロファイルと比べられる形で取り出す。

<details><summary>詳細を開く</summary>

- config.py: PJプロファイルのパス(既定 `~/.claude/config/project-profiles.json`)を定義し、環境変数 `MINUTES_GENERATOR_PROFILES_PATH` で差し替えられること(テストは一時ディレクトリのプロファイルを使い、実物を読まない)
- VTTと同じフォルダの `<VTTファイル名>.source.json` から `siteUrl` を読めること。無いときは「出どころファイルが無い」(INFO)、読めない・JSONとして不正・`siteUrl` が空でない文字列でないときは理由付きのWARNINGで既定を返すこと
- 正規化: 前後の空白・末尾のスラッシュ・大文字小文字の違いを無視して一致と判定し、パスの違いでは一致しないこと
- fixture: 出どころファイルは上流 teams-transcript-fetcher の `writer.出どころを書き出す` の出力形式(`siteUrl`・`source` の2キー)に合わせて手書きする
- 仕様: [requirements.md#teamsへの共有](requirements.md#teamsへの共有) [5][7] / [design.md#投稿用ファイルの書き出し](design.md#投稿用ファイルの書き出し) 手順4-1〜4-2

</details>

### 21. 投稿先の振り分け: PJプロファイルとの照合とフォールバック(notice_routing.py) 【担当: claude】

案件のチャネル会議だけを案件の投稿先へ出し、判定できないときは必ず本人用の既定へ倒す。

<details><summary>詳細を開く</summary>

- `profiles.<PJ名>.skills.meeting-minutes-generator.transcript_sites` に一致するPJが1件なら、その `teams_destination` の表示名で `user.teams.destinations.<表示名>.folder_path` を引き、投稿フォルダと表示名を返すこと。`transcript_sites` が配列でない・要素が文字列でないPJは読み飛ばすこと
- 一致するPJが無いときは「録画元サイトに一致するPJが無い: <siteUrl>」(INFO)で既定を返すこと
- 複数のPJが一致したら振り分けず、両PJ名入りの理由(WARNING)で既定を返すこと
- PJプロファイルが無い・読めない・形式不正、投稿先が `user.teams.destinations` に無い、`folder_path` が空・絶対パスでない、フォルダが存在しない・権限などで確認できない、のいずれでも例外を出さず理由(WARNING)付きで既定を返すこと。`folder_path` を他のパスに結合しないこと。振り分け先フォルダを作らないこと
- 理由の文言に `folder_path` の値を含めないこと([appendix.md#ログの書式](appendix.md#ログの書式))
- fixture: PJプロファイルは `project-profiles.example.json` の形にダミー値を入れて手書きする(実在の案件名・サイトURLを書かない)
- 仕様: [requirements.md#teamsへの共有](requirements.md#teamsへの共有) [3][5][6][9] / [requirements.md#onedriveフォルダの使い方](requirements.md#onedriveフォルダの使い方) [3] / [design.md#投稿用ファイルの書き出し](design.md#投稿用ファイルの書き出し) 手順4-3〜4-6

</details>

### 22. 投稿先の振り分けの generate_minutes.py への結合とログ 【担当: claude】

決めた投稿フォルダへ実際に書き出し、どの会議の要約がどこへ出たかを後から追えるようにする。

<details><summary>詳細を開く</summary>

- `_投稿先を決める` が投稿用ファイルの書き出しの前に投稿フォルダを決め、そのフォルダへ書き出すこと
- 振り分けたときはINFO「投稿先を振り分けた: <VTT> -> <表示名>(理由)」、設定の不整合はWARNING「投稿先を振り分けられないため既定へ出す: <VTT>: <理由>」、通常はINFO「既定の投稿先へ出す: <VTT>: <理由>」を残すこと。ログに `folder_path` を出さないこと。会議名はVTT・議事録のファイル名の一部としてだけローカルログに出し、トランスクリプト・議事録・要約の本文は出さないこと
- 振り分けの結果でVTTの状態を変えないこと。振り分け先への書き出しに失敗しても既定へ書き直さず、投稿の失敗としてWARNINGを残すこと
- 完了条件: `apps/meeting-minutes-generator/application` で `python3 -m unittest discover -s tests -t .` が全件成功すること
- 仕様: [requirements.md#teamsへの共有](requirements.md#teamsへの共有) [1][5][8] / [design.md#投稿用ファイルの書き出し](design.md#投稿用ファイルの書き出し) 手順5〜6 / [appendix.md#ログの書式](appendix.md#ログの書式)

</details>

### 23. 投稿先の振り分けの運用ドキュメント(README.md、テスト対象外) 【担当: claude】

運用者が振り分け先を自分で登録・追加できるようにする。

<details><summary>詳細を開く</summary>

- 振り分け先の登録手順: PJプロファイルの `<案件のPJ>` に `transcript_sites`・`teams_destination` を足し、`user.teams.destinations` に投稿先を足す。`auto/teamsNotice/` 配下に専用サブフォルダ(例 `teamsNotice/projectA/`)を作り、そのフォルダを検知してTeams「チャネル内のメッセージで応答します」等で案件スレッドへ返信するPower Automateフローを新設する
- 上流 teams-transcript-fetcher が出どころファイルを書くことが前提であること、出どころの無い会議・未登録のサイトは本人用チャネルへ出ることを書く
- ログの見方(振り分け先の表示名・既定へ倒した理由)を書く
- 仕様: [requirements.md#teamsへの共有](requirements.md#teamsへの共有) [10] / [requirements.md#依存関係](requirements.md#依存関係)

</details>

---

## 確認チェックリスト(環境スモーク)

- [x] 本番と同じ経路(launchd)で起動する → 2026-12-09 確認。実装PRのマージ後の手元の main を launchd が動かし、ログに振り分けの行(`投稿先を振り分けた` / `既定の投稿先へ出す`)が残った
- [x] 成果物(議事録・控え・投稿)が出る。案件のチームのチャネル会議の要約が `<案件のチーム>` General の指定スレッドに1件届き、案件以外の会議の要約は既定の投稿先(本人用チャネル)に届く → 2026-12-09 確認。案件のチームのチャネル会議を録画し、議事録の生成後に要約が案件の投稿フォルダへ書き出され(ログ `投稿先を振り分けた: <VTT> -> <表示名>(PJ <案件のPJ> の録画元サイトに一致)`)、General の指定スレッドへの返信として1件届いたことを目視で確認した。案件以外の会議(他チームのチャネル会議・通常会議)は `既定の投稿先へ出す: <VTT>: 録画元サイトに一致するPJが無い` のログとともに本人用チャネルの投稿フォルダへ書き出された(2026-12-08 の実行)
- [x] 失敗させたときのログが残る(例: 振り分け先フォルダを一時的に外すと既定へ倒れ、WARNINGが残る) → 環境では実施せず、単体テスト(test_notice_routing。振り分け先フォルダが無い・権限で確認できないときに既定へ倒れ WARNING を残す)で確認した。本番で外すと実際の案件の要約が本人用チャネルへ倒れるため、意図的な失敗は起こさなかった

**確認で分かったこと**: 案件のスレッドへ返信するPower Automateフローは、トリガーのフォルダを文字で入力するとファイルIDとして扱われず失敗し(`Invalid fileId`)、返信アクションのチーム・チャネルを手入力するとURLが不正になって失敗した(`Bad Request - Invalid URL`)。どちらも一覧から選び直して解消した。バッチ側の不具合ではない。

**単体テストの実測**(2026-12-08): `apps/meeting-minutes-generator/application` で 169件 OK。
