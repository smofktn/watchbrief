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

## 権限と検証

watchbrief_workerをAPIから分離したNOLOGINの最小権限ロールとして管理用の明示準備で作る。新規bootstrapでも同じ準備SQLを使う。通常起動/migrationでrole/passwordを作成・上書きしない。migration22はWorkerだけへJob SELECT/UPDATE(status)、Attemptの必要列SELECT/INSERT、既存整合性triggerが必要とするCollection(id,user_id)とReport(id,generation_attempt_id,updates_started_at)のSELECTを付与する。現在設定のUPDATE、認証表、Report本文、Job INSERT/DELETEや履歴修正は許可しない。Downは追加権限だけを取り消す。

隔離検証だけで架空のLOGIN/資格情報を用意し、実Worker接続・権限拒否・Down/Up、同ID/異ID並列、同Collection直列/別Collection独立、ロック競合、未来Job/OFF、完了済み再送、rollback/commit不明再照合、元入力/Report履歴/秘密/通常DB状態不変と専用環境除去を確認する。APIの既存GETから状態が読めることも照合する。

## 後続へ残すこと

SchedulerのJob作成/snapshot builder・cron時刻計算/有効化後の次回予定からの起動、Worker本体の生成/Report保存・heartbeat・停止監視は後続子Issueで接続する。timeout/heartbeatの具体値、プロバイダー、外部取得をこの基盤で決定しない。#19全体完了・実生成成功・通常DB/AWSで動作確認済みとは扱わない。
