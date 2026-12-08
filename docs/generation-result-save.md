# 生成結果の原子的な保存（Issue #139）

## 位置付け

#19で採用済みの「成功したAttemptにはReportが1件あり、Report一式とJob/Attemptの成功を同一transactionで確定する」を、既存のclaim基盤へ接続する内部契約。ここで扱う入力は、後続のWorkerが検証とMarkdown組立を済ませた生成結果である。このIssue自体ではAI応答、外部取得、検証規則、常駐Workerを実装・採用しない。

## 入力と責務

usecaseはJob ID、Attempt ID、Report一式のIDと構造化データ、組立済みMarkdown、更新確認開始時刻、注入clockを受け取る。Report配下には対象別結果、事実、情報源、事実と出典の対応、情報源取得失敗を含める。入力はworker側で既にsnapshotに照らして検証済みである前提とし、永続化境界ではID形式、時刻、親子参照、事実と同一対象の出典関係などDB制約へ委ねない条件を検査する。自由文・URL・Markdownはエラーやログへ展開しない。

この処理は既存Claimから返されたAttempt IDを使う。Workerはcommit応答が不明なときも同じAttempt IDとReport配下すべてのIDで照合し、別IDへ切り替えない。これらのIDは再試行中に変わらないよう呼出元で保持する。

## 成功確定

1. Attempt、Jobの順にtransaction内で同じ`status`値を書き戻して行ロックを取得し、同じJobへ属し双方が`running`であることを確認する。Workerの列単位UPDATE権限を広げずに直列化するための更新で、状態値自体は変えない。Attemptの開始時刻とJobの予定/登録時刻も読む。
2. `updates_started_at <= started_at <= finished_at`、`finished_at >= heartbeat_at`、登録時刻以前にAttemptが開始されていないことを確認する。Report配下の行を固定順でINSERTする。
3. Attemptを`succeeded`、Jobを`succeeded`へ変更し、Attemptのheartbeat/finishedを確定時刻にそろえる。
4. Commitし、遅延制約triggerで成功AttemptとReportの1対1、Job/Attempt状態一致、入力・履歴整合を最終検証する。

同じAttempt ID/Report IDが再送された場合、既存成功を再利用して重複保存しない。commit応答不明なら別read transactionでAttemptとReport IDを照合し、同じIDの成功済み結果なら成功として返す。既存成功と異なるReport ID、失敗済みAttempt、停止監視等で既に終端化されたJob/Attemptは成功へ戻さず固定エラーとする。これにより成功保存と将来の停止監視は同じAttempt row lockで競合を直列化できる。

Report、配下の構造化行、Attempt/Jobの状態更新のどこかが失敗した場合は成功transaction全体をrollbackする。commit応答不明なら先に結果を再読込し、同じReport IDの成功が確定済みなら成功として返す。それ以外は別transactionで両方がまだ`running`の場合に限りAttempt/Jobを`failed`、`failure_type=persistence_error`、Attemptのheartbeat/finishedを注入時刻として確定する。時刻が最後のheartbeatより前なら状態を変更しない。別transactionも失敗した場合は固定エラーを返す。失敗原因の記録を含む構造化ログの配線は、秘密/入力を除外する#7の後続作業で扱う。

## DB権限

Worker roleへReport本体と配下テーブルの必要列INSERT、Attemptの最小列UPDATE（heartbeat/finished/status/failure_type）と完成時刻比較用のheartbeat SELECT、既存Job status UPDATEだけを追加する。既存のSELECT/claim権限は維持し、設定、認証、Report本文の読取API境界、DDL、削除・再割当は付与しない。新規DBと既存DBのrole準備は既存の明示手順を使い、LOGIN資格情報をmigrationで作成・変更しない。追加権限だけを撤回するDownと、実Worker roleでのDown/Up検証を含める。

## 最初の確認と範囲外

合成の検証済み入力を専用DBへ渡し、queued→runningのClaim後に、Report一式とJob/Attempt succeededが同時に読み出せる正常系を先に通す。重複送信、異なるID、対象外出典、時刻境界、子行INSERT失敗後の全rollbackと`persistence_error`確定、成功/終端状態との競合、最小権限、既存Report/API履歴不変を単体/raceと隔離DBで確認する。既存Report GETで保存したMarkdownが取得できることも確認する。

このIssueではAI/provider、公開URL取得、SSRF対策、構造化出力検証とMarkdown builder、常駐Worker/プロセス起動、tick、heartbeat定期更新、timeout値、停止監視の周期、外部サービス/AWS/通常DBを扱わない。#19全体は未完了のままとする。
