# Teams録画トランスクリプトの自動取得 — 付録(書式)

書式だけを置く。処理の手順・分岐・方針は [design.md](design.md) の処理フローが正。項目名を英語にする理由と `urls` を配列にする理由は [design.md#ファイルの項目名の取り決め](design.md#ファイルの項目名の取り決め)。

## ファイルの項目

台帳・URLファイル・要求はPower Automateとバッチの3者が共有する取り決め、出どころファイルはバッチと下流の議事録バッチ(meeting-minutes-generator)が共有する取り決めで、どれも片方だけを変えない。

### 台帳 `ledger/<recordingId>.json`

| 項目 | 内容 | 必須 |
|---|---|---|
| `meetingName` | 会議名(録画のファイル名。拡張子を含む) | ○ |
| `siteUrl` | **録画があるサイト**。URL発行の呼び出しに使う。**台帳の保存先ではない**(チャネル会議では両者が異なる) | ○ |
| `driveId` | 録画のドライブ識別子。同上 | ○ |
| `recordingId` | 録画のファイル識別子。**ファイル名にも使う識別子** | ○ |
| `recordingCreatedAt` | 録画の作成日時。出力ファイル名の時刻に使う | |
| `source` | 由来。`channel`(チャネル会議)または `personal`(通常会議) | |
| `issuedAt` | `urls` を発行した時刻([発行時刻の取り決め](design.md#発行時刻の取り決め)) | |
| `urls` | ダウンロードURLの配列。**配列の添字が「一覧内の並び順」** | |

### URLファイル `url/<recordingId>.json`

`recordingId`・`issuedAt`・`urls` を持つ(台帳と同じ意味)。

### 要求 `request/<recordingId>.json`

`siteUrl`・`driveId`・`recordingId`・`createdAt`。**録画1件につき1ファイル**とし、ファイル名は台帳・URLファイルと同じ規則にする。**ダウンロードURLは含めない。**

### 出どころファイル

置き場所と名前: 出力置き場(`vtt/`)の、保存するVTTと同じフォルダに `<VTTファイル名>.source.json`(例: `定例会議__20261208T1030__01.vtt` なら `定例会議__20261208T1030__01.vtt.source.json`)。文字コードはUTF-8。

| 項目 | 内容 | 必須 |
|---|---|---|
| `siteUrl` | 台帳の `siteUrl` をそのまま写す(録画があるサイト) | ○ |
| `source` | 台帳の `source` をそのまま写す。台帳に無ければ `null`。下流の議事録バッチは読まない(運用者が録画の出どころを確かめる手がかりとして残す) | ○(値は `null` 可) |

この2項目以外は書かない(ダウンロードURL・トランスクリプト本文・`driveId`・`recordingId` を含めない)。

```json
{
  "siteUrl": "https://<テナント>.sharepoint.com/sites/<サイト名>",
  "source": "channel"
}
```
