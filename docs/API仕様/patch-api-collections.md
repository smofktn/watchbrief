# Collection設定・状態の一括更新

## 採用状況と範囲

版番号と更新要求番号で、先行更新との競合と応答喪失後の再試行を区別する方式に合意した。`PATCH /api/collections/{ULID}` は停止中Collectionの名前・任意の調査方針・初回確認期間を一体として変更する。#78で任意のWatchTarget変更を同じ保存へ追加した。以下の厳密JSON・版の物理型・エラーコード・保存構造は、合意を具体化する実装判断である。

認証・CSRFは[共通API仕様](README.md)に従う。所有者はセッションから決め、他Userと不存在は本文も同じ404とする。対象の追加・名前と補足指示の編集は本APIで扱う。情報源の追加・編集は#80、WatchTargetのON/OFF・並べ替え・保存済み情報源削除は各後段の拡張で扱う。Collection状態の保存は[Issue #115の拡張](#collection状態への拡張issue-115)で扱う。

## 要求

`Content-Type: application/json` と1つの `Idempotency-Key` を必須とする。更新要求番号は[作成API](post-api-collections.md)と同じ小文字UUID v4形式で、作成要求とは別の記録に保存する。Collection ID・要求番号・版は認証情報の代わりにしない。

```json
{
  "name": "架空の新しい名前",
  "research_instruction": "任意の調査方針",
  "initial_lookback_mode": "days",
  "initial_lookback_days": 30,
  "version": "1"
}
```

通常設定要求は本体4項目とversionの5項目を必須とし、targets・sources変更配列とschedule変更オブジェクトは任意とする。本体4項目の値・文字数・Unicode・空白・NUL・日数の扱いは[作成APIの入力条件](post-api-collections.md#要求)を維持する。任意方針は空文字、AI方式の日数はnull。versionは取得済みの編集元の版で、1〜9223372036854775807の正規十進文字列（符号・先頭0なし）。JSON数値は拒否し、ブラウザの整数精度に依存させない。

1MiBの本文上限、不正UTF-8・不対サロゲート・未知/重複/欠落項目・型不正・末尾の別JSONを拒否する。所有者とCollection自身のdisplay_orderは受け取らない。Collection自身のenabledと状態専用形は[Issue #115](#collection状態への拡張issue-115)に従う。対象変更行の任意enabled（Issue #103）と完全target_order（Issue #100）だけを例外として受け付ける。配下はtargets・sources変更配列とschedule変更オブジェクトを受け付ける。

## 保存と成功応答

既存のCSRF・Cookie形式・厳密JSON検査の後、ユースケースがセッション由来の所有者と入力を検証する。DBは本人の作成処理と共有するtransaction advisory lockを取り、所有Collectionの存在、更新要求記録、停止状態、版を調べる。同じ所有者の別Collectionに対する同一要求番号の競合も直列化する。

初回は所有者・ID・版一致・停止中を条件に本体4列、版、updated_atをUPDATEし、版を1増やす。指定された対象・情報源・Schedule変更も適用し、更新結果と要求記録を同じtransactionで確定し、片側だけ残さない。既存本体、配下設定、履歴を単一SQLで読む取得契約は維持する。将来の別の更新処理も版の増加を守る必要がある。

初回と同じ要求番号・同じ本文なら、元の保存結果を200で返す。入力一致はID・編集元版・本体4項目と、存在する場合の対象・情報源・Schedule変更を固定構造のJSONへ直列化したSHA-256で判定する。再送では版やupdated_atを更新しない。

```json
{"id":"01ARZ3NDEKTSV4RRFFQ69G5FAV","version":"2"}
```

versionはその要求が保存した版であり、最新の版を保証しない。別更新後の旧要求を再送しても、設定を元へ戻さず保存済み結果を返す。画面は200を確認したら編集を終え、詳細GETで現在値を読む。全応答はJSON・`Cache-Control: no-store`、Cookieの更新なし。作成要求記録・input_digestは変更せず、編集後の元の作成要求の再送も同じIDを返すだけとする。

## 競合・結果不明と再試行

新しい要求の版が古ければ409 update_conflict。入力を残して保存を止め、[編集画面](../画面仕様/コレクション本体の編集.md)で最新値を確認する。自動統合・強制上書きはしない。現在ONに対する通常設定要求は409 collection_not_stopped。同一要求番号のID/版/入力が異なれば409 update_request_conflictで、番号を勝手に交換して再送しない。

通信断・timeout・500・不正な成功応答は保存結果不明とし、本文・要求番号を保持して編集を止める。同じ内容で手動再試行する。最初の400/403と409 collection_not_readyは今回未保存と分かるため修正可能。結果不明後の再試行がこれらの確定拒否でも最初の保存済み可能性は消えず、元要求を維持する。認証済みで処理中の要求は後のログアウト・再設定でも完了し得る。

要求・下書きは画面メモリだけに保持する。離脱・再読み込み・認証状態変更で破棄した後は、詳細で現在値を確認する。新しい編集操作を旧要求の再試行とは扱わない。削除済みCollectionへの再送は404で、復活させない。APIの処理は10秒、画面の要求は15秒で打ち切る。

## エラー

| HTTP | error.code | 意味 |
|---|---|---|
| 400 | invalid_request | ID/要求番号/本文/版の形式、入力条件が不正 |
| 401 | unauthenticated | Cookie不正・欠落・重複、sessionなし |
| 403 | csrf_rejected | Origin欠落・不一致等 |
| 404 | not_found | 不存在、または他User所有 |
| 409 | collection_not_ready | 保存後のON対象またはScheduleが不足。全rollback |
| 409 | update_conflict | 取得後の先行更新、または条件付きUPDATEの不成立 |
| 409 | collection_not_stopped | 新しい要求の対象がON |
| 409 | update_request_conflict | 同じ更新要求番号に対して異なるID/版/入力 |
| 500 | internal_error | DB処理・commit確認等の失敗。版の上限超過も全rollback |

構造化ログは固定項目のみ。入力・要求番号・Cookie・生DBエラーを返したり記録したりしない。入力条件の案内は画面の固定文言を使う。DB権限・保存構造は[DB設計](../database-design.md#collection本体の編集issue-74)。

## WatchTarget追加・編集への拡張（Issue #78）

本体と対象名・任意の補足指示を最後の保存で一括確定する方式、新規対象のONと既存対象の状態維持は合意済み。本節は上記の更新契約への追加を示し、並べ替えは別の#100拡張まで含まない。

合意した拡張：既存PATCHへ対象変更を追加し、Collectionの版と更新要求番号を全体の保存で共有する。本体・対象・Collectionの版増加・要求記録を同じtransactionで確定する。既存の本人単位ロックと整合させ、同じ要求の再送で対象を重複作成しない。古い本体だけの要求形式とdigestを維持し、過去の成功要求の再試行も保持する。対象の省略を削除と解釈せず、情報源・有効状態・表示順を意図せず変更しない。

競合はCollection全体で検出し、対象変更後に古い本体編集を保存する場合も409とする方式に合意した。入力を保持し、最新値を確認して全体を編集し直す。対象変更だけを自動統合しない。以下のJSONと入力上限に合意し、子Issue #78で実装する。

### 対象変更の要求

既存の本体4項目・version・Idempotency-Keyに、任意のtargetsを追加する。targetsは全件置換でなく変更する行だけの配列とし、省略・空配列とも対象を変更しない。既存5項目の要求も引き続き受理する。

```json
{
  "name": "架空コレクション",
  "research_instruction": "",
  "initial_lookback_mode": "ai",
  "initial_lookback_days": null,
  "version": "3",
  "targets": [
    {"id": null, "name": "架空の新しい対象", "instruction": "新製品の発表を重視"},
    {"id": "01ARZ3NDEKTSV4RRFFQ69G5FAX", "name": "架空の既存対象", "instruction": "補足を変更"}
  ]
}
```

新規はid:null、既存は正規ULID。3項目を必須とし、null配列・未知/重複/欠落キー・重複する既存ID・型不正を拒否する。新規の有効状態と表示順はAPIが設定し、要求から受け取らない。既存IDのCollection所属を検証し、他CollectionのIDも存在を明かさず404とする。省略された対象の削除・変更は行わない。

入力条件：対象名は空白だけを拒否し1〜200 Unicodeコードポイント、補足指示は0〜10,000文字。既存本体と同様に空白・改行を保持し、NUL・不正Unicodeは拒否する。1要求の対象変更を最大20行、PATCH本文は1MiB以下とする。これはCollectionの登録総数上限ではない。画面は一度に1行追加し、保存前の新規行だけは取り消せる。保存済み対象の削除は追加しない。

初回／同一要求再送の成功は既存と同じ200、応答もid・versionを維持する。成功後は詳細GETで対象IDを含む現在値を読む。本体・対象・版増加・要求記録を同一transactionで保存し、変更行のどれかが不正なら全体を保存しない。再送は配列順を含む同じ要求本文を使い、既存の成功要求を変更しない。

## WatchTarget並べ替えへの拡張（Issue #100）

停止中Collectionの既存編集を拡張し、対象の追加・変更と最終表示順を同じPATCHで保存する。既存のContent-Type、UUID v4 `Idempotency-Key`、版、本文上限、認証・CSRF・成功応答を維持する。

### 追加フィールド

`targets` の新規行は、#100の並べ替え時に限り、既存の3項目へ `client_key` を追加できる。この値は小文字UUID v4で、同じ要求内で一意とし、Idempotency-Keyや保存後のWatchTarget IDとは別物である。既存IDの変更行にclient_keyは指定しない。target_orderなしの旧要求に新規行がある場合、従来どおり末尾へ追加する。

任意の `target_order` は、現在の保存済み対象の全IDと今回の全新規行を最終表示順で並べた完全列である。保存済み行は `{ "id": "<ULID>" }`、新規行は `{ "client_key": "<UUIDv4>" }` で指す。各要素はこのどちらか一方だけを持ち、重複を許さない。target_orderを付ける場合、新しい `targets` 行は全てclient_keyを持ち、その全キーがtarget_orderに一度ずつ含まれる。編集対象の既存行は従来のtargets配列で変更するか、省略して順序だけ変更できる。

```json
{
  "name": "架空コレクション",
  "research_instruction": "",
  "initial_lookback_mode": "ai",
  "initial_lookback_days": null,
  "version": "4",
  "targets": [
    {"id": null, "name": "新しい対象", "instruction": "", "client_key": "00112233-4455-4677-8899-aabbccddeeff"}
  ],
  "target_order": [
    {"id": "01ARZ3NDEKTSV4RRFFQ69G5FAX"},
    {"client_key": "00112233-4455-4677-8899-aabbccddeeff"},
    {"id": "01ARZ3NDEKTSV4RRFFQ69G5FAY"}
  ]
}
```

target_orderは現在の全保存済みIDと新規client_keyを漏れなく一度ずつ含む。配列自体の追加件数上限は設けず、従来のtargets変更行20件上限と本文1MiBを維持する。登録済み対象総数の上限を追加する意味ではない。空のtarget_orderは対象0件の場合だけ有効。

### 保存と互換性

既存本人単位transaction advisory lock namespace 18、Collection停止確認、全体version、`collection_update_requests`、同一要求digest/replayを再利用する。保存済み要求を照合してから現在版・対象集合を検証する。client_key/target_orderがない旧payloadの正規化JSONには新フィールドを出力せず、既存本体/targets/sources/schedule要求digestのバイト列と再送結果を維持する。order付き新要求は二つの追加値もdigestへ含める。成功応答は従来どおり `{"id":"<ULID>","version":"<decimal>"}` で、画面は詳細GETで新規IDを含む現在状態を再取得する。

所有者・版・現在の対象集合を照合し、対象変更/追加・順序更新・Collection versionの1増加・result_version付き要求記録を同一transactionで確定する。target_order付きの新規行は一時的な安全値でINSERTしてから完全列を適用し、疎なdisplay_orderの整数上限に依存して追加が失敗しないようにする。target_orderなしの旧要求は従来どおり末尾へ追加する。順序の意味上の現在列とtarget_orderが同じ場合、対象のdisplay_order/updated_atを更新せず疎な値や同値値を正規化しない。順序が変わるときは0始まり連番とし、値が変わる行だけdisplay_order/updated_atを更新する。PATCHの既存契約どおり、受理された新しい保存要求ではCollection versionが一度進む。旧成功要求を後から再送しても、表示順や設定を再適用しない。

構造不正・重複参照・新規keyの欠落/余剰は400 invalid_request。形式が正しいが現在の完全集合/版と合わない要求は409 update_conflict。targets内の既存IDがCollectionに属さない場合は従来どおり404 not_found。停止中でない場合は409 collection_not_stopped。失敗は本体/targets/順序/要求記録の全てをrollbackし、固定エラーで入力を保持する。新しいmigrationはAPIへ `watch_targets.display_order` のUPDATE列権限だけを付与する。target_orderは新規WatchTarget IDや状態を変更せず、ON/OFF・削除・有効化・生成は行わない。

## WatchTargetの有効状態変更（Issue #103）

既存の `PATCH /api/collections/{ULID}` の対象変更行へ、任意の `enabled` JSON booleanを追加する。Content-Type、UUID v4 `Idempotency-Key`、Collection version、owner lock namespace 18、認証/CSRF、200の `id`/`version` 応答、1MiB本文上限を維持する。

既存対象の状態だけを変更する行も従来どおりの `id`・`name`・`instruction` を持ち、`enabled` は省略可能とする。省略時はDBの現在値を保持する。falseは必ずJSONへ出力し、null・文字列・数値等は拒否する。新規 `id:null` 行は `enabled` を指定できず、既存の保存契約に従いONで作成する。既存行の所属は現行PATCHと同じ所有者404/Collection条件で検証する。targets変更行上限20は状態変更を含む合計であり、登録総数上限ではない。

```json
{
  "name": "架空コレクション",
  "research_instruction": "",
  "initial_lookback_mode": "ai",
  "initial_lookback_days": null,
  "version": "8",
  "targets": [
    {"id": "01ARZ3NDEKTSV4RRFFQ69G5FAX", "name": "架空の対象", "instruction": "", "enabled": false}
  ]
}
```

## 保存と互換性

状態は対象名/指示、情報源、Schedule、target_order、本体と同じ既存PATCH要求に含める。省略enabledはomitemptyにより正規化JSONから省略する。既存要求構造体のフィールド順と旧targets/client_key/target_order/sources/schedule marshal形を維持し、falseは `*bool` 等の明示値で出力して0値省略を避ける。enabledなしの過去payloadは既存digestと同一key成功replayを維持し、古い成功要求は後続のON/OFFを元へ戻さない。

本人lockと保存要求照合を先に行い、停止状態・全体version・ID所属/集合を検証後、本体・変更対象の内容/任意enabled・新規ON対象・情報源・Schedule・順序・版増加・要求記録を同一transactionで確定する。省略された対象/状態は変更せず、ON/OFF切替だけでは配下情報源を変更/削除しない。同じ要求で明示編集された情報源は既存の一括保存契約どおり反映する。全OFFの停止中Collectionは保存できる。有効CollectionのPATCH拒否とCollection有効化時の有効対象/Schedule条件は維持する。いずれかの失敗で全rollbackし、応答不明の再送は同key同本文とする。

不正enabledの型、既存行以外への指定、重複キーなどの構造不正は `400 invalid_request`。版不一致は既存の409 `update_conflict`、所有外IDは現行どおり404、Collection稼働中は409 `collection_not_stopped`。UPDATE権限はmigration 16で `watch_targets.enabled` 列だけを追加し、Downで同列だけを戻す。他の既存編集/表示順権限は維持する。

## 情報源追加・編集への拡張（Issue #18）

代理判断により、本体・対象と情報源の一括保存を採用する。既存本体5項目と任意targetsに、独立した任意sources変更配列を追加する。省略・空配列は変更なし、nullは拒否。例：

```json
"sources": [
  {"id": null, "watch_target_id": "01ARZ3NDEKTSV4RRFFQ69G5FAX", "name": "架空の公式サイト", "url": "https://example.com/news", "instruction": "発表を重視"}
]
```

各行はこの5項目を必須とし、未知/重複/欠落キー・型不正を拒否する。idは新規null・既存正規ULID、watch_target_idは保存済み対象の正規ULID。情報源IDの重複を拒否し、情報源の対象間移動は認めない。対象が所有Collectionに所属すること、既存情報源が指定対象に所属することを確認し、不存在・他Collection・他User・別対象は同じ404。未送信情報源は維持する。新規対象と情報源の同時作成は扱わず、対象保存後に情報源を追加する。

表示名と補足指示は対象と同じUnicodeコードポイント・空白保持・NUL拒否条件で200/10,000文字。URLは[正本の入力条件](../product-definition.md#停止中collectionの情報源追加編集issue-18)に従い、Go net/urlの解析に加えて絶対HTTP/HTTPS・authority構文・ASCIIホスト・ポート・不正%・空白等を検証する。URLをtrim/正規化せず保存する。userinfoを構文で拒否するが、クエリやパスに埋め込まれた秘密の意味判定は行わない。画面では認証情報を含めない入力を案内する。名前の大文字小文字・末尾スラッシュ等も維持し、重複を許可する。ページ取得・DNS照会を行わない。

情報源の追加/編集/削除は1要求あたり合計20変更行、対象は従来の20変更行、本文は合計1MiB。削除は#106の任意delete_source_idsで指定し、未指定/空は維持。sourcesをtargetsの後にomitemptyでdigest固定構造へ追加し、sourcesなしの本体/対象要求のdigestバイト列を維持する。配列順を含む同一本文・番号で再試行する。保存済み要求の照合は状態/版/配下所属の再更新より先に行い、後続更新後の旧成功要求は元結果を返すだけとする。

本人単位transaction advisory lockを共有し、本体条件付き更新・対象変更・情報源追加/編集・全体版1増加・要求記録を同一transactionで保存する。情報源編集だけでも全体版を増やし、旧本体/対象要求からの古い版保存は409とする。どの段階の失敗も全rollback。成功応答・認証/CSRF・所有者404・競合/結果不明/再試行契約は既存と同じ。履歴・snapshot・要求記録の過去digestは変更しない。

解析資料：[Go net/url](https://pkg.go.dev/net/url#Parse)、[URLのユーザー名](https://developer.mozilla.org/en-US/docs/Web/API/URL/username)。これらのパーサーを使うだけで入力条件やSSRFを保証するものではない。

## 情報源削除への拡張（Issue #106）

既存 `PATCH /api/collections/{ULID}` に任意の `delete_source_ids` 配列を追加する。要素は保存済みInformationSourceの正規ULID文字列。省略または空配列は変更なし、null・不正/重複IDは `400 invalid_request` とし、sources配列からの未送信行削除はしない。

`delete_source_ids` はsourcesの追加/編集と同じ保存単位で処理する。source変更（sources行と削除ID）の合計を従来の1要求20変更行以内、targets変更を別に20行以内、本文1MiB以下に保つ。IDは一つの要求で重複できず、同一IDをsources編集行と削除配列へ同時に指定した場合は400。対象間移動は禁止。delete_source_idsに対象WatchTarget IDは送らない。IDから情報源の親WatchTargetを解決し、その親がpathの本人Collection配下なら、そのCollection内のどのWatchTargetに属する情報源も削除できる。情報源/親WatchTargetが不存在、path Collection外または他User所有なら同じ404とする。情報源の親移動は引き続き禁止する。

要求記録の同一key/digest照合は現在のCollection状態/版/情報源所属確認より先に行う。旧成功の追加/編集要求再送は保存済み結果だけを返し、その要求で情報源を再作成・更新しない。削除後に古い成功要求を再送しても現在の設定を戻さない。新しい要求では停止状態・全体版・所属を検証し、本体・対象状態/順序・source追加/編集/削除・Schedule・version増加・request記録を同じowner lock namespace 18のtransactionで確定する。どの処理段階の失敗も全rollback。保存成功後の応答喪失は同一key・同一本文の再送で解決し、下書きは結果不明/競合中に保持する。

InformationSourceのDELETEは現在設定だけに適用する。WatchTargetは残し、GenerationJob/Attempt/Report/input_snapshotと履歴内source_id・名称・URL・本文は変更せず保持する。現在information_sourcesと履歴source_idに外部キーを追加しない。停止中Collectionであればqueued/running Jobの存在を理由に配下source削除を拒否しない。DELETE権限はmigration17でinformation_sourcesだけに追加し、Downではその権限だけを戻す。即時DELETE API、確認dialog、Collection/WatchTarget/Schedule削除、生成/外部取得は追加しない。

例：

```json
{
  "name": "架空コレクション",
  "research_instruction": "",
  "initial_lookback_mode": "ai",
  "initial_lookback_days": null,
  "version": "8",
  "delete_source_ids": ["01ARZ3NDEKTSV4RRFFQ69G5FAX"]
}
```

## Schedule追加・編集

任意の `schedule: {"id": null, "cron_expression": "0 7 * * *"}` で追加、既存ULIDのidで編集する。キーはこの2つだけで必須、重複・未知キー・型不正を拒否する。省略は変更なし。schedule:null、空式による削除は受け付けない。既にScheduleがあるCollectionへのid:null追加は409 update_conflict、別Collection/不存在のSchedule idは404。既存全体版・本人lock・要求番号・原子的保存を共有する。省略時のdigest直列化は従来と同じで、旧保存済要求の再送は変更しない。

日本時間（Asia/Tokyo）固定、5欄は分0–59・時0–23・日1–31・月1–12・曜日0–7（0/7は日曜）。数値、*、カンマ列挙、昇順範囲a-b、*/n・a-b/nを受理する。nは1以上かつ各欄の最大値以下。数値は先頭0可。秒、年、TZ指定、alias、英語名、?・L・W・#、数値単体/n、逆順範囲、空要素は拒否。256 ASCII文字以内、半角space/tabで5欄を区切り、前後/連続space/tabは許容し入力のまま保存する。改行・他の空白は拒否する。未変更の保存済式は再検証しない。実在日の有無・次回予定はこの構文検証では判定しない（例: 2月31日は受理）。

将来#19の共通契約：分・時・月はすべて一致。日または曜日の欄が*で始まる場合（*/nを含む）は日と曜日をAND、それ以外で両方指定時はOR。stepは各欄の範囲内でのみ進め、経過時間間隔ではない。[Vixie cronの一次資料](https://man.openbsd.org/man5/crontab.5)に沿う限定構文として、依存追加なしのGo/TS validatorと共通fixtureで検証する。#19の時刻計算実装はこの契約を再利用して検証する。

例：`0 7 * * *` は毎日7時、`0 7,19 * * *` は毎日7時と19時。祝日除外なし。保存時にJobを作らず、既存scheduled_at/input_snapshot/Reportも変えない。Scheduleを含め本文合計1MiB、既存の対象20変更行・情報源20変更行を維持する。

## Schedule削除への拡張（Issue #109）

既存PATCH末尾に任意の `delete_schedule_id`（保存済みScheduleの正規ULID文字列）を追加する。省略は維持、null・空文字・不正形式は400。`schedule` と同時指定は追加/編集/IDの一致にかかわらず400とし、1件のScheduleへの相反する操作を拒否する。既存schedule:null/空cron拒否と本文1MiB制限は維持する。例：`"delete_schedule_id": "01ARZ3NDEKTSV4RRFFQ69G5FAX"`。

所有者Collectionを読み、旧要求key/digest照合を停止・全体version・現在所属確認より先に行う。旧成功追加/編集の再送は元結果だけを返し、削除済み行を再作成しない。新規要求は本人lock namespace18・停止・版を確認し、Schedule IDとpath Collection IDの両方を条件にDELETEする。不存在/別Collection/他Userは同じ404。削除と他の明示編集・版1増加・要求記録は同一transaction、失敗は全rollback。

正規化JSONの末尾omitemptyで旧payload/digestを保持する。migration18でAPIへcollection_schedules DELETEだけを付与し、DownはDELETEだけを戻す。queued/running Jobの存在では停止中の削除を拒否せず、全履歴・既存予定時刻と現在の対象/情報源を維持する。独立DELETE API・空欄による暗黙削除・Collection有効化・生成は追加しない。

## WatchTarget削除への拡張（Issue #112）

末尾omitemptyの任意 `delete_target_ids`（保存済み対象の正規ULID配列）を追加する。省略/空は維持、null・不正/重複ID、同IDのtargets編集、削除対象へのsources追加/編集、target_orderへの削除ID列挙は400。targets追加/編集と明示削除の合計を1要求20行とし、sourceの明示変更20行・本文1MiBを維持する。CASCADEする子情報源数を登録総数制限にはしない。

target_order指定時は削除後に残す全保存済みIDと新規client keyを指定する。未指定時は残存行の順序を保持する。削除対象配下のsourceをdelete_source_idsにも明示する要求は許可し、明示source削除を先に行ってから対象を削除する。削除対象への情報源編集は拒否し、残す対象への情報源変更やSchedule変更は同じ保存へ含められる。例：`"delete_target_ids": ["01ARZ3NDEKTSV4RRFFQ69G5FAX"]`。

既存本人lock namespace18、要求記録照合→停止/全体版→現在所属・順序を確認し、明示source削除→所属限定対象DELETE/CASCADE→残存対象/新規対象・source等の明示編集/最終順→版/要求記録を同一transactionで確定する。対象とpath Collection IDの両条件を必須にし、他者/別Collection/不存在は同じ404。順序は残存集合で判定し、削除行の大きなdisplay_orderを新規追加へ引き継がない。旧成功追加/編集/並べ替えの再送は元結果だけを返し、削除後に復活させない。どの失敗も全rollback。

migration19はwatch_targets DELETEだけを付与し、Downもその権限だけを戻す。停止中ならqueued/running Jobがあっても削除可能。対象削除だけではCollection/Scheduleを削除せず、他の明示変更がない設定と全生成/Report履歴・履歴ID/本文を維持する。独立DELETE API・確認dialog・Collection有効化/削除・生成は追加しない。

## Collection状態への拡張（Issue #115）

同じPATCHで二つの要求形を扱う。既存の本体5必須項目＋配下変更へ任意 `enabled` JSON booleanを加える通常要求と、`{"version":"1","enabled":false}` の2項目だけの状態専用要求である。enabledの省略は維持、null/文字列/数値は400。状態専用形へ他項目を加える場合は既存本体5項目も必要で、部分的な通常要求にはしない。未知/重複/不正JSONと1MiB制限を維持する。

状態専用要求はON/OFFどちらの現在状態でも使い、通常設定を読んで書き戻すことなく状態・版/更新日時・要求記録だけを保存する。通常要求は従来どおり現在OFFの場合だけ許可し、同じtransactionで本体/配下変更後に任意状態を反映する。現在ONの通常要求はenabled:falseを付けても409 collection_not_stoppedとし、まず状態専用要求でOFFを確定する。新しい要求は同値状態でも全体版を1だけ増加する。

enabled:trueでは保存後の現在設定にON対象とScheduleが各1件あることを同じtransactionで検査する。不足時は409 collection_not_readyで全rollbackし、下書き修正が可能な確定拒否として扱う。未変更の旧値を正規化/修復する追加条件は設けず、新規/変更cron等の既存検証は維持する。falseではON条件を求めない。状態切替も既存owner lock namespace18・全体version・要求記録を共有し、key/digest照合を現在状態/版/ON条件より先に行う。旧成功状態要求の再送で再切替/再更新をせず、元id/result_versionだけを返す。

正規化の末尾にomitemptyのenabledと、状態専用形を区別する内部state_onlyマーカーを追加し、旧要求のJSON順/digestを保つ。state_onlyはwireでは受け付けない。所属404・認証/CSRF・update_conflict/update_request_conflict・結果不明の同key同本文再送は既存契約を使う。migration20はcollections.enabled列UPDATEだけを付与し、Downで同列だけを戻す。新要求表・Job生成・前回成功時刻更新・次回時刻計算は追加しない。
