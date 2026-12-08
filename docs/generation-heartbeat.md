# GenerationAttempt heartbeatの更新基盤（Issue #142）

## 位置付け

#19の後続小範囲。既存Claimが開始した`running` Attemptのheartbeatを、Workerの最小権限で更新する内部経路を用意する。Domain model/system designですでに記録するheartbeatの要件へ接続するが、実Workerの常駐処理や監視判定は追加しない。

## 契約

- usecaseはAttempt IDと注入clockを受け取る。時刻をUTC/microsecondへ正規化し、不正なID、zero/out-of-range time、キャンセル済みcontextは固定エラーにする。
- DBはAttempt IDが存在し`running`で、入力時刻が`started_at`以降の場合だけheartbeatを更新する。DB上の値を小さく戻さないよう`GREATEST(existing, requested)`を使う。
- 同じ時刻の再送、または保存済み値以下の再送は、Attemptが引き続き`running`なら成功として扱う。DB commit応答が不明な場合に同一時刻で再試行でき、後から保存済みの値を巻き戻さない。
- Attemptが存在しない/終端済み、または入力時刻が開始時刻より前なら固定エラー。DBエラー・0行更新も原因・入力を含めず固定エラーへ写像する。
- DBの単一UPDATEがAttempt rowをロックし、Report成功確定と同じAttempt行上で直列化する。Heartbeat経路はJob状態を変更しない。既存の整合性triggerがJob/Attemptの整合を検査する。

## 権限・対象外

Migration22/24でWorkerに付与済みのAttempt列SELECT/heartbeat UPDATE権限を再利用し、新しいschemaやgrantは追加しない。Report、Job、Collection設定、認証・Historyを変更しない。

このIssueは単発の更新プリミティブまで。Worker loop/process起動、呼出間隔、timeout、停止監視の判定・周期・失敗確定、AI/provider、外部取得、Scheduler tick、AWS/通常DBを対象外とし、それらの値・方式を選ばない。

## 最初の正常系と確認

専用DBで実Worker接続からClaim後のAttemptを更新し、Attemptだけのheartbeatが指定時刻以上へ進み、Job/Report/設定/他Attemptが変わらないことを確認する。さらに同一時刻再送、より古い時刻の巻き戻り防止、新しい時刻への進行、開始時刻より前の拒否、終端後の拒否、DB応答不明後の同一要求再送、最小権限、既存API/Chromium回帰を確認する。通常DB/AWSへ適用しない。

## 未決事項

heartbeat呼出間隔、timeout閾値、停止監視が古いheartbeatを失敗へ確定する方法/周期、DB障害中の監視動作は#7/#19の後続設計に残す。これらをこの保存基盤の実装から推定しない。
