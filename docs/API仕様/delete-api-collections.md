# Collection削除（Issue #118）

採用済みの物理削除・稼働中Job拒否・履歴保持を具体化する実装契約。画面は[削除確認](../画面仕様/コレクションの削除.md)、業務要件は[正本](../product-definition.md)。設計記録と動作確認はIssue/PRに残す。

## リクエストと応答

`DELETE /api/collections/{正規ULID}`。既存の認証Cookie・同一Origin/CSRF検証を使い、認証後に本人所有を再確認する。`Content-Type: application/json`、小文字UUID v4の `Idempotency-Key` を1個必須とする。本文は `{"version":"1"}` だけで、versionは既存の正のbigint文字列。重複/未知フィールド、null、型違い、不正UTF/Unicode、末尾JSON、1MiB超を400とする。

成功は204空本文・no-store。同本人/同key/同対象/同版の成功再送は対象消滅後も204。保存済みkeyの内容違いは409 `delete_request_conflict`。新要求で他者/不存在/削除済みは同じ404 `not_found`。版違いは409 `delete_conflict`、queued/running Jobありは409 `collection_has_active_jobs`。未認証401、その他内部障害500 `internal_error`。エラーレスポンス/ログに入力・ID・SQL・秘密を含めず固定メッセージと安全な操作名だけを使う。

## 原子性と再送

作成/設定/状態/順序と同じ本人単位advisory lockを取得し、成功要求記録を存在確認より先に照合する。新要求は本人CollectionをFOR UPDATEし、版照合と稼働中Job確認後、要求記録と親DELETEを一つのRead Committed transactionで確定する。ON/OFFは削除可否の追加条件にしない。

Collection行のFOR UPDATEと既存Job FK挿入のKEY SHAREが競合する。Job側が先ならロック待機後の新しいSQL snapshotでqueued/runningを検出し拒否、削除側が先ならJob挿入は削除確定後FK違反となりJobを残さない。未実装Schedulerそのものの動作確認とは区別する。

現在のSchedule/Target/SourceはFK CASCADE。完了Jobのcollection_idだけを既存FK SET NULLとし、その他のJob/Attempt/Report/snapshot/本文/履歴IDと、残存Collectionの前回成功時刻を変えない。削除したCollection自体の現在行は保持しない。旧作成/更新/順序/状態の再送で復活させない。本人履歴は日付別/Reportから引き続き閲覧でき、現在Collection前提の履歴APIは404になる。

要求記録は本人とkey、対象ID（CollectionへのFKなし）、期待版、正規化入力のSHA-256だけ。作成要求記録と同様に期限削除は追加しない。DELETEの成功判定ができない通信/500/タイムアウト/不正成功応答では同一key/本文を保持して再送する。版競合は最新値の再取得後に再確認し、新keyで操作する。
