# 設定と保存済み履歴の横断受入確認

## 目的と境界

Issue #18の採用済み設定操作と保存済み履歴閲覧を、正本・API/画面契約・実装・既存隔離試験で照合する。[プロダクト仕様](product-definition.md)が業務要件の正本、[API一覧](API仕様/README.md)と[画面一覧](画面仕様/README.md)が操作契約、本文書は検証範囲と再実行手順を担当する。結果・実行head・検査件数・マージ時点はIssue/PRへ残す。

本人ログイン→設定の作成/編集/状態変更→現在設定と保存済み履歴の表示→確認付き削除後の履歴保持を最初の正常系とする。現在設定と過去の入力snapshotを分け、Collection削除時の完了Job.collection_idのNULL化だけを履歴不変の例外とする。queued/runningのあるCollectionは削除しない。

## 確認計画

既存の専用Make入口を使い、使い捨てCompose project/volume・架空データ・Chromiumを1 modeずつ逐次実行する。Collection状態、対象/情報源/Schedule削除、対象順序/ON-OFF、Home、日付別、Collection別、Report追加取得、Markdownを照合する。直前に完走した確認はruntime/helper差分がない場合に限って同じ実装の根拠として対応付ける。新しいruntimeテストを文書変更へ合わせて重複追加しない。

専用DBの既存制約・所有者/認証・CSRF・権限のDown/Upとlatest復元、並列再送/版競合/rollback、履歴比較、PC/狭幅/キーボード・障害復旧・結果不明再送・遅延応答破棄、ログ秘密非混入と専用環境除去を各担当modeで確認する。失敗時は採用済み契約へ戻り、実装と試験期待のどちらが違うかを判断して必要な修正/再試験を行う。

## 要件と確認入口の対応

| 採用済み範囲 | 担当契約 | 既存の確認入口 |
|---|---|---|
| Collection作成/編集、入力保持・再送/競合、対象/情報源/Scheduleの追加・編集 | [作成](API仕様/post-api-collections.md)・[一括更新](API仕様/patch-api-collections.md)・[編集画面](画面仕様/コレクション本体の編集.md) | 以下の状態/削除modeに既存CRUDのHTTP・Chromium回帰を含む |
| Collection ON/OFF、ON条件、保存済み入力と生成履歴の分離 | [更新API](API仕様/patch-api-collections.md)・[ドメイン](domain-model.md) | `make verify-collection-state` |
| WatchTarget削除/配下Source CASCADE、個別Source削除、最後の対象/情報源 | [更新API](API仕様/patch-api-collections.md)・[DB設計](database-design.md) | `make verify-watch-target-delete`（source-deleteも含む） |
| Schedule削除/取消/一括確定と履歴保持 | [更新API](API仕様/patch-api-collections.md)・[編集画面](画面仕様/コレクション本体の編集.md) | `make verify-schedule-delete` |
| WatchTargetの上下移動・ON/OFFと明示変更の原子的保存 | [更新API](API仕様/patch-api-collections.md)・[編集画面](画面仕様/コレクション本体の編集.md) | `make verify-watch-target-toggle`（target-orderも含む） |
| Collection確認削除、稼働中Job拒否、Job作成との排他、完了履歴保持 | [削除API](API仕様/delete-api-collections.md)・[確認画面](画面仕様/コレクションの削除.md) | `make verify-collection-delete` |
| Homeの最新成功Report・本日状態・Collection順序 | [Home API](API仕様/get-api-home.md)・[順序API](API仕様/put-api-collection-order.md)・[画面](画面仕様/ホーム.md) | `make verify-home` |
| JST日付別の保存済みJob・4状態・追加取得、削除済みCollection履歴 | [Job API](API仕様/get-api-generation-jobs.md)・[画面](画面仕様/日付別の予定・結果一覧.md) | `make verify-daily-jobs` |
| 現在の本人Collection選択とその履歴 | [Collection Job API](API仕様/get-api-collection-generation-jobs.md)・[画面](画面仕様/Collection別の予定・結果一覧.md) | `make verify-collection-jobs` |
| 保存済み成功Reportの追加取得・境界・所有者/認証・障害復旧 | [Report API](API仕様/get-api-reports.md)・[画面](画面仕様/保存済みReportの取得.md) | `make verify-report-pages` |
| 安全なMarkdown、URL検証、画像/HTML抑制と失敗時の安全な表示 | [Report画面](画面仕様/保存済みReportの取得.md) | `make verify-report-markdown` |
| 認証/保護URL/設定と保存済みReport/ログアウトの基本回帰 | [基本検証](verification-issue-17.md) | `make verify-issue17` |

画面幅・キーボード・読込/空/失敗・確定前取消・認証/route消去は、それぞれの画面を扱うmodeと `make check` の実Router/通信試験を併用する。全端末/ブラウザや実回線断を網羅した保証ではない。JSONの境界・件数等は各契約へ集約し、この対応表で別仕様を定義しない。

## 実行と結果の照合

既存の `.tool-versions`、lockfile、Go/Node・Docker/Compose・goose/sqlc、Chromiumを使う。[Backend手順](../backend/README.md)と[Frontend手順](../frontend/README.md)を先に確認する。補助共有ライブラリが必要なら、既存配置だけを `BROWSER_LIBRARY_PATH` へ指定する。通常DBの起動・migration・resetを検証前提にしない。

1. 作業head・未コミット・実行中process・最新GitHubを確認し、既存runがあればその結果を先に回収する。別の検証を重複起動しない。
2. `make check build sqlc-vet goose-validate`、sqlc生成の無差分再現と文書参照/diffを確認する。これらは専用DB/Chromiumの実動作確認とは分ける。
3. 対応表の担当modeを1件ずつ実行する。各runのheadとruntime/helper差分、開始/終了、終了コードをIssue/PRへ記録し、途中の成功表示だけで全体成功としない。既存modeの包含範囲を確認し、同じ回帰だけの重複起動を避ける。
4. 全runの後に専用container/volume/private directoryの除去と、通常DBの稼働メタデータ不変を確認する。本文・ログ・Secret実値・私有fixtureをGit/公開コメントへ載せない。
5. 採用済み要件に未確認/失敗が残る場合は具体的に残す。修正時は仕様/実装/試験期待のどこが違ったかと再試験の対応を記録する。子PR→親→mainの最新head CI成功→統合を順に行い、CI対象外の子PRをCI成功扱いにしない。

## 確認済みと未確認の区別

画面/HTTP・使い捨てDBで確認した挙動、文書/設定だけの確認、未確認を区別して記録する。通常DB/AWSへの適用、実Scheduler/Workerや外部AI/情報取得による生成、実回線断/DB commit応答喪失・長期負荷、別人の独立レビューは、この確認だけで実証した扱いにしない。Issue状態は変更しない。queue/timeout/heartbeatの未決事項は#7/#19、外部接続は#20、配備は#21、未保存変更確認は#42で扱う。
