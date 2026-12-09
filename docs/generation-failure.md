# Report保存前の既知失敗保存（Issue #145）

## 担当範囲

[正本](product-definition.md#エラーハンドリングの基本方針)の既知失敗保存を、内部usecase/adapterへ接続する。呼出元が既に判明させた `ai_error`、`invalid_output`、`unexpected_error` だけを受け取る。分類の技術判定や外部処理は実装しない。`persistence_error` は既存[成功保存経路](generation-result-save.md)、`timeout`/`worker_interrupted` は後続の判定設計へ残す。これは既存6分類を変更する仕様ではなく、今回接続する経路の限定である。

## 保存・再送の契約

- Job ID/Attempt ID/分類と注入時計を受け取り、正規ULID・3分類・context/Store・zero/範囲外時刻を検証する。時刻はUTC/microsecondへ正規化。失敗は入力・SQL・原因を含まない固定エラー。
- 成功保存と同じAttempt→Job順の行ロックで所属と状態を照合する。Job/Attempt両running、Reportなし、終了時刻が保存heartbeat/開始時刻以降であることを確認する。
- Attemptのstatus=failed、failure_type、finished_at、heartbeat_at=finished_atとJob failedを同一transactionで保存する。Reportを作らず、設定・snapshotを変更しない。途中失敗は全rollback。
- 同Job/Attemptが同じ分類で既にfailedなら保存済み失敗の確認として成功し、時刻や理由を変更しない。再送時に注入時計が進んでも元の時刻を維持する。別分類、成功済み、所属不一致、不存在は拒否。再送成功は生成処理の再実行を許可しない。
- commit応答不明は固定エラー。呼出元は同Job/Attempt/分類を保持して再送し、保存済み状態を照合する。DB不通で失敗保存もできない場合は固定エラーを呼出元へ返す。DB外プロセスログ・監視接続は後続で扱い、この段階で実装済みとはしない。

## 権限と確認

既存WorkerのUPDATE権限を再利用し、明示migration25で再送照合用のAttempt.failure_type SELECTだけを追加する。DownはそのSELECTのみ取消し、APIや他列の権限を増やさない。通常起動へmigrationを混ぜない。

専用DBの実Worker接続で3分類、並列/冪等/別分類再送、unknown/ID不一致/古い時刻、途中SQL失敗rollback・実commit後ack喪失再送、heartbeatと成功確定の両順序/競合、以後heartbeat/成功の拒否を確認する。Job/Attempt以外・Report配下・設定の不変、最小権限Down/Up、既存API/Chromium、秘密非混入・通常DB状態不変・専用資源除去も確認する。

## 後続・未決

Worker loop、外部AI/取得、Markdown生成、技術的失敗判定、timeout/heartbeat周期、停止監視方式、DB外ログ入口、通常DB/AWS適用は含めない。#19全体は未完了。
