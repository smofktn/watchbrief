# WatchBrief ドメインモデル

> **Issue #53の既存案について**：以前のAIが作成した未完成の実装案と、それに伴う文書変更を参考として保持している。具体バージョン、ハッシュ、Cookie・CSRF、migration等は、今回利用者と確認したもの以外は採用済みと扱わない。過去の検証結果も今回の実動作確認とは区別する。現在の進め方は[作業計画](work-plan.md#利用者主体で子issueを進める運用合意済み)を参照する。

Userのパスワードは[プロダクト仕様](product-definition.md#ユーザーと認証)に従い、作成・照合・確認入力で共通のNFC正規化と文字数条件を使う。DB用の資格情報とは別物として扱う。

## 目的と範囲

アプリで扱う概念、責務、業務ルール、状態遷移を整理する。利用者向け仕様は[プロダクト仕様](product-definition.md)、テーブルとER図は[DB設計](database-design.md)、処理の担当は[システム設計](system-design.md)を参照する。

概念とアプリのクラス・構造体、DBテーブルを必ず1対1にする必要はない。具体的な型構成や集約境界は実装方式の選定時に検討する。

## 概念と責務

| 概念 | 責務 |
|---|---|
| User | Collectionと生成履歴の所有者。利用者ごとに閲覧・編集可能な範囲を分ける |
| 認証セッション | ログイン成功後のブラウザとUserの対応を表す。PostgreSQLで管理し、API要求時の本人確認とログアウト時の無効化に使う |
| Collection | 調査単位。名前、調査方針、有効状態、表示順、初回の更新確認方針を持つ |
| CollectionSchedule | Collectionの生成予定。日本時間のcron式で表し、1 Collectionにつき最大1つ |
| WatchTarget | Collection内の個別調査対象。名前、補足指示、有効状態、表示順を持つ |
| InformationSource | 対象に登録する優先情報源。名称、URL、補足指示を持ち、0件でもよい |
| GenerationJob | ある予定に対応する1回の生成全体。作成時の名前と入力スナップショットを保持する |
| GenerationAttempt | workerが実際に開始した1回の実行。開始・終了、生存確認、結果と失敗理由を持つ |
| Report | 成功した実行の読み取り専用の結果。現在状態、更新・新着、出典、取得失敗、完成Markdownを持つ |

Report内の対象別結果、事実、情報源、事実と出典の対応、取得失敗を保存するテーブルへの分割はDB設計に記載する。

Issue #53ではUser作成・ログイン・本人情報取得だけを対象とする。[現在の基本設計案](system-design.md#issue-53の基本設計)は既存のUser・認証セッションを使い、画面技術の選定によって新しい業務概念・状態を追加しない。[旧AI案の認証方式](auth-implementation.md)と[物理スキーマ案](database-design.md#issue-53の認証物理スキーマ)は今回の採用決定と区別する。ログアウトAPIは[Issue #54の設計](system-design.md#issue-54のログアウトapi)で具体化する。再設定の具体処理は[管理コマンドの詳細](password-reset.md)を参照する。

認証セッションは生成JobやReportの業務状態とは独立する。ブラウザにはランダムトークンをCookieで渡し、DBには照合用ハッシュとUserの対応を保存する。ログアウト時はCookieに対応する1セッションを物理削除して無効化し、同じUserの他端末・他Userのセッションを維持する。削除済みセッションの正規形式トークンによるログアウト再試行も成功とする。保存障害時は成功と断定せず再試行可能とする。通信と保存の処理順は[ログアウト設計](system-design.md#issue-54のログアウトapi)を参照する。管理コマンドでパスワードを再設定した場合は、そのUserの既存セッションをすべて無効化する。再設定と競合したログインで旧パスワードの照合結果を使うセッションも残さない。認証済みの進行中APIは完了し得るが、次の認証では拒否する。パスワード更新と無効化は一体として確定し、他Userのセッションや設定・生成履歴には影響させない。時間・無操作による失効と、利用者が端末を選ぶログアウト管理は引き続き将来検討とする。

## 現在設定と履歴の境界

- Collection配下の設定は将来の生成に使う。対象と情報源はCollection間で共有しない。
- 編集可能なCollection名の正本はCollectionにある。Jobは作成時の名前を保持し、AttemptとReportはJobの名前を使う。
- Job作成時に生成入力を固定する。workerは入力スナップショットを使い、設定変更は後続Jobだけに反映する。
- スナップショットには調査方針、初回の更新確認方針、有効な対象・情報源とその識別子を含め、認証情報を含めない。
- 履歴内の対象・情報源IDは生成時の識別値であり、現在設定が削除されても履歴として残る。
- 過去Reportの閲覧時にはAIや情報源を再実行せず、保存済み本文を表示する。

生成入力の[内部builder](generation-queue.md#生成入力の構築issue-127)は有効対象の設定値を独立したJSONへコピーする。現在設定の変更を既存JSONへ反映せず、Jobの作成・状態更新は別の責務とする。

## 設定と削除の業務ルール

- 新規Collectionは停止中であり、対象とScheduleがない状態で本体を保存できる。Issue #18の最初の範囲では、この保存と再表示を扱う。
- 同じUserの同じ作成要求は同じCollectionに対応し、再試行で増やさない。要求番号は認証やCollectionの識別子とは分ける。削除後の旧要求からCollectionを復活させない。
- Collection本体の編集で先行更新を検出した場合は古い取得値による保存を拒否し、利用者が最新値を確認して編集し直す。項目単位の自動統合は行わない。作成要求記録は現在設定の編集で変更しない。版と別の更新要求番号で、先行更新と同一要求の再試行を区別する。保存済み要求の再送では現在設定を戻さず、その要求の保存結果だけを返す。
- Collectionを有効にするには、有効な対象とScheduleが必要である。
- 最後の有効な対象またはScheduleを無効化・削除する前にCollectionを停止する。
- 停止後は待機中・実行中Jobがあっても配下設定を編集・削除できる。
- 待機中・実行中Jobがある間はCollection自体を削除できない。削除後も完了済みJob、Attempt、Reportを保持する。
- Collection削除と新規Job作成が競合しても、削除済み設定からJobを作らない。
- 初期MVPではUser、Job、Attempt、Reportを削除する機能を持たない。
- 情報源が0件でも対象を保存でき、最後の情報源も削除できる。同じ対象への同一URL登録は許可する。

## 生成と調査結果の業務ルール

- 同じCollection・同じ予定のJobは1件だけとする。同じCollectionの生成は直列化し、別Collectionは独立して実行できる。
- 待機中JobにはAttemptがなく、実行開始時に作成する。初期MVPは自動retryなしで最大1 Attemptとし、将来は追加できる関係を持つ。
- 成功したAttemptにはReportが必ず1件あり、失敗したAttemptには存在しない。Report一式の保存と成功確定は一体として扱う。
- 一部情報源の取得失敗でも、取得できた情報でReportを保存できれば生成全体は成功とする。
- workerの停止は生存確認の途絶から別の監視処理で検出する。失敗確定後に元のworkerが戻っても成功へ戻さない。
- Job作成前のScheduler障害はログ・監視で検知し、存在しないJobを過去予定から画面へ復元しない。
- 現在状態は期間を限定せず毎回確認する。更新・新着情報は、同じCollectionの前回成功Attemptの開始から今回の開始までを確認する。
- 生成失敗では更新確認の基準を進めない。対象・情報源の追加や再有効化でもCollection全体の基準を使う。
- 初回はAI判断または1〜365日の指定を選べる。初期値はAI判断で、AIも1〜365日前の範囲から開始を選ぶ。
- AIはMarkdown断片を含む構造化データを返す。アプリが検証し、完成Markdownを組み立てる。
- 調査できた対象には現在状態を必須とし、各事実には同じ対象の出典を必須とする。
- 登録済み情報源と生成中に発見した情報源を区別し、発見した情報源を設定へ自動登録しない。
- 未検証のAI生レスポンスをReportとして保存しない。出力検証と表示の詳細はプロダクト仕様を参照する。

## 生成状態の遷移

GenerationJobは作成時に `queued` となり、workerが処理を始めると `running` へ進む。`queued` または `running` のJobがある間はCollectionを削除できない。

```mermaid
stateDiagram-v2
    state "queued / 待機中" as queued
    state "running / 実行中" as running
    state "succeeded / 成功" as succeeded
    state "failed / 失敗" as failed

    [*] --> queued
    queued --> running: workerが実行開始
    running --> succeeded: Report保存成功
    running --> failed: timeout、生成・保存失敗、heartbeat停止
    succeeded --> [*]
    failed --> [*]
```

GenerationAttemptはworkerが実行を始める時点で `running` として作成し、処理結果に応じて `succeeded` または `failed` へ進む。

```mermaid
stateDiagram-v2
    state "running / 実行中" as running
    state "succeeded / 成功" as succeeded
    state "failed / 失敗" as failed

    [*] --> running: workerが実行開始
    running --> succeeded: Report保存成功
    running --> failed: timeout、生成・保存失敗、heartbeat停止
    succeeded --> [*]
    failed --> [*]
```

## 生成失敗の分類

GenerationAttemptの `failure_type` は、処理結果を表す `status` とは分けて、失敗した理由を記録する。

| `failure_type` | 意味 |
|---|---|
| `timeout` | 生成処理全体が制限時間を超えた |
| `ai_error` | AIサービスの呼び出しに失敗した |
| `invalid_output` | AIは応答したが、生成結果が必要な形式を満たさなかった |
| `persistence_error` | Reportまたは関連データのDB保存に失敗した |
| `worker_interrupted` | workerまたは実行環境が処理途中で停止した |
| `unexpected_error` | ほかの分類に該当しない想定外のエラーが発生した |

- `running` または `succeeded` のAttemptでは `failure_type` を持たない。
- `failed` のAttemptでは `failure_type` を必須とする。
- 一部の情報源を取得できなくてもReportを保存できた場合は、Attemptを `succeeded` とし、個別の失敗を Report内の取得失敗記録 に記録する。

## 設計の確定範囲

以上は合意した概念と業務ルールである。テーブル、カラム、外部キー、制約、日時の保存先、トランザクション境界、保持・バックアップ、インデックスと物理スキーマの確定時期は[DB設計](database-design.md)に記載する。

## Issue #56の読み取り実装

既存Collection配下の概念を読み取り専用で保存・取得する。所有者は認証セッションから特定し、Collection名等の現在設定の正本はCollectionに置く。設定取得で業務状態を変えない。管理seedは停止中の架空Collectionを既存Userへ追加し、実データや既存設定を更新しない。編集・ON条件の操作経路は #18、生成履歴は #57以降で扱う。

## 保存履歴を読む最初の実装（Issue #57）

管理seedがJob・Attemptの成功とReport一式を原子的に保存し、アプリは保存済み本文を読む。所有者は必須のJob.user_idで確定し、Collectionの現在の有無に依存しない。本文は構造化データと同じDBを正本とする。生成・状態遷移を実行するWorkerは #19の対象であり、seedは生成処理の代用仕様ではない。[物理制約](database-design.md#保存reportの物理化issue-57)と[最小閲覧](画面仕様/保存済みReportの取得.md)を参照する。

## WatchTarget追加・編集の設計範囲（Issue #18）

[次の合意範囲](product-definition.md#停止中collectionのwatchtarget追加編集issue-18範囲合意済み)は停止中Collection配下の対象名・任意の補足指示の追加と編集である。対象は情報源なしでも保存できる。現在設定の変更で作成済みJob・Reportを変更しない。Collection全体の版で本体・対象への先行更新を検出する。競合時は本体・対象の下書きを保持して保存を止め、最新値から編集し直す。項目単位の自動統合はしない。同一保存要求の再送で対象を重複作成しない。

保存単位は本体と対象の変更を一括とする方式に合意した。新規対象は有効として追加し、既存対象の有効状態は維持する。対象の有効状態の切替操作とCollectionの有効化は今回の範囲に含めない。停止中Collectionでは有効対象があっても新規生成しない。

## 情報源追加・編集（Issue #18）

情報源の追加/編集/削除はCollection全体の変更とする。本体・対象と一括確定し、同一要求の再試行で重複作成しない。保存済み対象への所属を必須とし、情報源移動は扱わない。削除の詳細はIssue #106に記録する。0件・同一URLを許可し、作成済み履歴/snapshotを変更しない。

入力・保存契約は[正本](product-definition.md#停止中collectionの情報源追加編集issue-18)と[更新API](API仕様/patch-api-collections.md#情報源追加編集への拡張issue-18)を参照する。

## 保存済み情報源の削除（Issue #106）

停止中Collectionの既存編集で保存済みInformationSourceの削除を下書きし、本体・対象の内容/状態/順序、他の情報源追加/編集、Scheduleと同じ最終保存へ含める。削除専用の即時経路・確認ダイアログは設けない。保存前取消では現在設定を保持し、最後の情報源も削除可能だがWatchTargetは残す。`delete_source_ids` の省略/空配列は維持を意味し、sources編集とのID重複は拒否する。競合後に最新値から編集し直す場合は、最新source集合へ全下書きを置き換え、既に削除されたsourceを復活させない。

要求記録照合を現在の所属確認より先に行い、旧成功追加/編集要求の再送は保存済み結果だけを返す。削除後の再送でInformationSourceを復元・再作成しない。本人Collectionと停止状態/全体版を先に確認し、delete_source_idsの各IDから親WatchTargetを解決してpath Collection内の行だけ削除する。利用者は親Target IDを送らず、Collection内の任意Targetのsourceを削除できる。owner lock namespace 18を取り、削除・他の明示編集・版増加・要求記録を同一transactionで確定する。Job/Attempt/Report/input_snapshotと履歴のsource_id/名称/URL/本文は不変。現在設定と履歴source_idの間に外部キーを追加しない。停止中ならqueued/running Jobがあっても削除可能。詳細は[正本](product-definition.md#情報源)、[更新API](API仕様/patch-api-collections.md#情報源削除への拡張issue-106)、[画面](画面仕様/コレクション本体の編集.md#保存済み情報源削除issue-106)を参照する。

## Schedule一括保存への拡張

停止中CollectionのScheduleを追加・cron式編集できる。最大1件、省略は維持。未設定の空欄はScheduleなしで本体等を保存し、既存式の空欄は削除の意味にしない。本人所有Collectionへの所属と停止状態・全体版を検証し、設定一式は部分保存しない。Scheduleへの先行保存と本体等への先行保存は互いに全体競合として扱う。

日本時間固定・祝日除外なし。保存では生成を開始せず、作成済Jobのscheduled_at/input_snapshot・Reportを変更しない。Schedule削除とCollection有効化は同じ設定集約の明示更新で扱う。次回予定表示は#34、予定計算とJob生成は#19。cronの受理構文と日/曜日の意味は[更新API](API仕様/patch-api-collections.md#schedule追加編集)、利用者向け仕様は[正本](product-definition.md#停止中collectionのschedule追加編集代理判断)を参照する。

## 保存済みReportの安全なMarkdown表示

Reportは生成時に組立て済みの完成本文を保持する読み取り専用の結果。Markdown閲覧は表示方法だけの変更で、AI断片の許可構文・保存時検証・構造化データ・履歴を変更しない。

具体的な表示契約は[画面仕様](画面仕様/保存済みReportの取得.md#安全なmarkdown表示)を参照する。

## 保存済み成功Report一覧の追加取得

成功した保存済みReportだけを予定時刻とReport IDの降順で段階的に読む。cursorは表示境界であり所有権/スナップショットを表さない。Collection削除後もJobの所有者で履歴を認可し、追加取得で本文/予定時刻/保存履歴を変えない。

具体契約は[取得API](API仕様/get-api-reports.md#30件ずつのcursor追加取得)を参照する。

## 日付別の保存済み予定・結果一覧（Issue #88）

予定・結果の一覧は保存済みGenerationJobを起点にする。予定時刻とJob IDの降順に読み、日本時間の日付でまとめる。状態はJobの4状態を使い、成功だけReport参照を持つ。閲覧でJob/Attempt/Reportを作成・変更せず、現在cronから存在しないJobを復元しない。Collection削除後もJobの所有者で認可する。

[採用範囲](product-definition.md#日付別の保存済み予定結果一覧issue-88合意済み)と[Job一覧API](API仕様/get-api-generation-jobs.md)を参照する。生成の状態遷移実行は#19のまま。

## Collection別の保存済み予定・結果一覧（Issue #90）

現在のCollectionを選ぶ機能は保存済みJobの読み取り範囲を絞るだけで、Jobの状態遷移・所有者・Reportの業務関係を変えない。選択できるのは認証中Userが現在所有するCollectionだけ。Job側の `user_id` と `collection_id` を同時に照合し、所有者と選択先の双方を限定する。削除済みCollectionは現在設定として選択できないが、Job.user_idから認可する既存の日付別履歴では閲覧できる。

有効なCollectionにJobがない場合は空配列を返し、「まだレポートはありません」と表示する。存在しない・他者所有・削除済みCollectionの違いは利用者へ明かさず404とする。ページ移動・手動更新・Collection切替は読み取りだけで、保存済み履歴の状態や順序を変更しない。[正本](product-definition.md#collection別の保存済み予定結果一覧issue-90)を参照する。

## ホームの最新保存済みReport（Issue #92）

ホーム行は認証中Userの現在Collectionを表し、表示名・順序は現在のCollection設定から読む。削除済みCollectionは行に含めない。Reportへのリンク先は同じUser・同じCollectionに属する保存済み成功Reportのうち、`scheduled_at DESC, report.id DESC` で先頭のものとする。ホーム行の現在名とReport詳細のJob時点の履歴名は異なる責務として保持する。

保存済みReportがないCollectionも現在設定として表示し、「まだレポートはありません」と案内する。ホームの読み取り・更新でJob/Attempt/ReportやCollection設定を作成・変更せず、現在ScheduleからJobを推定・復元しない。[正本](product-definition.md#ホームの最初の経路issue-92)を参照する。

## ホームの本日予定状態（Issue #94）

ホームの補助状態は、サーバーが一度確定したJST日付に含まれる保存済みGenerationJobのstatus件数である。対象区間はJST当日00:00以上、翌日00:00未満。Collectionごとにqueued/running/succeeded/failedを数え、対象Jobが0件なら状態欄を表示しない。0件から異常・未実行・Reportなしを推定しない。最新成功Reportへのリンクと「まだレポートはありません」は既存の独立した業務状態を表す。

件数はJob.statusから直接集計し、AttemptやReportの存在を条件にしない。Jobは認証Userと現在Collectionの双方に属するものに限る。閲覧で状態遷移や履歴を変更せず、生成予定も復元しない。[正本](product-definition.md#ホームの本日予定状態issue-94)を参照する。

## Collection表示順の一括変更（Issue #96）

表示順変更は認証中Userの現在Collection全体を対象とする。入力は変更前の順序と各Collection全体versionを前提条件として持ち、保存時に現在の完全な本人順と照合する。順序・構成・版のいずれかが変わっていれば競合とし、作成・編集・削除の結果を欠落/復活させない。Collection変更と同じUser advisory transaction lock namespace 18を共有する。削除経路を追加するときもこのlockと全体version規則を守る。

要求番号と正規化入力digestを本人単位で記録し、初回の全行更新・版増加・要求記録を同一transactionで確定する。同じ番号/同じ内容の再送は成功済みの同一操作として応答し、異なる内容は競合とする。対象変更行のdisplay_order・version・updated_atだけを更新し、Report、Job、Attempt、snapshot、他User、設定の他項目は変更しない。入力不正・前提不一致・DB書込失敗では全行rollbackし、部分順序を残さない。

順序変更前に成功した既存作成/更新要求のdigestとreplay記録はそのまま維持する。既存更新の同一要求再送は、通常どおり保存済み結果を返して現在の順序を戻さない。順序変更で版が進んだ後の古い版を使う新しい編集要求は競合として拒否する。

表示順は一意制約を置かず、同値の場合はID昇順を保つ。0/1件では有効な保存を許し、不要なversion増加はしない。現在版を持つCollectionだけをversion対象とし、未認証・CSRF・不正ID・他User/不存在の結果で所有情報を区別しない。要求記録・画面下書きは個人情報や設定本文を複製せず、画面離脱/認証変更で下書きを消去する。[正本](product-definition.md#ホームからのcollection表示順変更issue-96)を参照する。

## WatchTarget表示順変更（Issue #100）

WatchTargetの順序は停止中Collectionの既存編集操作の一部であり、保存済み行と未保存の新規行を一つの最終列として扱う。保存済み行はULID、新規行は保存要求内の一時client keyで参照し、`target_order` は現在の全保存済みIDと要求内の全新規keyをそれぞれ一度だけ含む完全な列とする。新規行のkeyと完全列がない旧形式PATCHは、従来どおり新規を末尾へ追加し、過去digestを変えない。変更するのは現在Collection/WatchTargetと更新要求記録だけであり、GenerationJob/Attempt/Report/input_snapshotは不変とする。

要求は既存Collection全体versionと本人transaction advisory lock namespace 18を共有する。要求記録照合後に現在Collection/対象を検証し、本体・対象編集/追加・必要な順序更新・版増加・要求digest記録を同じtransactionで確定する。既存要求のreplayは元の保存結果だけを返し、後続順序を戻さない。現在順と希望順が同じなら既存の同値/疎なdisplay_orderを維持し、順序更新・対象updated_at更新はしない。順序が変わる場合は0始まり連番を割り当て、実値が変わる行だけ更新する。

Collectionの通常編集と同様に、新規PATCHが受理されれば全体versionを一度進める。順序以外の変更を伴う保存も同じ版競合で保護する。既存の版条件と集合が一致しない場合は409として全体をrollbackし、他Collectionや他Userの行を変更しない。並べ替え機能固有の変更は現在Collection/WatchTargetと更新要求記録だけであり、既存PATCHが扱う他の現在設定の編集契約は維持する。GenerationJob/Attempt/Report/input_snapshotは不変とする。表示順に一意制約は設けず、ON/OFF、削除、有効化、生成を行わない。[正本](product-definition.md#停止中collectionのwatchtarget並べ替えissue-100)を参照する。

## WatchTarget有効状態変更（Issue #103）

停止中Collectionの既存編集で保存済みWatchTargetの有効状態を下書きし、本体・対象名/指示・情報源・Schedule・表示順と同じPATCH保存へ含める。既存対象だけが状態変更でき、新規未保存対象はONで保存する既存契約を維持する。省略されたenabledは変更せず、同じCollection全体version・本人lock・要求digest/replayに従う。受理された新しい状態変更は1回のCollection version増加と同一transactionで確定し、旧成功要求の再送は現在設定を戻さない。

停止中Collectionで全対象OFFは許可する。Collection自体の有効化条件は引き続き有効対象とScheduleを必要とし、本IssueでCollectionを有効化しない。ON/OFF切替だけでは対象配下の情報源を変更/削除しない。同時に明示編集された情報源は既存の一括保存契約どおりに扱う。Job/Attempt/Report/input_snapshotは常に不変とする。詳細は[正本](product-definition.md#停止中collection内watchtargetのonoff-issue-103)と[更新API](API仕様/patch-api-collections.md#watchtargetの有効状態変更issue-103)を参照する。

## 保存済みSchedule削除（Issue #109）

停止中CollectionのSchedule削除は既存設定全体の変更として扱う。削除予定の取消では保存値を維持し、確定は他の明示編集と一括保存する。空cronによる削除はしない。旧成功追加/編集再送で復活させず、競合後は最新値へ全下書きを置換する。queued/running Jobがあっても停止中なら削除可能で、作成済み履歴/予定時刻を変えない。[正本](product-definition.md#停止中collectionのschedule削除issue-109)・[API](API仕様/patch-api-collections.md#schedule削除への拡張issue-109)を参照する。

## 保存済みWatchTarget削除（Issue #112）

停止中Collection配下の保存済み対象削除は設定全体の変更とし、現在の配下情報源を連鎖削除する。最後の対象を削除してもCollection/Scheduleは保持する。queued/runningの存在は停止中の配下削除を妨げず、既存Job/Attempt/Report/snapshotと履歴target_id/source_id・本文は不変。削除予定取消では子下書きも戻し、最新値再編集では最新集合に置換する。[正本](product-definition.md#停止中collectionのwatchtarget削除issue-112)・[API](API仕様/patch-api-collections.md#watchtarget削除への拡張issue-112)を参照する。

## Collection状態保存（Issue #115）

CollectionのONには現在のON対象とScheduleが各1件必要で、OFFにはその条件を求めない。状態専用操作は他の設定を変えず、通常の設定一括保存と全体版/本人lock/要求記録を共有する。通常設定は現在OFFでだけ変更し、ON中の停止は状態だけで先に確定する。OFF中の設定+ONは保存後の集合で検査し、部分保存しない。状態変更は過去生成履歴や前回成功時刻に影響せず即時Jobを作らない。[正本](product-definition.md#collectionのonoff保存issue-115)・[API](API仕様/patch-api-collections.md#collection状態への拡張issue-115)を参照する。

## Collection削除（Issue #118）

確認後に現在設定の集約を物理削除する。queued/running Jobがあれば拒否し、完了後の再操作を案内する。ON/OFF条件を追加しない。完了済みJobのcollection_idはNULLとなり、本人所有・履歴ID・入力snapshot・Attempt/Report本文は保持する。要求再送/競合は[API契約](API仕様/delete-api-collections.md)へ集約する。

## PostgreSQL待機キューと実行開始（Issue #19・#124）

queued Jobは停止後も処理し、同Collectionのrunningが終わるまで後続を待機する。実行開始はJob runningと最大1 Attemptの作成を原子的に行う。同Attempt IDの結果照合で開始を重複させず、完了済みを再実行へ戻さない。[内部契約](generation-queue.md)は既存Jobの入力/名前/所有者/予定と保存済みReportを変更しない。

## 予定Jobの原子的保存（Issue #130）

予定Job作成の[内部保存契約](generation-enqueue.md)は同Collection/予定の既存Jobを再利用し、新規だけ現在ON・設定version/Schedule一致を確認する。入力固定とJob保存は同一transactionで、OFF/設定変更後も既存入力は変えない。cronによる予定の選定は別の責務とする。
