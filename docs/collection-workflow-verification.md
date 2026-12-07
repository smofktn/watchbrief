# 設定と保存済み履歴の横断受入確認

## 目的と境界

Issue #18の採用済み設定操作と保存済み履歴閲覧を、正本・API/画面契約・実装・既存隔離試験で照合する。[プロダクト仕様](product-definition.md)が業務要件の正本、[API一覧](API仕様/README.md)と[画面一覧](画面仕様/README.md)が操作契約、本文書は検証範囲と再実行手順を担当する。結果・実行head・検査件数・マージ時点はIssue/PRへ残す。

本人ログイン→設定の作成/編集/状態変更→現在設定と保存済み履歴の表示→確認付き削除後の履歴保持を最初の正常系とする。現在設定と過去の入力snapshotを分け、Collection削除時の完了Job.collection_idのNULL化だけを履歴不変の例外とする。queued/runningのあるCollectionは削除しない。

## 確認計画

既存の専用Make入口を使い、使い捨てCompose project/volume・架空データ・Chromiumを1 modeずつ逐次実行する。Collection状態、対象/情報源/Schedule削除、対象順序/ON-OFF、Home、日付別、Collection別、Report追加取得、Markdownを照合する。直前に完走した確認はruntime/helper差分がない場合に限って同じ実装の根拠として対応付ける。新しいruntimeテストを文書変更へ合わせて重複追加しない。

専用DBの既存制約・所有者/認証・CSRF・権限のDown/Upとlatest復元、並列再送/版競合/rollback、履歴比較、PC/狭幅/キーボード・障害復旧・結果不明再送・遅延応答破棄、ログ秘密非混入と専用環境除去を各担当modeで確認する。失敗時は採用済み契約へ戻り、実装と試験期待のどちらが違うかを判断して必要な修正/再試験を行う。

## 確認済みと未確認の区別

画面/HTTP・使い捨てDBで確認した挙動、文書/設定だけの確認、未確認を区別して記録する。通常DB/AWSへの適用、実Scheduler/Workerや外部AI/情報取得による生成、実回線断/DB commit応答喪失・長期負荷、別人の独立レビューは、この確認だけで実証した扱いにしない。Issue状態は変更しない。queue/timeout/heartbeatの未決事項は#7/#19、外部接続は#20、配備は#21、未保存変更確認は#42で扱う。
