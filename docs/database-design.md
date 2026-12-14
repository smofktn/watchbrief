# WatchBrief DB設計

> **Issue #53の既存案について**：以前のAIが作成した未完成の実装案と、それに伴う文書変更を参考として保持している。具体バージョン、ハッシュ、Cookie・CSRF、migration等は、今回利用者と確認したもの以外は採用済みと扱わない。過去の検証結果も今回の実動作確認とは区別する。現在の進め方は[作業計画](work-plan.md#利用者主体で子issueを進める運用合意済み)を参照する。

> [!NOTE]
> この文書はIssue #3で整理した論理スキーマ案を示す。初期DB製品はIssue #11でPostgreSQLに決定した。認証のUser・AuthSessionは[Issue #53の物理スキーマ](#issue-53の認証物理スキーマ)として具体化し、それ以外の英語名・物理型は引き続き実装候補とする。

## 目的とドメインモデルとの関係

アプリの概念と業務ルールを、DBのテーブル、カラム、外部キー、制約、インデックスとしてどう保存・保護するかを示す。業務上の意味と状態遷移は[ドメインモデル](domain-model.md)、利用者向け仕様は[プロダクト仕様](product-definition.md)を参照する。

アプリのクラス・構造体とテーブルを1対1にすることは要求しない。例えば、事実が持つ出典の一覧は、DBでは `REPORT_SOURCES` と中間テーブル `FACT_SOURCES` で表す。ORMへのマッピングとアプリ側の型構成は実装時に決める。

## スキーマを確定する段階

- Issue #3：保存対象、テーブル案、関係、論理カラム、一意性、削除方針、初期インデックスの要件を整理する。
- 物理設計時：PostgreSQLと採用するDBアクセス方式に合わせ、物理型、文字数上限、NULL・CHECK制約、インデックス、ロック方式を具体化する。
- 実装時：migrationとしてレビュー・適用できる形にし、制約、トランザクション、主要クエリを検証する。認証部分は[Issue #53の物理スキーマ](#issue-53の認証物理スキーマ)と番号付きSQLへ具体化した。

## 保存設計の前提と制約

- 初期DBはPostgreSQLとし、アプリと同じEC2に配置する。将来RDSへ分離する方針にIssue #11で合意し、初期からRDSを使う以前の決定は更新した。認証のローカル対象版・物理型・DBアクセス・migrationは[Issue #53](#issue-53の認証物理スキーマ)で具体化した。将来の移行先エンジン（Auroraを含む比較）、サイズ、可用性構成と他テーブルの物理型等は未決定であり、論理スキーマは維持する。
- 初期PostgreSQLの正本データは、OS用とは別のDB用EBSに保存し、EC2削除時も保持する（`DeleteOnTermination=false`）。OS用・DB用とも東京リージョンのAWS管理KMS鍵 `aws/ebs` で暗号化する。採用した容量・ext4・マウントと、承認した初回clusterの保存先・権限は[システム設計](system-design.md#初期ストレージの方針)および[起動保護](system-design.md#初回clusterと起動保護issue-152)に従う。保持後の管理・削除手順と実機の検証進捗は別に扱う。
- 初期PostgreSQLはEC2内部からの接続に限定し、待受設定とSecurity Groupで外部からの直接接続を許可しない。具体的なアドレス・ポート・ソケット方式、DB認証、保存方法、DB管理操作の具体手順は今後設計する。管理接続は[システム設計](system-design.md#初期sshの接続元と認証)を参照する。将来RDSを使う場合も非公開とし、通常のDB接続元をアプリ実行環境に限定する。
- 予定された生成を `GenerationJob`、workerによる実際の1回の実行を `GenerationAttempt` として分ける。
- 待機中のJobにはAttemptが存在しない。実行を開始した場合は、成功・失敗にかかわらずAttemptを残す。
- 実行開始時はGenerationAttemptの作成とGenerationJobの `running` への変更を同じDBトランザクションで行い、片方だけを残さない。
- GenerationJobの状態は `queued`、`running`、`succeeded`、`failed` とする。
- GenerationAttemptの状態は `running`、`succeeded`、`failed` とし、待機状態は持たせない。
- Job・Attemptの画面表示は[プロダクト仕様](product-definition.md#レポート)を参照する。DBでは上記の内部状態を保存する。
- timeoutは独立した状態にせず、GenerationJobとGenerationAttemptを `failed` にした上で、GenerationAttemptの `failure_type` に `timeout` を記録する。
- 実行中のworkerはGenerationAttemptの `heartbeat_at` を定期的に更新する。別の監視処理が一定時間更新されていない `running` Attemptを検出した場合、JobとAttemptを同じDBトランザクションで `failed` にし、`failure_type` を `worker_interrupted`、`finished_at` を検出時刻とする。具体的な時間設定はIssue #7で決める。
- 停止判定後に遅れて元のworkerが戻った場合、Attemptが `running` であることを条件に状態を更新し、失敗確定済みのAttemptを成功へ戻したりReportを保存したりしない。
- GenerationAttemptからReportへの関係は0または1件とする。`succeeded` のAttemptには必ず1件、`failed` のAttemptには0件とし、DBでReportの `generation_attempt_id` を一意にして同じAttemptから複数のReportが保存されることを防ぐ。
- 成功時はReportと配下の構造化データ、GenerationAttemptの `succeeded`・`finished_at`、GenerationJobの `succeeded` を同じDBトランザクションで保存する。
- Report保存を含む成功トランザクションが失敗した場合は全体をロールバックし、別トランザクションでGenerationAttemptとGenerationJobを `failed`、`failure_type` を `persistence_error` として記録する。Report保存前に確定した既知の失敗も、AttemptとJobを同じトランザクションで失敗へ変更する。
- DB障害により失敗状態の記録もできない場合は、元の失敗と記録失敗をDB外のプロセスログへ残す。`running` のまま残ったAttemptはheartbeat監視で後から検出する。
- AIは完成MarkdownではなくMarkdown断片を含む構造化データを出力し、アプリが固定構成のMarkdown本文を組み立てる。組み立てた本文は `Report` の一部として構造化データと同じトランザクションでDBへ保存し、閲覧時に再生成しない。S3は本文の主保存先にはしない。
- Markdownの許可構文・表示処理は[プロダクト仕様](product-definition.md)を参照する。DBは検証済み構造化データと完成本文を保存する。
- 初期MVPでは自動retryを行わないため、1つのJobに対するAttemptは最大1件とする。将来retryを導入する場合は、同じJobにAttemptを追加できる関係を使う。`attempt_number` はJobごとに1から始め、DBで `generation_job_id` と `attempt_number` の組み合わせを一意にする。
- 初期MVPではGenerationJob、GenerationAttempt、Reportを削除しない。GenerationAttemptは必ず1つのGenerationJobを、Reportは必ず1つのGenerationAttemptを参照し、子がある親の削除は外部キーの `ON DELETE RESTRICT` で拒否する。Attemptがない `queued` Jobにも削除操作を用意しない。
- SchedulerはJob作成時点の生成入力を、GenerationJobの `input_snapshot` JSONカラムへ保存する。Jobとスナップショットを同じDBトランザクションで保存し、保存後は変更しない。workerは現在設定ではなくスナップショットを使う。
- `input_snapshot` には `schema_version`、調査方針、初回の更新確認期間の決め方、有効なWatchTargetのID・名前・補足指示・表示順、InformationSourceのID・名前・URL・補足指示を含める。日数指定の場合は指定日数も含める。JSON内のIDは履歴用の値であり、現在設定への外部キーにしない。cron式、認証情報、token、secretは含めず、Collection名はJobの `collection_name` を使う。
- AI出力は保存前に検証し、未検証の生レスポンスを保存しない。対象・出典との対応や必須内容の検証規則は[システム設計の生成フロー](system-design.md#レポート生成フロー)と[プロダクト仕様](product-definition.md)を参照する。
- CollectionをOFFにした後は、`queued` または `running` のJobがあってもWatchTarget、InformationSource、調査方針、CollectionScheduleを編集・削除できる。作成済みJobは `input_snapshot` を使い、現在設定の変更は後続Jobだけに反映する。Collection本体は、既決定どおり稼働中Jobがある間は削除できない。
- `queued` または `running` のGenerationJobがあるCollectionは削除できない。すべてのJobが `succeeded` または `failed` になった後はCollectionを物理削除できるが、GenerationJob、GenerationAttempt、Reportは保持する。GenerationJobの `collection_id` はNULLを許可し、Collection削除時は外部キーの `ON DELETE SET NULL` で参照だけを外す。
- 現在設定の親子関係にはDBの `ON DELETE CASCADE` を使う。Collection削除時はCollectionScheduleとWatchTargetを、WatchTarget削除時はInformationSourceを連鎖削除する。生成履歴であるGenerationJob、GenerationAttempt、ReportとReport配下の記録には、この連鎖削除を適用しない。
- 初期MVPではUserを削除しない。UserからCollectionとGenerationJobへ `ON DELETE CASCADE` を設定せず、所有データがあるUserの削除は外部キーの `ON DELETE RESTRICT` で拒否する。Reportの所有UserはGenerationJobから判定する。将来User削除が必要になった場合は、削除範囲、確認、バックアップを改めて設計する。
- Collection削除とSchedulerによるJob作成は、同じCollectionを基準にDBトランザクションで排他制御する。削除が先に確定した場合はJobを作らず、Job作成が先に確定した場合はCollection削除を拒否する。
- Collectionだけが編集可能な名前の正本を持つ。GenerationJobにはJob作成時のコレクション名を履歴用にコピーし、GenerationAttemptとReportはコレクション名を重複して持たない。
- Reportは `user_id` を持たず、GenerationAttemptとGenerationJobを介して所有Userを判定する。同じ所有者情報の重複と、Jobとの不整合を避けるためである。
- GenerationJobの `user_id` は必須とする。Collection削除により `collection_id` がNULLになった後も、Job、Attempt、Reportの所有Userを判定できるようにするためである。
- 同じCollectionと同じ予定時刻に対応するGenerationJobは1件だけとする。DBで `collection_id` と `scheduled_at` の組み合わせを一意にし、重複作成の競合は失敗ではなく作成済みとして扱う。専用の冪等性キーカラムは持たない。
- Scheduleの編集・削除は将来作成するGenerationJobだけに影響する。作成済みJobの `scheduled_at` は変更せず、過去一覧は保存済みJobを正本として表示する。現在のcron式から過去予定を再計算せず、Jobが作られなかった予定も復元しない。
- Schedulerはcron式を日本時間として解釈し、該当した予定を `scheduled_at` としてJobへ保存する。日時はDBへUTCで保存し、画面では日本時間に変換して表示する。
- SchedulerがGenerationJobをDBへ保存する前に失敗した場合、初期MVPでは存在しないJobを予定情報から復元しない。画面上の「待機中」は、DBに存在する `queued` のJobだけを表し、Job作成失敗はSchedulerのログと監視で検知する。
- CollectionScheduleは1つのCollectionにつき最大1件とし、DBで `collection_id` を一意にして重複登録を防ぐ。1日に複数回生成する場合も、複数のScheduleではなく1つのcron式で表す。
- InformationSourceはWatchTargetごとに0件以上とする。InformationSourceがなくてもWatchTargetを保存でき、最後の1件も削除できる。登録がない場合は、対象名とAIへの補足指示を使って公開情報を調査する。
- 初期MVPでは、同じWatchTarget内のInformationSource URLについて重複検査や一意制約を設けない。URLの重複防止と正規化は将来の改善候補とする。
- CollectionとWatchTargetの `display_order` には一意制約を設けない。並べ替えでは関連する行を1つのトランザクションで更新し、取得時は `display_order`、同値の場合はIDの順に並べて表示を安定させる。
- すべてのエンティティのIDをULIDに統一し、UUIDや整数の自動採番とは使い分けない。認証部分のPostgreSQL上の物理型、生成方法、検証方法は[Issue #53](#issue-53の認証物理スキーマ)を参照し、他テーブルは実装時に具体化する。
- Userの `login_id` はアプリ全体で一意とし、DBの一意制約で重複を防ぐ。作成時とログイン時に英字を小文字へ正規化し、DBには英小文字 `a-z`、数字 `0-9`、`_`、`-` だけを1文字以上64文字以下で保存する。
- User、Collection、CollectionSchedule、WatchTarget、InformationSourceには、汎用的な作成日時と更新日時を持たせる。
- Collectionは、初回レポートの更新確認開始をAIに任せるか日数で指定するかを持ち、初期値はAIに任せる方式とする。日数指定の場合だけ1以上365以下の遡る日数を持つ。AIも初回開始日時を1日以上365日以下の範囲で選ぶ。現在の状態は、この期間とは別に毎回確認する。
- GenerationJob、GenerationAttempt、ReportとReport配下の記録には、一律の作成日時・更新日時を持たせず、その記録で意味のある日時だけを持たせる。GenerationJobは予定を表す `scheduled_at` と実際のキュー登録を表す `queued_at`、GenerationAttemptは実行の `started_at`、`heartbeat_at`、`finished_at`、Reportは更新・新着情報の確認開始を表す `updates_started_at` を持つ。
- 成功したGenerationAttemptの `started_at` を更新確認期間の終了、`finished_at` をReportの生成完了日時として使う。Reportには同じ値になる期間終了日時と生成日時を重複して持たせない。
- 初期MVPでは、作成者IDと更新者IDをどのテーブルにも持たせない。将来、変更者の追跡が必要になった場合は、独立した監査記録として検討する。

## 通常実行と管理操作のDB権限（Issue #1での方針合意）

通常のアプリ実行用と、テーブル構造変更・DBユーザー管理などの管理用の権限を分ける。通常のアプリには必要なデータ操作だけを許可し、DDLとDBユーザー管理の権限を与えない。これは閲覧・変更する行の所有者をAPIが検証する認可とは別の制御であり、両方が必要である。具体的なDBロール名、API・Scheduler・Worker・停止監視ごとの権限配分、migration・初期ユーザー作成・パスワード再設定用コマンドの接続権限は各実装・構築時に設計・検証する。現在のローカル再設定権限は[再設定の詳細](password-reset.md#最小db権限と索引)を参照する。権限分離の方針自体はテーブル・カラム・業務上の削除方針を変更しない。

## 認証セッション（Issue #1での方式合意）

初期認証はPostgreSQLに保存するサーバー側セッションを使う。論理テーブル `AUTH_SESSIONS` はUserに属し、Cookieで受け取ったランダムトークンを照合してUserを特定する。生トークン、パスワード、個人設定、Report本文をこのテーブルへ保存しない。

| 論理カラム | 制約・役割 |
|---|---|
| `id` | 主キー。既存のエンティティID方針に従うULID。認証トークンとは別物 |
| `user_id` | 必須。Userへの外部キー。User削除は初期MVPで提供せず、参照中の削除はRESTRICTで拒否 |
| `token_hash` | 必須・一意。crypto/randで作る32byte乱数のSHA-256。生トークンは保存せず、Cookieの値から計算して照合する |

Userは0件以上の認証セッションを持ち、各セッションは必ず1 Userに属する。APIは `token_hash` の一意検索を使う。認証成功時に保存し、ログアウト後は同じトークンで認証できないよう無効化する。トークン生成・ハッシュとCookie更新は[現在の基本設計](system-design.md#issue-53の基本設計)の合意に従う。#54のログアウトは[対象行の物理削除](#issue-54のログアウト保存処理)に合意した。再設定の物理DELETE・競合制御は[管理コマンド](password-reset.md)に従う。不要レコード整理等は後続の担当Issueで具体化する。ログイン側のCookie表現はパディングなしBase64URL、DBは元32byteのSHA-256（bytea・32byte）とする。時間による失効や複数端末ログアウト管理を今回追加するものではない。

管理コマンドによるパスワード再設定時は例外として、Userのパスワードハッシュ更新と、そのUserに属する既存セッションすべての無効化を同じDBトランザクションで確定する。途中で失敗した場合は全体をロールバックし、片方だけを残さない。他Userのセッション、Collection設定、Job・Attempt・Reportは更新しない。対象user_idの全sessionをDELETEし、auth_sessions(user_id)の索引を使う。同時ログイン・同時再設定との競合でも旧パスワードで認証したセッションが無効化をすり抜けないよう、[共通transaction advisory lockとPHC再読取](password-reset.md#ログインとの競合制御)で排他制御する。再設定方針を表す追加カラムはここで固定せず、無効化方式に応じて物理設計で選ぶ。

## ER図

各ボックスの見出しは `英語名 / 日本語名`、各カラムの末尾は日本語での意味を表す。英語名は実装時の候補であり、物理テーブル名・カラム名を確定するものではない。

```mermaid
erDiagram
    USERS ||--o{ AUTH_SESSIONS : 認証状態を持つ
    AUTH_SESSIONS["AUTH_SESSIONS / 認証セッション"] {
        identifier id PK "セッション記録ID（ULID）"
        identifier user_id FK "認証済みユーザーID"
        string token_hash UK "ランダムトークンの照合用ハッシュ"
    }
    USERS ||--o{ COLLECTIONS : 所有する
    COLLECTIONS ||--o| COLLECTION_SCHEDULES : 設定する
    COLLECTIONS ||--o{ WATCH_TARGETS : 含む
    WATCH_TARGETS ||--o{ INFORMATION_SOURCES : 持つ

    USERS ||--o{ GENERATION_JOBS : 所有する
    COLLECTIONS o|--o{ GENERATION_JOBS : 生成元になる
    GENERATION_JOBS ||--o{ GENERATION_ATTEMPTS : 実行される
    GENERATION_ATTEMPTS ||--o| REPORTS : 生成する

    REPORTS ||--o{ REPORT_TARGET_RESULTS : 含む
    REPORT_TARGET_RESULTS ||--o{ REPORT_FACTS : 事実を持つ
    REPORT_TARGET_RESULTS ||--o{ REPORT_SOURCES : 参照する
    REPORT_FACTS ||--o{ FACT_SOURCES : 出典を持つ
    REPORT_SOURCES ||--o{ FACT_SOURCES : 引用される
    REPORT_TARGET_RESULTS ||--o{ REPORT_SOURCE_FAILURES : 取得失敗を記録する

    USERS["USERS / ユーザー"] {
        identifier id PK "ユーザーID"
        string login_id UK "ログインID（一意）"
        string password_hash "パスワードハッシュ"
        datetime created_at "作成日時"
        datetime updated_at "更新日時"
    }

    COLLECTIONS["COLLECTIONS / コレクション"] {
        identifier id PK "コレクションID"
        identifier user_id FK "所有ユーザーID"
        string name "コレクション名"
        text research_instruction "調査方針"
        boolean enabled "有効状態"
        string initial_lookback_mode "初回の更新確認期間の決め方（初期値AI）"
        int initial_lookback_days "初回に遡る日数（日数指定時のみ、1〜365）"
        int display_order "表示順"
        datetime created_at "作成日時"
        datetime updated_at "更新日時"
    }

    COLLECTION_SCHEDULES["COLLECTION_SCHEDULES / 生成スケジュール"] {
        identifier id PK "生成スケジュールID"
        identifier collection_id FK, UK "コレクションID（一意）"
        string cron_expression "cron式"
        datetime created_at "作成日時"
        datetime updated_at "更新日時"
    }

    WATCH_TARGETS["WATCH_TARGETS / ウォッチ対象"] {
        identifier id PK "ウォッチ対象ID"
        identifier collection_id FK "コレクションID"
        string name "ウォッチ対象名"
        text instruction "AIへの補足指示"
        boolean enabled "有効状態"
        int display_order "表示順"
        datetime created_at "作成日時"
        datetime updated_at "更新日時"
    }

    INFORMATION_SOURCES["INFORMATION_SOURCES / 情報源"] {
        identifier id PK "情報源ID"
        identifier watch_target_id FK "ウォッチ対象ID"
        string name "情報源名"
        string url "情報源URL"
        text instruction "AIへの補足指示"
        datetime created_at "作成日時"
        datetime updated_at "更新日時"
    }

    GENERATION_JOBS["GENERATION_JOBS / 生成ジョブ"] {
        identifier id PK "生成ジョブID"
        identifier user_id FK "所有ユーザーID"
        identifier collection_id FK "生成元コレクションID（削除後NULL）"
        string collection_name "Job作成時のコレクション名"
        json input_snapshot "Job作成時の生成入力"
        datetime scheduled_at "実行予定日時"
        datetime queued_at "キュー登録日時"
        string status "ジョブ状態"
    }

    GENERATION_ATTEMPTS["GENERATION_ATTEMPTS / 生成試行"] {
        identifier id PK "生成試行ID"
        identifier generation_job_id FK "生成ジョブID"
        int attempt_number "試行番号"
        datetime started_at "実行開始日時"
        datetime heartbeat_at "workerの最終生存確認日時"
        datetime finished_at "実行終了日時"
        string status "試行状態"
        string failure_type "失敗種別"
    }

    REPORTS["REPORTS / レポート"] {
        identifier id PK "レポートID"
        identifier generation_attempt_id FK, UK "生成試行ID（一意）"
        text body_markdown "生成済みMarkdown本文"
        text summary_markdown "今回の変化のMarkdown断片"
        datetime updates_started_at "更新・新着情報の確認開始日時"
    }

    REPORT_TARGET_RESULTS["REPORT_TARGET_RESULTS / 対象別調査結果"] {
        identifier id PK "対象別調査結果ID"
        identifier report_id FK "レポートID"
        identifier target_id "生成時のウォッチ対象ID（履歴値）"
        string target_name "生成時のウォッチ対象名"
        int display_order "表示順"
        string status "調査状態"
        text ai_summary_markdown "AIによる整理のMarkdown断片"
    }

    REPORT_FACTS["REPORT_FACTS / 確認済み事実"] {
        identifier id PK "確認済み事実ID"
        identifier report_target_result_id FK "対象別調査結果ID"
        string fact_kind "現在状態または更新・新着の区分"
        text content_markdown "事実のMarkdown断片"
        int display_order "表示順"
    }

    REPORT_SOURCES["REPORT_SOURCES / レポート情報源"] {
        identifier id PK "レポート情報源ID"
        identifier report_target_result_id FK "対象別調査結果ID"
        identifier source_id "生成時の登録情報源ID（履歴値、発見時はNULL）"
        string source_kind "情報源の由来（registered/discovered）"
        string source_name "情報源名"
        string source_url "出典URL"
    }

    FACT_SOURCES["FACT_SOURCES / 事実の出典"] {
        identifier id PK "事実の出典ID"
        identifier report_fact_id FK "確認済み事実ID"
        identifier report_source_id FK "レポート情報源ID"
    }

    REPORT_SOURCE_FAILURES["REPORT_SOURCE_FAILURES / 情報源取得失敗"] {
        identifier id PK "情報源取得失敗ID"
        identifier report_target_result_id FK "対象別調査結果ID"
        identifier source_id "生成時の登録情報源ID（履歴値、発見時はNULL）"
        string source_kind "情報源の由来（registered/discovered）"
        string source_name "情報源名"
        string source_url "情報源URL"
        string reason "失敗理由"
    }
```

`identifier` はULIDを表す。図では論理的な型だけを示し、PostgreSQL上の物理型はORMなどの選定と合わせて決める。

## 読み方

- `USERS` はログイン可能な利用者。ユーザー作成とパスワード再設定は、画面ではなく管理コマンドで扱う。
- `AUTH_SESSIONS` はUserに属する認証状態を表す。Cookieのトークン照合と失効の要件は[認証セッション](#認証セッションissue-1での方式合意)を参照する。
- `COLLECTIONS` はユーザーごとの調査単位。調査方針、停止状態、表示順、初回の更新確認期間の決め方を持つ。`initial_lookback_mode` はAIに任せる方式と日数指定方式を区別し、初期値はAIに任せる方式とする。日数指定の場合だけ、1以上365以下の `initial_lookback_days` を使う。
- `WATCH_TARGETS` はコレクションに属する。対象をアプリ全体で共通化せず、別コレクションでは別の設定として登録する。対象名を必須、AIへの補足指示を任意とする。
- `INFORMATION_SOURCES` はウォッチ対象に0件以上紐付く。登録する場合は名称とURLを必須、AIへの補足指示を任意とする。初期MVPでは同じウォッチ対象内のURL重複を許可する。
- `COLLECTION_SCHEDULES` は日本時間のcron式を表す。1コレクションにつき最大1件とし、`collection_id` の一意制約で保証する。
- `GENERATION_JOBS` は予定された生成を表す。ユーザーに属し、Job作成時のコレクション名と生成入力のJSONスナップショットを保持する。待機中はAttemptを持たず、workerが処理を開始した時点でAttemptを持つ。`collection_id` は現在存在するCollectionへの任意の参照であり、Collection削除後は `ON DELETE SET NULL` によりNULLとなる。生成履歴の起点として、初期MVPでは削除しない。
- `GENERATION_ATTEMPTS` はworkerによる実際の1回の実行を表し、必ず1つのGenerationJobを参照する。実行開始・最終heartbeat・終了時刻と成功・失敗などの結果を記録する。初期MVPでは1つのJobにつき最大1件だが、将来retryする場合は複数件を持てる。
- `REPORTS` は成功したGenerationAttemptにだけ紐付く生成済みレポート。所有Userとコレクション名はGenerationAttemptを介してGenerationJobから取得する。AIの構造化出力からアプリが組み立てたMarkdown本文と、今回の変化を表すMarkdown断片をDB内に保持し、閲覧時は保存済みの本文を表示して、AIや情報源を再実行しない。
- `REPORT_TARGET_RESULTS` はレポート内の対象ごとの結果。生成時の `target_id` を履歴値として持つが、現在のウォッチ対象設定への外部キーにはしない。同じReport内で同じ `target_id` を重複させない。
- `REPORT_FACTS` は、現在状態または更新・新着の事実のMarkdown断片を表す。
- `REPORT_SOURCES` は対象ごとに利用できた情報源を保持する。Collection設定からコピーした `registered` と、AIが生成中に見つけた `discovered` を区別する。`registered` は生成時の `source_id` を履歴値として持ち、`discovered` の `source_id` はNULLとする。どちらも現在設定への外部キーにはしない。
- `FACT_SOURCES` は事実と `REPORT_SOURCES` の対応を表す。同じ情報源を複数の事実から参照しても、名称とURLを重複保存しない。事実と情報源は同じ `REPORT_TARGET_RESULTS` 配下であることをアプリで検証し、同じ事実と情報源の組み合わせを重複させない。
- `REPORT_SOURCE_FAILURES` は一部情報源の取得失敗を表し、こちらも `registered` と `discovered` を区別する。情報源の一部が失敗しても、レポート全体は保存できる。

`queued` または `running` のJobがある間はコレクションを削除できない。すべてのJobが `succeeded` または `failed` になった後にコレクションを削除すると、`ON DELETE CASCADE` によりコレクション、ウォッチ対象、情報源、cronスケジュールを物理削除する。完了済みのJob、Attempt、Reportは削除せず保持する。

## 保存とバックアップ

レポートのMarkdown本文は、構造化データと同じDBを正本とする。初期MVPではDBバックアップと外部アーカイブを実装しない。将来、AWS側のDBバックアップをDB全体の正式な復旧手段、非公開GitリポジトリへのMarkdown保存を本文の副次アーカイブとして追加する。Gitへの保存はDB保存後の独立した処理とし、失敗しても保存済みReportの成功状態を変更しない。

初期のDB用EBS分離・EC2削除時の保持は、正本データをOS・アプリと別ディスクに置いてEC2と連動して削除しないためのものであり、バックアップではない。DB破損や誤削除からの復元は保証しない。

将来RDSへ移す際は、自動バックアップの可否・保持期間などを具体構成の選定時に確認する。初期MVP対象外という合意は、将来利用するRDSの標準機能を無効化する指示ではない。初期EC2構成も将来の移行も、今回の合意だけではバックアップ設定や復元手順・試験を確定せず、データ復旧を保証しない。失って困る実データを継続運用する前に方針を再確認する。

## 初期インデックス方針

初期MVPでは、次の検索経路を支えるインデックスを用意する。主キーと一意制約によって作られるインデックスは重複して作らない。実際のインデックス定義はPostgreSQLと採用するDBアクセス方式に合わせて確認する。

- 一意制約: `auth_sessions(token_hash)`、`users(login_id)`、`collection_schedules(collection_id)`、`generation_jobs(collection_id, scheduled_at)`、`generation_attempts(generation_job_id, attempt_number)`、`reports(generation_attempt_id)`、`report_target_results(report_id, target_id)`、`fact_sources(report_fact_id, report_source_id)`。
- 設定一覧: `collections(user_id, display_order, id)`、`watch_targets(collection_id, display_order, id)`、`information_sources(watch_target_id, id)`。
- Jobの一覧と処理: `generation_jobs(user_id, scheduled_at, id)`、`generation_jobs(status, scheduled_at, id)`、`generation_jobs(collection_id, status)`。
- レポート配下の取得: `report_target_results(report_id, display_order, id)`、`report_facts(report_target_result_id, display_order, id)`、`report_sources(report_target_result_id, id)`、`report_source_failures(report_target_result_id, id)`。

これにより、ユーザーの日付別履歴、コレクション別履歴、workerによる待機Job取得、Collection削除前の稼働中Job確認、外部キーの参照確認、表示順に沿った子要素取得を支える。初期MVPでは、Markdown本文の全文検索、`input_snapshot` JSON内の検索、情報源URL検索のインデックスは作らない。実装後に代表的な一覧・取得クエリの実行計画を確認し、DBやORMが自動作成するものとの重複を除き、不足が確認された場合だけ追加する。

## 物理設計・実装で具体化すること

- PostgreSQLのバージョン、ORM、物理テーブル名・カラム名、データ型、文字数上限。
- ULIDの保存・生成・検証方法、日時とJSONの物理型。
- NULL・CHECK制約を含む具体的なDDLとmigration方式。
- Collection削除とJob作成、workerと停止監視の競合に使う具体的なロック・条件付き更新方式。
- 主要クエリと実行計画に基づくインデックスの調整。

Markdownライブラリ、timeout・heartbeat間隔、queue・監視などの実行方式は[システム設計](system-design.md)とIssue #7で具体化する。

## Issue #53の認証物理設計（保存構成と型に合意）

対象をUserと認証セッションの2テーブルに絞り、文字列をtext、トークンハッシュをbyteaで保存する構成に合意した。ID・トークンハッシュの重複拒否、Userへの外部キー、ULIDの検証をDBでも行う。次節の旧AI案を採用する決定ではない。下表は合意した保存構成・型を具体化したもので、SQL上の細かな制約・既定値・索引・符号化形式は実装時に確認する。migrationには[gooseによる番号付きSQL](technical-direction.md#migrationツールgoose採用)を使う。ドライバー・ツールの具体版は別途決める。

| 保存先 | PostgreSQL型 | 制約・役割（細部は実装時に確認） |
|---|---|---|
| `users.id` | `text` | 主キー。26文字の正規ULIDを検証 |
| `users.login_id` | `text` | NOT NULL・UNIQUE。小文字の `a-z`・数字・`_`・`-`、1〜64文字をCHECK。正規化はアプリで行う |
| `users.password_hash` | `text` | NOT NULL。方式・パラメーター・saltを含むハッシュ文字列を保存。具体的な符号化・上限は実装時に確認 |
| `users.created_at` / `updated_at` | `timestamptz` | NOT NULL。Userの作成・更新日時。日時を持つ方針は既存合意。具体型はtimestamptz、既定値はCURRENT_TIMESTAMPを使用 |
| `auth_sessions.id` | `text` | 主キー。認証トークンとは別のULIDを検証 |
| `auth_sessions.user_id` | `text` | NOT NULL、Userへの外部キー。参照中のUser削除はRESTRICT |
| `auth_sessions.token_hash` | `bytea` | NOT NULL・UNIQUE、32byteをCHECK。元トークンのSHA-256の結果を保存 |

文字列はtext、SHA-256の生byte列はbyteaを使う。ULIDをchar(26)で扱う場合の空白paddingや、トークンハッシュを文字列化してからDB保存する変換を避ける。長さ・文字種は型だけに任せずCHECKで検証し、主キー・一意制約の索引を重複作成しない。追加の索引・照合順序・作成時の既定値等は実装時に確認する。独自DB拡張はこの案に含めない。

セッションに期限・最終アクセス日時は追加しない。セッション作成日時の要否は未決定とし、旧AI案にあることだけで追加しない。1 Userに複数セッションを持てる既存関係を維持する。User作成コマンドとAPIの権限分離、DBからの所有者昇格拒否等はDDLの設計と合わせて検証する。

一次情報：[PostgreSQL文字列型](https://www.postgresql.org/docs/current/datatype-character.html)、[バイナリー型](https://www.postgresql.org/docs/current/datatype-binary.html)、[制約](https://www.postgresql.org/docs/current/ddl-constraints.html)。保存構成・型の合意と現在のDDLは次のとおり。実行した検証結果と未確認の範囲はIssueへ記録する。

現在のDDLは [goose migration](../backend/db/goose/000001_create_auth.sql) で管理する。ID・login_idはASCII条件を明確にするためC照合順序とCHECKを使い、ULIDは先頭0〜7の正規大文字26文字を検証する。Userの日時はtimestamptzとCURRENT_TIMESTAMPを使う。セッション作成日時・期限・最終アクセス日時は追加しない。ハッシュ保存には[共通Argon2id](password-hashing.md)のPHC形式を使う。NFCは保存前・照合前の入力へ適用し、生パスワードをDBへ保存するカラムは追加しない。DBは現段階ではハッシュ文字列の非空だけを検証する。実行手順と権限は[ローカルPostgreSQL](local-postgresql.md#テーブルmigration)を参照する。以下の旧AI案のSQLファイルや制約を現在の正本とはしない。

### 用途別のDB権限（合意済み）

通常APIと管理操作を分ける大枠に加え、今回の接続用途を通常API・User作成コマンド・goose migrationに分ける方針に合意した。これは接続用途の分担であり、所有者用NOLOGINロール等を含む物理的なロール数を3つに固定するものではない。

| 接続用途 | 許可する操作 | 許可しない操作 |
|---|---|---|
| 通常API | usersのSELECT、auth_sessionsのSELECT・INSERT、#54でDELETEを追加 | User作成・更新・削除、セッション更新、DDL、DBロール管理、所有者への昇格 |
| User作成コマンド | usersのINSERT | 通常の全件読取、既存Userの更新・削除、セッション操作、DDL、DBロール管理 |
| goose migration | 対象スキーマのDDL、gooseの適用済みバージョン管理 | DBロールの作成・管理。通常APIからこの接続情報を使うこと |

初期のDB・ロール作成は別の管理操作とし、APIやUser作成コマンドへsuperuserを渡さない。対象テーブルの所有権と所有者ロールへのmembershipも分け、通常APIがSET ROLE等でDDL権限を得られないようにする。接続に必要なCONNECT・schema USAGE等、具体ロール名・資格情報の注入方法・goose用の所有権は実装時に具体化する。接続情報をそれぞれ用意する手間は増すが、通常APIの不具合等で変更できる範囲を限定できる。

これはPostgreSQLへの接続権限であり、アプリのログインUserの区別とは別物。認証済みUserが自分の情報だけを取得できるAPIの認可も維持する。#54のDELETE追加は[ログアウト保存処理](#issue-54のログアウト保存処理)に従う。#58の再設定専用ロールの権限と索引は[再設定の詳細](password-reset.md#最小db権限と索引)に従う。[PostgreSQLのロール](https://www.postgresql.org/docs/current/user-manag.html)・[権限](https://www.postgresql.org/docs/current/ddl-priv.html)を根拠とする。用途別の分担の合意と、以下のローカル初期設定・テーブル権限の実装範囲を区別する。

現在のローカル初期設定では、接続ロールを `watchbrief_api`・`watchbrief_user_creator`・`watchbrief_password_resetter`・`watchbrief_migrator` とし、migration用が `app` schemaを直接所有する。API・User作成・再設定用は所有者へのmembershipを持たない。手順・秘密ファイル・初期権限は[ローカルPostgreSQL](local-postgresql.md#用途別の初期設定)で管理する。上表のSELECT/INSERTは版1、セッションDELETEは版2のmigrationで付与する。実行した権限試験と未検証範囲はIssueへ記録する。

## Issue #54のログアウト保存処理

**合意済み**：`token_hash` の一意検索を条件に `app.auth_sessions` の対象行を物理削除する。既存の一意索引を利用し、失効状態・時刻等のカラムや索引は追加しない。削除件数0も成功とし、通信断後の再試行を可能にする。DB側の確定を待ってからCookieを削除する。

現在のgooseに `000002_logout_session.sql` を追加し、API用 `watchbrief_api` にauth_sessionsのDELETEを付与する。Downはこの権限のREVOKEだけで、削除済みセッションを復元しない。User作成用ロールのセッション権限、APIのUser更新・DDL・ロール管理権限は追加しない。

これはテーブル単位のDB接続権限であり、DBロールがアプリUserごとの行制限を保証するものではない。HTTP受付で検証したCookieのハッシュだけをユースケース・保存アダプターへ渡し、固定の条件付きSQLで対象を絞る。呼び出し側からUser IDやセッション記録IDを指定して削除するAPIは追加しない。パスワード再設定による全既存セッション削除と競合制御は[再設定の詳細](password-reset.md)を参照する。

## Issue #53の認証物理スキーマ

以下は旧AI案の物理設計を参考として保持したものであり、今回の採用決定ではない。[現在の基本設計案](system-design.md#issue-53の基本設計)に合わせ、実装前に物理型・制約・索引・権限・migrationを再確認する。Vue 3・TypeScript・Vite・PrimeVueの選定による論理テーブル・関係・業務制約の変更はない。その他のテーブルの物理設計も確定しない。DDLの正本は `backend/db/migrations/000001_auth.up.sql`。PostgreSQL 18.6・SQL＋sqlc・pgx/v5を検証対象とし、migrationの実行手順は[ローカル起動](local-development.md)を参照する。

| 保存先 | 型・制約・索引 |
|---|---|
| users.id / auth_sessions.id | `text COLLATE "C"`、主キー、26文字の正規ULIDをCHECK（先頭0〜7、Crockford Base32大文字） |
| users.login_id | `text COLLATE "C" NOT NULL UNIQUE`、`^[a-z0-9_-]{1,64}$` をCHECK。正規化はAPI・コマンドで行う |
| users.password_hash | `text NOT NULL`、80〜512文字をCHECK。Argon2id PHC形式の厳密検査は共通hash処理で行う |
| users.created_at / updated_at | `timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP`。UTC接続設定。User作成時は同値。更新機能は #58で更新する |
| auth_sessions.user_id | `text COLLATE "C" NOT NULL`、users.idへのFK・ON DELETE RESTRICT、非一意B-tree索引 |
| auth_sessions.token_hash | `bytea NOT NULL UNIQUE`、32byteをCHECK。ランダムtoken元byte列のSHA-256。生tokenは保存しない |
| auth_sessions.created_at | `timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP`。認証セッション作成時刻。期限判定には使用しない |

ULIDはGoの `oklog/ulid/v2` とcrypto/randで生成する。整数やUUID型へ変換せずtextで保持し、`char(26)`の空白paddingや独自DB extensionを避ける。主キー・一意制約の索引を重複作成しない。セッションの時間失効・最終アクセス日時は追加しない。ログアウトでの削除／無効化は #54、パスワード再設定の競合制御と更新は #58で具体化する。

| ロール | 付与する権限 |
|---|---|
| watchbrief_owner | NOLOGIN、public schema・table所有者。通常アプリはメンバーにしない |
| watchbrief_migrator | LOGIN、NOINHERIT、ownerのメンバー。明示したmigration transaction内でSET ROLE。DB role作成権限なし |
| watchbrief_api | LOGIN、schema USAGE、users SELECT、auth_sessions SELECT/INSERTのみ。User追加・変更、session削除、DDL、DB role管理は不可 |
| watchbrief_user_admin | LOGIN、schema USAGE、users INSERTのみ。読み取り・DDL・role管理は不可。Web User作成用でありDB管理者とは異なる |
| bootstrap | 専用ローカルcluster初期化とDB/role作成の管理者。資格情報をAPIへ渡さない |

PUBLICからdatabaseのCONNECT/CREATE/TEMPとpublic schema権限を剥がし、必要なCONNECTを個別付与する。全LOGIN roleへNOSUPERUSER/NOCREATEDB/NOCREATEROLE/NOREPLICATION/NOBYPASSRLSを明示する。migrationは番号付きSQLをpsqlで明示適用し、schema_migrationsの版・DDLを同じtransactionで確定する。APIの起動時にDDLを実行しない。権限・制約の試験SQLは `backend/db/verify.sql`。実行状況は[検証記録](verification-issue-53.md)を参照する。

## Issue #56のCollection物理設計

委任に基づく実装判断として、既存論理モデルのCollection・CollectionSchedule・WatchTarget・InformationSourceをgoose版3へ具体化した。IDは既存と同じtext/C照合・正規ULID CHECK、現在設定の親子はCASCADE、User所有者はRESTRICT。Scheduleのcollection_idは一意。初回lookbackはaiなら日数NULL、daysなら1〜365をCHECKし、NULLによる条件すり抜けも拒否する。名前・cron・URLは非空text、任意の指示は既定空文字、enabledは既定false、display_orderはintegerで一意制約なし。設定4種の作成・更新日時はtimestamptz。

索引はcollections(user_id,display_order,id)、watch_targets(collection_id,display_order,id)、information_sources(watch_target_id,id)。Scheduleの一意索引と主キーは重複作成しない。URLの一意制約は追加しない。通常APIに4テーブルのSELECTだけを付与し、User作成ロールの権限を増やさない。旧migrationは編集せず、API起動前の明示migrationを維持する。

設定をONにするには有効対象とScheduleが必要という業務ルールは維持する。今回編集APIはなく、管理seedは常に停止中Collectionと有効対象・Scheduleを原子的に作る。#18で編集経路を追加する際には、同じトランザクションでのON条件・停止・削除条件を実装・検証する。#57の履歴への外部キーは今回先取りしない。版3のDownは現在設定の全削除になるため、通常操作・検証では実行しない。

## 保存Reportの物理化（Issue #57）

委任に基づく実装判断として `000004_saved_reports.sql`・`000005_immutable_history_links.sql`・`000006_active_job_collection.sql` でJob・Attempt・Reportと対象結果・事実・出典・事実出典の対応・取得失敗を物理化する。既存migrationは変更しない。識別子は既存と同じULID形式の `text COLLATE "C"`、時刻は `timestamptz`、入力snapshotはobject型のJSONBとする。履歴上のtarget_id/source_idはULID検証のみを行い、現在設定への外部キーを持たない。

Job.user_idはNOT NULL/RESTRICT、Collection参照はSET NULL（NULLは完了履歴のみ許可）、履歴内のFKはRESTRICTとする。本文・対象名等の必須値、状態、失敗分類、started≤heartbeat≤finished、登録元source_idの有無をCHECKで制限する。Attemptは初期MVPの1Job最大1件をUNIQUEとattempt_number=1で制約し、将来retry時はmigrationで変更する。事実区分は `current_state` / `update` とする。対象結果statusの業務上の意味は既存の3状態（`重要な変化あり`・`重要な変化なし`・`調査できませんでした`）とする。今回のfixture用の実装判断として日本語値 `重要な変化あり` を保存する。DBは非空文字列を制約し、一般的な保存enumと生成時の検証方式はWorker実装時に具体化する。

成功AttemptとReportの1対1、JobとAttemptの状態一致、queued時のAttempt不在、queued_at≤started_at、updates_started_at≤started_atはトランザクション末尾の遅延制約triggerで確認する。これにより成功状態とReportを同じトランザクション内で順序を問わず保存でき、片側だけをcommitできない。Job/Attempt/ReportのID、Attempt→Job・Report→Attemptの親参照、試行番号、Jobの所有者・名前・入力snapshot・予定時刻・登録時刻の変更、Collection参照の付け替えと、実行前/実行中Collection参照の解除はtriggerで拒否する。事実と出典の対象一致は既存方針どおり書込側が検証する。現在の書込経路は固定した対応関係を持つ管理seedのみである。

一覧は所有User・予定時刻・ID、処理対象は状態・予定時刻・ID、Collection削除判定はCollection・状態の索引を使う。配下の対象・事実・出典・失敗の取得索引、出典から対応表への逆引き索引も作る。APIは新しい8テーブルをSELECTできるが、INSERT/UPDATE/DELETE/DDL権限は持たない。

テーブル横断条件をCHECKに埋め込まず、[PostgreSQL公式の制約](https://www.postgresql.org/docs/18/ddl-constraints.html)と[遅延制約trigger](https://www.postgresql.org/docs/18/sql-createtrigger.html)の性質に従う。生成処理・監視・自動retryをこのmigrationで実装したとは扱わない。

管理seedの現行fixtureはv3で、対象状態、出典付きcurrent_stateとupdate、本文、入力snapshotを整合させる。snapshotはschema_version、調査方針、初回確認方針、有効対象・情報源の履歴値を含む。検証途中の旧v1/v2履歴は入力不変の方針に従って非上書きで保持するが、現行seedの参照例にはしない。新規環境ではv3だけを追加する。

取得失敗の本文表示は正本のルールに従って情報源の名称・URLだけとし、reasonは構造化行に保持して本文へ含めない。

## Collection本体の新規保存（Issue #18）

停止中の本体作成と、同じ要求の再試行で重複作成しない方式に合意した。実装判断としてgoose版9にcollection_creation_requestsを追加する。現在のcollectionsの型・既定停止状態と配下関係は維持する。

| 列 | 物理型・制約 | 役割 |
|---|---|---|
| user_id | text/C、NOT NULL、usersへRESTRICT | 要求の所有者 |
| request_key | text/C、小文字UUID v4のCHECK | 1回の作成操作を識別する値。エンティティIDではない |
| input_digest | bytea、32byte CHECK | 作成入力の固定順JSONのSHA-256。設定全文は重複保存しない |
| collection_id | text/C、UNIQUE、collectionsへSET NULL | 作成結果。削除後はNULLで旧要求の復活を防止 |

主キーは(user_id,request_key)。別Userの同じ番号は別要求とする。主キー索引とcollection_idの一意索引以外は追加しない。要求記録は削除後も保持し、この段階では期限・自動消去を追加しない。業務エンティティのULID方針は変更しない。

本人の作成処理はhashtextextended(user_id,18)のtransaction advisory lockで直列化する。認証のcredential lockとは別の入力・seedを使う。Read Committedにより待機解除後のSELECTで直前に確定した要求記録を読めるようにする。新規Collectionと要求記録は同じトランザクションで保存し、片側だけを残さない。番号・入力が同じなら既存ID、不一致または削除済みなら409。本人の最大display_order+1へ追加し、既存行を変更しない。整数上限を超える場合も部分保存せず失敗させる。後続の並べ替え実装ではこの作成処理との競合も扱う。

APIへcollectionsのid・user_id・name・research_instruction・initial_lookback_mode・initial_lookback_days・display_orderの列INSERTと、要求記録のSELECT/INSERTだけを追加する。enabled・作成更新日時はDB既定値でありINSERTを許可しない。設定のUPDATE/DELETE、配下への書込、要求記録のUPDATE/DELETE、User更新・DDL・ロール管理は追加しない。所有者の行制限はAPIのセッション由来条件で行い、DB接続権限だけでUser分離を保証すると解釈しない。

版9のDownは要求記録を削除するため通常操作に含めない。新規保存の[API契約](API仕様/post-api-collections.md)と[検証入口](../backend/README.md#collection本体の新規保存issue-18)を参照する。旧版3のSELECT-onlyは当時の範囲として保持する。

## Collection本体の編集（Issue #74）

版と更新要求番号で競合検出と再試行を区別する方式に合意した。実装判断としてgoose版10でcollections.versionをbigint・NOT NULL・既定1・正数CHECKとして追加する。既存行は版1から開始する。JSONは精度を失わない十進文字列で返し、updated_atは更新日時として維持して競合照合には使わない。

collection_update_requestsはuser_id（usersへRESTRICT）、request_key（小文字UUID v4）、collection_id（collectionsへSET NULL）、input_digest（32byte bytea）、result_version（bigint・2以上）を持ち、主キーは(user_id,request_key)。索引は主キーだけとし、現在の検索は本人＋番号による。ID・編集元版・本体4項目の固定構造JSONのSHA-256を記録し、設定全文を複製しない。作成要求とは別に保持し、今回の段階では期限・自動消去を追加しない。削除後の記録からCollectionを復活させない。

既存作成のhashtextextended(user_id,18)のtransaction advisory lockを共有し、同じUserの要求記録と保存を直列化する。Read Committedで待機解除後に先行保存を読み、所有行確認→保存済み要求照合→停止状態/版照合→条件付きUPDATE→要求INSERT→commitとする。更新版・updated_at・本体と要求記録は一体で確定する。同じ要求の再送は要求記録の保存結果を返すだけとし、新しい現在値や版を変更しない。bigint上限を超える更新は全rollbackとする。将来の更新経路は版増加とこの排他との整合を守る。

APIに追加する権限は、本体のname・research_instruction・initial_lookback_mode・initial_lookback_days・version・updated_atの列UPDATEと更新要求記録のSELECT/INSERTだけ。enabled・display_order・所有者・作成日時・ID、配下設定、生成履歴、作成要求記録には更新権限を与えない。所有者条件は引き続きアプリが担い、DB権限だけでUser分離を保証しない。元の作成要求のinput_digestは編集後も元の入力に対応する。

版10のDownは版と再試行記録を削除するため通常操作に含めない。旧版は編集せず、通常起動への自動migrationを追加しない。[更新API](API仕様/patch-api-collections.md)と[検証入口](../backend/README.md#collection本体の編集issue-74)を参照する。

## WatchTarget追加・編集（Issue #78）

[合意した入力範囲](product-definition.md#停止中collectionのwatchtarget追加編集issue-18範囲合意済み)は既存watch_targetsのname・instructionに対応する。goose版11でAPIへ必要列INSERT（id・collection_id・name・instruction・enabled・display_order）とUPDATE（name・instruction・updated_at）を追加した。SELECTは既存権限を使う。版11時点では対象削除・有効状態更新・履歴更新・要求記録UPDATEを許可しなかった。enabledのDB既定falseや既存行は変更せず、新規対象は保存経路が明示的にtrueを設定する。

既存の本人単位transaction advisory lockとcollection_update_requestsを共有する。本体・対象変更・Collectionの版の1増加・要求記録は同じtransactionで確定する。既存対象は所有Collectionへの所属を条件にname・instruction・updated_atだけを変更する。別Collectionの対象は他者所有／不存在と同じ404として全rollbackする。新規対象はAPI側でULIDを生成し、既存の最大display_order+1で末尾へ追加する。整数の上限超過も全rollbackとする。省略した対象、既存対象の状態・順序・情報源は変更しない。

commit済み要求の再送では新規IDを生成せず元の成功結果を返し、画面が詳細を再取得する。digestは任意targetsのomitemptyで旧形式を維持し、新形式だけに対象変更を含める。空配列は省略と同じ対象変更なしとして扱う。旧形式の成功要求も再送可能とし、元の作成要求記録は変更しない。対象保存・要求記録挿入・版上限等の失敗は全rollbackとする。

版11はテーブル・カラム・既存データを変更しない権限追加である。既存migrationは変更せず、通常起動への自動migrationを追加しない。通常DBと#21配備版への適用は含めず、別途固定版と明示操作で扱う。Downは追加権限を剥がすが、通常の切り戻しはアプリ版を戻し、旧版成功要求の再試行互換を保つ。[更新API](API仕様/patch-api-collections.md#watchtarget追加編集への拡張issue-78)と[隔離検証](../backend/README.md#本体とwatchtargetの一括保存issue-78)を参照する。

## WatchTarget表示順変更（Issue #100）

既存 `watch_targets` の `display_order` と `(collection_id, display_order, id)` 索引を使い、論理テーブル・列・indexは追加しない。新しいgoose版は `watchbrief_api` へ `watch_targets.display_order` の列UPDATEだけを付与する。`updated_at` は版11で付与済みの権限を使い、enabled・ID・collection_id・情報源・生成履歴・DDL/role管理への権限は増やさない。Downは新しい `display_order` 権限だけをREVOKEし、既存UPDATE権限を変更しない。

API要求は既存PATCHの任意 `target_order` に、保存済み対象の `{id: ULID}` または新規行の `{client_key: UUIDv4}` を全件列挙する。新規 `targets` 行はclient_keyを持ち、そのキーとtarget_orderは任意・末尾の `omitempty` としてdigestへ含める。旧payloadではいずれも省略され、既存 `collection_update_requests` の入力digest/replayバイト列を変えない。新しい要求の検証は既存本人lock namespace 18、要求再送照合、Collection versionの順序を維持する。

対象集合と順序を検証後、既存変更行を更新し新規行を追加し、最終順を同じtransactionで適用する。target_order付き新規行は一時的に安全なdisplay_orderでINSERTして完全列から最終値へ更新し、既存値の整数上限+1に依存しない。target_orderなしの旧要求は既存のMAX+1で末尾追加する。現在の `display_order,id` 順と希望ID列が同じなら同値/疎な値を正規化せず、対象順序行は更新しない。変化時は0始まり連番を用い、値が変わる対象だけ `display_order,updated_at` を更新する。既存PATCHに従ってCollection versionは受理された新規保存ごとに一度進め、順序・対象変更・要求記録のどれかで失敗した場合は全rollbackする。新規総数上限、順序一意制約、追加index、専用要求表は設けず、既存要求記録を再利用する。

専用隔離DBでmigration Up/Downと許可列・拒否列、複数対象/同値/疎な順序、同一要求再送、版競合、処理途中失敗rollback、既存PATCH replayを確認する。通常DB・配備DBには適用しない。[API](API仕様/patch-api-collections.md#watchtarget並べ替えへの拡張issue-100)を参照する。

## WatchTarget有効状態更新（Issue #103）

既存 `watch_targets.enabled` を使い、列・index・制約は追加しない。goose版16で `watchbrief_api` へ `watch_targets.enabled` のUPDATE列権限だけを追加する。版11の `name`/`instruction`/`updated_at` と版15の `display_order` のUPDATE権限を維持し、Downは `enabled` だけをREVOKEする。ID/collection_id、Collection自身のenabled、配下情報源、履歴、要求記録のUPDATE/DELETE、DDL/role管理は許可しない。

既存PATCHの対象変更行に任意の `enabled` bool を追加する。省略は既存状態を保持し、明示falseはJSON/digestに残る。enabledは保存済み対象だけに許可し、新規id:null行は要求値を受け付けず、既存のINSERTがtrueを設定する。既存UPDATE列の変更・状態更新・対象順更新・Collection version・要求記録は1 transaction内で保存する。ON/OFF切替だけでは配下InformationSourceを変更/削除しない。同じ要求で明示編集されたInformationSourceは既存契約どおりに保存する。Job/Attempt/Report/input_snapshotは常に不変とする。専用隔離DBで版16 Down後にenabledのUPDATE拒否と他の編集/順序列権限の保持、Up後の許可を実動作とカタログの両方で確認する。[API](API仕様/patch-api-collections.md#watchtargetの有効状態変更issue-103)を参照する。

## 情報源追加・編集（Issue #18）

既存information_sourcesの列/外部キー/索引を使用し、migration 12でAPIへ必要列INSERT(id,watch_target_id,name,url,instruction)とUPDATE(name,url,instruction,updated_at)を付与する。DELETEはIssue #106のmigration 17で追加する。親ID/ID変更の権限は付与せず、旧migration・既存データ・過去要求は変更しない。所属検証はCollection→対象→情報源の条件を持つSQLで行う。本体・対象・情報源・全体版・更新要求は既存本人単位lockの同一transactionで確定する。通常起動/配備へのmigration自動適用は追加しない。

入力・保存契約は[正本](product-definition.md#停止中collectionの情報源追加編集issue-18)と[更新API](API仕様/patch-api-collections.md#情報源追加編集への拡張issue-18)を参照する。

## 保存済み情報源削除（Issue #106）

新しい列・表・外部キー・索引は追加しない。既存 `information_sources` に対してmigration17で `watchbrief_api` へDELETEだけを許可する。DownはDELETE権限だけを取り消し、migration12のINSERT/UPDATE、migration15のdisplay_order、migration16のenabled権限は維持する。所有者/親の認可はAPI queryで行い、DML対象もWatchTarget→Collectionの所属を含めて限定する。

既存Collection/WatchTargetからinformation_sourcesへのCASCADE関係は維持する。Report側の `source_id` はtext履歴値で、`information_sources.id` を参照する外部キーではない。この非連結を維持する。削除時も履歴表（GenerationJob/Attempt/Report/input_snapshotとReport配下のsource_id/名称/URL/本文を含む）は全て不変とする。現在設定の明示変更、Collection版増加、要求記録だけを既存の一括保存transaction内で確定する。

## Schedule一括保存への拡張

既存collection_schedulesとcollection_idのUNIQUE・Collectionへの外部キーを使い、1 Collection最大1件を維持する。追加時はAPIがULIDを生成、編集はidとcollection_idの両方を条件にする。本人transaction advisory lockとCollection全体版・要求記録を共有し、本体/対象/情報源/Schedule/版1増加/要求記録を同一transactionで確定する。旧digestはScheduleのomitemptyで保持し、再送は保存済要求の結果を返す。

goose版13はwatchbrief_apiへINSERT(id,collection_id,cron_expression)とUPDATE(cron_expression,updated_at)だけを付与する。SELECTは既存権限を使う。DELETE・id/親/作成日時変更・生成履歴更新・所有者権限は付与しない。旧migration1〜12、テーブル・カラム・既存データは変更しない。通常起動/配備への自動適用は追加しない。

受理構文と所属404/追加競合・省略の通信契約は[更新API](API仕様/patch-api-collections.md#schedule追加編集)を参照。検証は[使い捨て環境の手順](../backend/README.md#scheduleの一括保存issue-82)で行い、通常DBへの適用は別途扱う。

## 保存済みReportの安全なMarkdown表示

保存済みbody_markdownをそのままAPIで取得し、ブラウザだけで変換表示する。Report/Attempt/Job/構造化テーブル・本文・権限は変更せず、migrationは追加しない。

具体的な表示契約は[画面仕様](画面仕様/保存済みReportの取得.md#安全なmarkdown表示)を参照する。

## 保存済み成功Report一覧の追加取得

Report→Attempt→Jobの所有者条件を維持して31件まで取得する。続きは(j.scheduled_at,r.id)の厳密な小なり比較、順序は同tupleの降順。既存generation_jobs(user_id,scheduled_at,id)とReport/Attemptの一意索引・SELECT権限を使い、まずmigration/権限追加なしで構築する。境界時刻はDBのマイクロ秒を保持する。全ページのsnapshotや大規模全体の走査性能を保証するものではない。

具体契約は[取得API](API仕様/get-api-reports.md#30件ずつのcursor追加取得)を参照する。

## 日付別Job一覧の読み取り（Issue #88）

既存generation_jobs(user_id,scheduled_at,id)索引とAttemptのgeneration_job_id一意索引、Reportのgeneration_attempt_id一意索引、APIの既存SELECT権限を使う。Job起点でLEFT JOINし、所有者WHEREと(scheduled_at,Job.id)の降順・厳密な小なり境界でLIMIT 31、最大30件を返す。予定時刻はUTCマイクロ秒を保持する。

論理構造・物理型・権限・migrationは追加変更しない。削除済みCollectionへのJOINは不要。成功とReport有無の不整合は内部障害で閉じ、閲覧で履歴を修復しない。API契約は[Job一覧](API仕様/get-api-generation-jobs.md)。大規模履歴の実行計画と全ページsnapshotは今回保証しない。

## Collection別Job一覧の読み取り（Issue #90）

既存の `generation_jobs(collection_id, scheduled_at)` 一意索引と `generation_jobs(user_id, scheduled_at, id)`、Attempt/Reportの既存一意索引・API SELECT権限を使う。1 SQL文で、本人所有の現在Collectionを確認し、その同一スナップショットから `j.user_id` と `j.collection_id` の両条件でJobを検索する。Jobを起点にAttempt/ReportをLEFT JOINし、queuedを含む。Collectionが存在しない/所有者が違う/削除済みの場合は結果に404判定を返し、有効なCollectionにJobがない場合は200空配列とする。

予定時刻・Job IDの降順、既存Job cursorの厳密なtuple境界、31件取得・30件返却を使う。cursorに含まれるCollectionを信頼せず、初回・各続き取得で所有者と選択Collection条件を再適用する。テーブル、論理関係、migration、権限の追加は行わない。既存索引を利用するクエリであり、新indexは要求しない。代表的な小規模fixtureで機能を検証するが、大規模履歴性能と全ページsnapshotは保証しない。[API](API仕様/get-api-collection-generation-jobs.md)を参照する。

## ホームの最新保存済みReport（Issue #92）

現在Collectionを起点に `collections.user_id = session_user_id` で絞り、各CollectionへLATERAL相当の最新Report参照を左結合する1 SQL statementで取得する。最新Report側でも `generation_jobs.user_id = session_user_id` と `generation_jobs.collection_id = collections.id` の両条件を必須にし、成功済みJob/AttemptからReport IDだけを読む。並びは `collections.display_order, collections.id`、各Collection内の最新選択は `generation_jobs.scheduled_at DESC, reports.id DESC` とする。

既存の `collections(user_id, display_order, id)`、`generation_jobs(collection_id, scheduled_at)` 一意索引、`generation_jobs(user_id, scheduled_at, id)`、Attempt/Reportの既存一意索引とAPI SELECT権限を使う。Report本文、summary、input_snapshot、Attempt情報はSELECT結果・JSONへ含めない。テーブル・論理関係・migration・権限・indexを追加しない。代表fixtureで機能と所属を確認し、大規模な全Collection履歴に対する性能保証は今回行わない。[API](API仕様/get-api-home.md)を参照する。

## ホームの本日予定状態（Issue #94）

既存 `generation_jobs(user_id, scheduled_at, id)` の所有者と半開時刻範囲を使い、同じSQL statement内でUserの本日JobをCollection ID別にstatus集計する。JoinはCollection IDで行い、Collection側の `user_id`、Job側の `user_id` と `collection_id` をすべて条件に含める。現在Collection起点の既存最新Report LATERAL参照と同じstatement snapshotから応答行を作る。

アプリケーションが一度計算したJST日の開始・翌日開始をUTC `timestamptz` 境界として渡し、`scheduled_at >= start AND scheduled_at < end` を用いる。境界精度はPostgreSQLのmicrosecond値を保持する。件数はGenerationJob.statusのFILTER集計であり、Attempt/Reportを参照しない。対象JobがないCollectionもLEFT JOINと0埋めで行を保持し、件数合計0はFrontendで状態欄を省略する。

既存テーブル、論理関係、migration、index、DB権限を変更しない。Report本文/snapshot/Attempt/失敗情報を集計応答に含めない。代表的な架空fixtureで境界・所属を確認するが、大規模履歴性能を保証しない。[API](API仕様/get-api-home.md)を参照する。

## Collection表示順の一括変更（Issue #96）

goose版14で本人単位の `collection_order_requests(user_id, request_key, input_digest)` を追加する。user_idはusersへRESTRICT、request_keyは既存同様の小文字UUID v4、input_digestは32byte bytea、主キーは(user_id,request_key)。Collectionへの外部キーや設定本文/順序の複製は持たず、要求記録から削除済み設定を復活できないようにする。期限/自動削除はこの範囲で追加しない。

Collection順序と要求記録を、作成/編集と共有する `hashtextextended(user_id,18)` transaction advisory lockの下で処理する。Read Committed transactionで要求記録を先に照合し、新要求は本人の現在行を `display_order,id` 順にロック付きで読む。期待する完全なID順・versionが現在値と一致し、希望ID列が同じ集合を一度ずつ含む場合だけ保存する。Collection DELETEもowner lockを共有し、この全件比較と直列化する。

`ordered_ids` の位置を0始まりの連番display_orderとして保存する。実際に順序が変わる行だけdisplay_order・既存の全体version・updated_atを更新し、要求digest記録を同じtransactionでINSERTする。いずれかの更新/版上限/記録/commitに失敗したら全rollback。表示順の一意制約と新しいindexは追加せず、同値display_orderの取得順は既存 `display_order,id` を維持する。0/1/同一順の場合は不要なCollection version増加をしない。

API roleには既存collectionsの `display_order` 列UPDATE権限だけをmigrationで追加する。`version,updated_at` は版10から既に付与済みであり、新規migrationでは再付与/Down時のREVOKEをしない。要求記録表はSELECT/INSERTのみを付与する。enabled、Collection ID/所有者/作成時刻、その他設定、生成履歴、要求記録UPDATE/DELETE、DDL/ロール管理の権限は加えない。既存 `collection_creation_requests` / `collection_update_requests` の列・digest・再送結果を変更/流用しない。所有者条件はアプリのsession由来SQLで行い、列権限だけでrow securityを保証するとは解釈しない。

版14のDownは要求記録と再試行互換性を失わせるため通常操作に使わない。Downは新規の `display_order` 権限だけをREVOKEし、版10由来の `version,updated_at` 更新権限は保持する。専用隔離DBでUp/Down後も既存Collection編集が必要とする列権限が残ることを確認する。旧版は編集せず、通常起動時の自動migrationを追加しない。migration・列権限・競合/rollbackは専用隔離DBだけで検証する。[順序更新API](API仕様/put-api-collection-order.md)を参照する。

## 保存済みSchedule削除（Issue #109）

migration18はwatchbrief_apiへcollection_schedules DELETEだけを追加し、Downは同権限だけを取り消す。migration13のINSERT/UPDATEと他機能の権限を維持する。新列/表/FK/索引は不要。既存主キーとcollection_id条件で所属を限定し、既存本人lock・停止/全体版・要求記録と同一transactionで確定する。生成履歴・予定時刻/入力snapshotは不変で、通常起動や配備への自動migrationを加えない。[API契約](API仕様/patch-api-collections.md#schedule削除への拡張issue-109)を参照する。

## 保存済みWatchTarget削除（Issue #112）

migration19はwatchbrief_apiへwatch_targets DELETEだけを付与し、Downは同権限だけを取り消す。対象編集/順序/ON-OFF、情報源/Scheduleの従来権限は保持する。既存watch_targets→information_sourcesのFK CASCADEを使用し、新列/表/FK/索引は不要。対象ID/Collection IDの両条件で削除し、owner lock/停止/版/要求記録を共有する。生成/Report履歴は現在対象へのFKを持たず、履歴IDと本文を変えない。[通信契約](API仕様/patch-api-collections.md#watchtarget削除への拡張issue-112)を参照する。

## Collection状態保存（Issue #115）

migration20はwatchbrief_apiへcollections.enabled列のUPDATEだけを許可し、Downでは同列だけを取り消す。他の列・配下削除/編集/順序権限は維持する。既存全体versionとcollection_update_requests、owner lock namespace18を再利用し、新表/列/FK/索引は追加しない。状態専用操作はenabled/version/updated_at/要求記録だけを変更し、通常設定の一括保存では版増加後に同じ版で状態だけを反映する。ON対象とScheduleの存在を同じtransactionで確認し、前回成功時刻と全生成/Report履歴は更新しない。[API](API仕様/patch-api-collections.md#collection状態への拡張issue-115)を参照する。

## Collection削除（Issue #118）

migration21でcollection_delete_requests(user_id,request_key,collection_id,expected_version,input_digest)を追加する。主キー(user_id,request_key)、user_idはusersへRESTRICT、collection_idは正規ULIDのtext履歴値で現在CollectionへのFKを持たない。keyは小文字UUID v4、versionは正のbigint、digestは32byte。APIはこの表のSELECT/INSERTとcollections DELETEだけを追加し、Downは追加権限の取消と新表DROPだけで従来権限を保つ。削除済みデータの復元はしない。既存CASCADE/Job SET NULLと全履歴制約を変更せず、通常起動/配備への自動適用を加えない。[排他/再送契約](API仕様/delete-api-collections.md)を参照。

## PostgreSQL待機キューと実行開始（Issue #19・#124）

GenerationJobをキューとして再利用し、新表/列は追加しない。管理用の明示準備でNOLOGIN Workerロールを追加し、migration22は[claim契約](generation-queue.md)に必要なWorker権限だけを付与/取消する。API権限と既存制約は維持する。Collection行FOR UPDATEのための設定UPDATE権限は与えず、namespace19のAttempt/Collection別advisory lockとJob行FOR UPDATE SKIP LOCKEDを使う。

## 生成入力builder（Issue #127）

[内部契約](generation-queue.md#生成入力の構築issue-127)のJSON構築だけを追加する。テーブル・制約・権限・migrationを変更しない。Jobと入力の同時保存、整合した現在設定の読取と削除競合の排他は、後続Scheduler adapterで同じtransactionへ接続する必要がある。既存のsnapshot・fixtureは書換えない。

## 予定Jobの原子的保存（Issue #130）

既存GenerationJobの一意制約(collection_id,scheduled_at)・入力不変/整合性triggerを維持し、[内部保存契約](generation-enqueue.md)に従い設定読取とqueued INSERTを同一transactionへ接続する。migration23はScheduler専用roleへ必要なSELECT/INSERTのみを追加し、API/Workerの権限は変えない。role準備は通常起動/migrationから分離する。
