# 予定Jobと生成入力の原子的保存（Issue #130）

## 位置付け

#19の採用済み要件（同じ予定は1件、生成入力の同一transaction保存、OFF後は追加しない）を接続する内部基盤。cron評価・定期起動・Worker/Report保存を採用済み・動作済みと扱わない。利用者向けAPI・画面は変更しない。

## 内部契約

将来のSchedulerが選定したCollection ID、設定version、Schedule ID、予定時刻、正規ULIDのJob IDを渡す。usecaseは注入時計をUTC/microsecondへ揃え、予定が時計を超える要求や不正ID/版を固定エラーで拒否する。cronに一致する予定の選定、有効化後の最初の予定、停止中の取り逃しを復元しない判断は将来のSchedulerが担う。この入口を直接定期実行へ接続しない。

1. Collectionからownerを読み、既存設定CRUDと共通のowner transaction advisory lock（hashtextextended(user_id,18)）を取得する。ロック取得後の別SQLのfresh Read Committed snapshotでCollectionを再照合する。現在の書込経路は全て同じowner lockを取る。将来の設定書込もこれを共有する。
2. 同Collection/予定のJobが既存なら元のID/予定/登録時刻を返す。現在の版・ON/OFF・Schedule変更で履歴を書換えない。同じ予定で別Job IDを渡しても既存IDを返す。異なる予定で既存IDを再使用すれば固定エラー。
3. 新規は現在ON、要求versionと現在version一致、要求Schedule IDと現在Schedule一致を必要とする。不存在/削除済み/OFF/古い設定は正常な非作成（nil）。設定一式を同transactionの既存document queryで読み、既存builderで有効対象と情報源を独立JSONにする。builder失敗なら全体をrollbackする。
4. owner/Collection名/生成入力/予定/注入時計を持つqueued JobをINSERTしcommitする。Attemptは作らない。DB一意制約と既存入力不変・状態整合性triggerを維持する。

応答は保存済みID/予定/登録時刻と再取得フラグだけ。本文や設定を返さず、エラーにも原因SQL・入力・資格情報を含めない。commit応答喪失は固定エラーのまま返し、同Collection/予定を再送して結果を照合する。既存Jobの状態にかかわらず再取得は追加実行を許可しない。削除後は非作成となり、古い予定を新Collectionに引き継がない。

owner lockにより同Userの設定保存と短時間直列化する。Collection行のFOR UPDATEに必要な設定UPDATE権限をSchedulerへ与えないための既存方式の利用であり、WorkerのCollection単位claim lockとは役割が異なる。設定読取・JSON構築・INSERTだけをtransaction内に置き、外部通信や生成は行わない。

## DB権限と運用

Scheduler用NOLOGIN/NOINHERIT最小権限roleの管理準備を通常起動/migrationから分離する。新規bootstrapと既存環境の明示準備で共通SQLを使い、既存roleや資格情報を上書きしない。migration23は現在設定SELECT、Jobの必要列SELECT/INSERT、既存invoker triggerが必要なAttempt/Report列SELECTだけを付与する。設定UPDATE/DELETE、Job UPDATE/DELETE、認証表、Report本文は許可しない。Downは追加分だけを撤回する。API/Workerの権限は変更しない。

通常環境への適用、LOGIN/Secret注入、常駐Scheduler設定、AWS操作は本作業に含めない。隔離検証だけで専用LOGINと架空資格情報を準備し、通常環境へ誤接続しない既存harnessを使う。

## 最初の確認と境界

架空ON設定→Job/snapshot保存→既存claimが同じ入力を読む正常系を先に通す。並列の同じ予定、ID衝突、OFF/未来/古い版/別Schedule、不存在、設定変更と削除の両順序、builder失敗/INSERT失敗のrollback、実commit後の応答喪失を確認する。設定変更後の旧snapshot不変、既存履歴不変、権限拒否・migration Down/Up、API/Worker権限不変も実DBで確認する。

単体/race、SQL生成再現/vet、goosevalidate、全体check/build、既存隔離DB/Chromium回帰を行い、結果はIssue/PRへ記録する。DBの管理者がowner lockを無視して設定を直接書き換える運用、大規模負荷、長時間運転、cron評価・実生成は対象外。停止監視/timeout/プロバイダーなど未決事項を固定しない。

## 5欄cron式と指定時刻の照合（Issue #133）

保存時に検証済みの限定5欄式と候補時刻を受け取り、その候補の暦上の分・時・日・月・曜日が式に一致するかを返す純粋なdomain処理を追加する。候補時刻はAsia/Tokyoの暦要素で評価する。実行時計、DB、Job作成、Scheduler常駐処理には接続しない。

構文は[Schedule更新契約](API仕様/patch-api-collections.md#schedule追加編集)に従い、既存の`ValidCron`・共通fixtureと同じ受理範囲を使う。分・時・月は全て一致させる。日と曜日は、どちらかの欄が`*`で始まる場合は両方を満たし、両方が限定欄ならどちらかを満たせばよい。曜日0と7は同じ日曜として扱う。数値・列挙・昇順範囲・許可済みstepを各欄の範囲内で評価する。入力式を正規化・書換えしない。

最初の確認は既存のcron構文fixtureとの受理範囲一致、Asia/Tokyoの時刻とUTC instantの一致、分/時/月の不一致、日・曜日のAND/OR境界、step/range/list、日曜0/7を含む単体/race試験とする。不正な式は予定不一致と区別できる固定エラーとし、式本文をエラーやログへ含めない。

このIssueは候補時刻が式に一致するかだけを判定する。次回時刻の探索方法、Schedulerのtick間隔・定期起動、遅れて見つけた予定の選択/過去分復元、有効化後の初回予定、並列Scheduler間の排他、設定読取からJob保存までの統合は後続設計へ残す。これらの仕様・値をこの処理から推定しない。

## 指定した候補分のSchedule評価とenqueue（Issue #136）

Schedulerの内部処理は、呼出元が渡すUTCの分境界1点を候補として扱う。DB上の有効CollectionとScheduleをCollection ID順に読み、`CronMatchesAt` で一致するScheduleだけを既存 `EnqueueGeneration` へ渡す。Job IDは一致した候補ごとに生成し、取得した版とSchedule ID、候補時刻を渡す。clockと候補は注入し、候補の定期列・次回時刻をこの処理で探索しない。

既存enqueueがowner lock下のfresh snapshotでON/版/Schedule IDを再照合し、builderとJob保存を同一transactionで行う。照合後に設定変更/OFF/削除があった場合はJobを作らない。同一Collection・同一候補分への並列/再送は保存済みJobを再利用する。候補一覧の取得に失敗した場合は書込み前に処理を失敗させる。各Collectionは独立transactionとし、個別の照合/enqueue失敗があっても残りを処理してから固定の全体エラーを返す。一部成功後に失敗した候補分も、同じ分を再実行して安全に結果を照合できる。

最初の正常系は、複数の架空Scheduleのうち候補分に一致するON CollectionだけにJob/snapshotを作成し、既存claimで同じsnapshotを読めること。非一致、OFF/未設定/削除、設定変更との間、同じ候補分の再送・並列を隔離DBで確認する。通常DB/AWSと常駐プロセスは使わない。

この処理の呼出周期、プロセス起動、遅延後にどの候補分を渡すか、停止中の間隔を復元するか、並列Schedulerの全体排他、timeout/heartbeat/Worker/Report保存は後続設計へ残す。候補分がUTC分境界でない/注入時計より未来の場合は固定エラーとし、対象の式や設定値をエラーに含めない。
