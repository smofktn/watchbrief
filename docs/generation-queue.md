# PostgreSQLによる生成Jobの待機キュー

## 採用理由と担当範囲

利用者からUX・テスト容易性・実装コストを優先して方式判断を委任され、既存PostgreSQLのGenerationJobを待機キューとして採用した。追加サービスは設けず、既存の4状態と保存済み履歴を維持する。取り出し/排他/復旧はアプリ側の責務、DB負荷と運用は継続確認する。外部サービス/AWS/通常DB適用はこの採用に含めない。

本書は内部キューの契約、[正本](product-definition.md)は業務要件、[状態遷移](domain-model.md)と[DB設計](database-design.md)はデータ整合性を担当する。採用経緯・実測結果・時点headは#7/#19と各子Issueへ置く。

## 実行開始の最初の基盤（Issue #124）

Workerが生成したAttempt ID（正規ULID）を1回のclaimの識別子として持つ。新しいclaimは、現在時刻までに予定/登録済みのqueued Jobをscheduled_at/id順に探し、同Collectionにrunningがある場合は取得しない。CollectionがOFFでも既存queuedは処理する。外部HTTP/手動生成APIやプロセス起動は追加せず、内部usecase/adapterと隔離検証でqueued→runningを通す。

1. Attempt ID単位transaction advisory lock（hashtextextended、namespace19、generation-claim接頭辞）で同ID要求を直列化し、保存済みclaimを先に照合する。同IDがrunningなら元のJob/snapshot/開始時刻を返す。完了済みなら再実行へ戻さず固定の完了済みエラーとする。
2. queued候補のCollectionを先頭Jobのscheduled_at/id順に読み、Collection単位transaction advisory lock（同namespace、generation-collection接頭辞）をtry-lockする。他claimが使用中なら待たず次Collectionを探す。設定UPDATE権限が必要なCollection行ロックは使わない。
3. lock取得後の別SQLの新しいRead Committed snapshotでrunningがないことを再確認し、最初のdue queued行をFOR UPDATE SKIP LOCKEDで取得する。競合で候補が消えた場合は次を調べる。Job行のロック/UPDATE以外に現在設定を変更しない。queuedのCollection FKと既存制約は保持する。
4. Jobをrunningへ変え、Attempt番号1/status running/started_atと同じheartbeat_atをINSERTして同一transactionでcommitする。元のJob入力/名前/所有者/予定/登録時刻は変えない。候補なしは正常。DB/commit失敗は原因や入力を含まない固定エラー。同じAttempt IDによる結果照合が可能なため、callerは不明結果でIDを替えない。

成功claimの再送は元の実行開始を示し、追加実行の許可ではない。Workerは同じIDの実行を並行開始しない。claim後の継続的な生存/成功・失敗確定は後続Worker/監視の責務で、最終書込時にもrunningの照合が必要。取り出したsnapshotは私有データとして扱い、ログへ展開しない。時計はusecaseへ注入し、UTC/microsecondに揃えて試験可能にする。

## 生成入力の構築（Issue #127）

`domain.BuildGenerationSnapshot` は現在設定の値から生成入力だけをJSONへコピーする純粋な内部builderとする。[予定Job保存基盤](generation-enqueue.md)が同一transactionで取得した設定を渡し、検証済みJSONとJobを一括保存する。builder単体はCollectionの稼働可否、予定、所有者、設定の読取整合性を判定せず、Jobも作らない。

schema_versionは整数1、research_instruction、initial_lookback_mode、initial_lookback_days、targetsを出力する。aiのdaysはnull、days指定は1〜365とする。有効対象だけをdisplay_order/id順に並べ、id/name/instruction/display_order/sourcesを持つ。sourcesはid/name/url/instructionだけをID順でコピーし、0件は空配列とする。同じURLの別情報源、同値・疎なdisplay_orderを許し、入力の値・順序を変更しない。Collection名はJob列の担当で、現在CollectionのID/name/version/enabled、Schedule/cronをJSONへコピーしない。既存fixtureの付加キーや保存済みsnapshotを変換・書換えしない。

有効対象0件、対象/情報源の不正・重複ID、既存設定条件に合わない名前/指示/URL/lookbackを固定 `ErrGenerationSnapshot` で拒否し、部分JSONを返さない。停止対象の内容は生成へ渡さないため検証対象から除く。20行という設定更新1要求の上限を登録総数上限へ転用しない。生成したバイト列は元スライス/日数ポインターを共有しない。自由文やURLへ入力された秘密の自動検出は保証せず、入力/JSONをログに展開しない。URL検証は保存文字列の構文確認だけで、DNS/取得/SSRF対策は#20の責務である。

最初の正常系は架空設定→有効対象のJSON構築→元設定変更後も構築済みJSON不変。DB・外部通信なしの単体/raceで順序、Unicode/長さ・日数境界、不正/重複、空情報源、同URL、多数対象、許可項目だけの出力を確認する。Job保存とclaimへの入力引渡しは[#130](generation-enqueue.md)で接続し、実Workerの生成/Report保存は後続に残す。このbuilderだけで保存や実生成の成功を主張しない。

## 権限と検証

watchbrief_workerをAPIから分離したNOLOGINの最小権限ロールとして管理用の明示準備で作る。新規bootstrapでも同じ準備SQLを使う。通常起動/migrationでrole/passwordを作成・上書きしない。migration22はWorkerだけへJob SELECT/UPDATE(status)、Attemptの必要列SELECT/INSERT、既存整合性triggerが必要とするCollection(id,user_id)とReport(id,generation_attempt_id,updates_started_at)のSELECTを付与する。現在設定のUPDATE、認証表、Report本文、Job INSERT/DELETEや履歴修正は許可しない。Downは追加権限だけを取り消す。

隔離検証だけで架空のLOGIN/資格情報を用意し、実Worker接続・権限拒否・Down/Up、同ID/異ID並列、同Collection直列/別Collection独立、ロック競合、未来Job/OFF、完了済み再送、rollback/commit不明再照合、元入力/Report履歴/秘密/通常DB状態不変と専用環境除去を確認する。APIの既存GETから状態が読めることも照合する。

## 後続へ残すこと

予定Jobの原子的保存は[#130](generation-enqueue.md)、指定候補分とのSchedule接続は[#136](generation-enqueue.md)、検証済み結果のReport/成功状態保存は[#139](generation-result-save.md)、Attempt heartbeatの単発更新基盤は[#142](generation-heartbeat.md)へ接続した。cron時刻計算/有効化後の次回予定からのScheduler起動、Worker本体の生成・定期heartbeat・停止監視は後続子Issueで接続する。timeout/heartbeatの具体値、プロバイダー、外部取得をこの基盤で決定しない。#19全体完了・実生成成功・通常DB/AWSで動作確認済みとは扱わない。
