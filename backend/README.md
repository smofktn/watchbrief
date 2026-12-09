# Backend

初めての構築から画面・障害復旧までの入口は[ローカル起動・確認手順](../docs/verification-issue-17.md)。`make verify-issue17` は通常DBを止めず、専用の使い捨てDBで横断検証します。

現在の `cmd/api` は、PostgreSQLのUserを共通Argon2idで照合し、セッション保存後に204と認証Cookieを返す。`GET /api/me` はCookieのトークンから本人のログインIDだけを返し、同じCookieの期限を更新する。

asdfでルートの `.tool-versions` のGoを導入した後、このディレクトリで実行する。

DB・API・画面をまとめて起動する場合は、初期設定・明示migration後にリポジトリルートで `make dev` を使う。Ctrl+CでAPIと画面を終了し、DBは残す。詳細は[ルートの起動手順](../README.md#開発コマンド)を参照する。このディレクトリの `make dev` は従来どおり担当アプリだけを起動する。

```bash
make dev
```

`backend/Makefile` がAPI・管理コマンド・DB操作を担当する。`make help` で一覧を表示する。ルートからは `make backend-dev` 等で同じMakefileを呼べる。

APIは `127.0.0.1:8080` で待ち受ける。既定のAPP_ORIGINは `http://127.0.0.1:5173`。変更する場合は `make dev APP_ORIGIN=画面のOrigin` とする。APP_ORIGINには画面のOrigin（プロトコル・ホスト・ポート、末尾スラッシュなし）を指定する。設定なし・不正な設定では起動しない。HTTPのOriginはlocalhost・ループバックIPに限定する。終了はCtrl+C。

先に[ローカルDB](../docs/local-postgresql.md)の初期設定・migrationと架空User作成を済ませる。APIは専用ロールwatchbrief_apiで接続する。DBパスワードの既定ファイルは `../.local/watchbrief-api-password`、変更は `API_PASSWORD_FILE` にパスだけを指定する。`API_ADDR` で待受を変更できるが、ループバックIP・有効な数値ポートに限定する。依存取得は `make deps`（ルートでは `make backend-deps`）。

別の端末から、秘密情報を使わず入力不正を確認できる。

```bash
make check-input
```

期待する応答は `400` と `error.code: invalid_request`。Originを省略すると、JSON解析より前に `403 csrf_rejected` となる。実際のパスワードをcurlの引数・履歴へ書かない。

## 責務と検証範囲

- `internal/domain`：ASCIIのID正規化・条件、パスワード15〜128コードポイントの検証。HTTP・DBには依存しない。パスワードのtrimや大小文字変換は行わない。NFC正規化を文字数確認前に適用する。制御文字・弱いパスワードリスト等の追加拒否はまだ未実装。
- `internal/transport/httpapi`：Origin・Go標準CSRF防御、JSON解析、ドメイン検証、固定のJSONエラー。信頼するOriginはAPP_ORIGINの1つだけとし、それとは別にOriginヘッダー1件・完全一致を必須にする。
- `internal/usecase`：User取得・共通ハッシュ照合・トークン生成・セッション保存。HTTPとSQLの詳細には依存しない。
- `internal/adapter/postgres`：sqlcによるUser検索・セッションINSERT／検索／対象削除。APIの接続プールは最大4接続。
- `cmd/api`：DB・共有ハッシュ部品・ユースケース・HTTPの組み立てと起動・終了。migrationは自動実行しない。

```bash
make test
```

`make test` はBackend全体（`./...`）をrace付きで検証する。実DBは `make test-db`、端末からの作成は `make verify-user-create` で個別に確認する。旧AI案のGoコード（auth/httpapi/store/config）は内容を変えず[参考ディレクトリ](../reference/issue-53-previous-proposal/README.md)へ隔離し、通常のパッケージ探索に含めない。旧DBファイルは元の場所に参考として保持し、現在のmigration/sqlcでは読み込まない。

カバレッジは `make coverage`（ルートでは `make backend-coverage`）で計測する。現在のGo module全体を `go test -coverprofile` のpackage標準の範囲で計測し、sqlc生成コードやCLIも分母に含める。生profileは `.local/coverage/backend/coverage.out`、行別表示は同じ場所の `index.html`。`go tool cover -func` で関数別と全体のstatement coverageを表示する。ルートの `make coverage` はFrontendも計測する。生成物はGit対象外。

この数値は非DBのGo試験だけを表す。アダプターの偽I/O試験では、値の変換、所有者・hashの引き渡し、失敗分類、処理順序とtransaction終了を検証する。SQLの所有者条件・DB制約・競合ロックの実際の動作や端末の非表示入力は、実DB・PTY・隔離環境の試験で別に確認する。coverageの割合だけをこれらの動作保証には使わない。

DBの起動・用途別ロール・gooseによるテーブル作成は[ローカルPostgreSQL](../docs/local-postgresql.md)で管理する。ログイン受付からDBへ接続済み。本人情報取得も同じAPI用ロールで接続する。

共通Argon2id部品は `internal/security/password`。API内では共有インスタンスを使い、別プロセスのUser作成でも同じ実装を使う。初期プロファイル・テスト・キャンセル等は[共通ハッシュ](../docs/password-hashing.md)へまとめる。管理コマンドはこの部品を使用する。未知IDでも起動時に生成したダミーハッシュを照合し、誤パスワードと同じ401を返す。通信全体の処理時間が常に同一になる保証ではない。

## 今回の仮実装と保留事項

入力検証を小さく確認するため、HTTP受付は暫定的に以下を使う。最終API契約への一括採用を意味しない。[API仕様](../docs/API仕様/post-api-login.md)と照合し、残る詳細を今後確定する。

- 本文上限4KiB。application/jsonを受け付ける。サイズ超過・対応外のContent-Typeは暫定的に400 invalid_request。提案中の413/415はまだ採用しない。
- JSONは1つのオブジェクトだけ。必須2項目の正確な名前を要求し、未知項目・重複項目・null・末尾の別JSONを拒否。NFC正規化は共通ドメイン処理で実行する。不正UTF-8・対にならないUTF-16サロゲートも拒否する。
- JSON応答にContent-TypeとCache-Control: no-storeを付ける。入力不正・CSRF拒否の未合意文言は検証用の固定文言。
- 入力検証後に実DBのUserと照合し、誤パスワード・未知IDは401、内部障害は500。成功時だけセッションを保存しCookieを発行する。

FrontendからVite中継でログインできる。Cookie名・属性・文字列表現は[API共通仕様](../docs/API仕様/README.md)を参照する。画面はログイン後・初回表示・再読み込み時に本人情報を取得する。

## sqlcとUser保存の準備

Backendディレクトリで実行する。ルートでは `make sqlc-install`・`make sqlc-generate` でも同じ処理を呼べる。

```bash
make sqlc-install
make sqlc-generate
```

sqlc v1.31.1の公式Linux amd64配布物を固定し、公式リリースのSHA-256と照合する。設定は `backend/sqlc.yaml`。`db/sqlc-schema.sql` のschema宣言と、現在の `db/goose` を読み、`db/current-queries` のSQLから `internal/adapter/postgres/generated` へ生成する。テーブルDDLを別ファイルに複製せず、gooseのDownは生成時に無視する。生成はDBを更新する操作ではない。旧案の `db/queries` と `db/migrations` は読み込まない。

DBドライバーはpgx v5.12.0。`internal/adapter/postgres` がドメインのUserをsqlcの型へ変換し、ドライバーエラーから重複ログインIDとその他の保存エラーを分類する。SQL・DBの詳細やハッシュを内側のエラーへ含めない。User作成はINSERTだけで完結させ、SELECT権限が必要となるRETURNINGを使わない。

ローカルの接続先・DB・User作成用ロールを固定し、既存の600の秘密ファイルからDBパスワードをメモリへ読み込む。接続資格情報をコマンド引数やログへ含めない。HTTP・パスワード照合・アプリのログインUserの認可はこのDBアダプターで扱わない。

DB準備後、Backendディレクトリで実行する。

```bash
make test-db
```

User作成用の実TCP接続で、架空データのINSERTと重複IDを確認しロールバックする。API用接続でINSERT拒否と安全なエラー変換も検証する。これらは保存アダプターの試験であり、下記の端末入力からの作成試験とは区別する。

## 架空Userの作成

[ローカルDBの初期設定・migration](../docs/local-postgresql.md)を完了した後、Backendディレクトリから実行する。

```bash
make user-create LOGIN_ID=fictional_user
```

架空のログインIDを引数へ指定する。英大文字は小文字へそろえる。パスワードを2回、端末で非表示入力する。入力欄に表示されなくても受け付けているので、入力後にEnterを押す。パスワードを引数へ付けたり、パイプやスクリプトへ書いたりしない。

作成時・確認入力ともNFCでそろえた後に15〜128コードポイントを検証する。前後空白・大文字小文字・全角半角を勝手に同一視しない。正規化後の入力が一致すれば共通Argon2idでハッシュ化し、別のULIDを生成して、User作成専用ロールで `app.users` へ1件INSERTする。DB接続は入力検証・ハッシュ・ID生成の後まで開始しない。成功時は作成完了を表示する。

不一致・入力不正・端末なし・Ctrl+Cでは保存しない。重複IDでは既存Userやそのパスワードを変えない。DB通信中の失敗では作成結果が不明な場合があるため、結果不明の表示が出たら、既存の状態を確認してから再実行する。自動再試行・上書きは行わない。

接続先は専用ローカルDB、ロールはwatchbrief_user_creatorに固定する。DBパスワードの既定ファイルは `../.local/watchbrief-user-creator-password`。必要なら `make user-create LOGIN_ID=fictional_user DB_PASSWORD_FILE=ファイルパス` としてパスだけを指定できる。これはアプリのログインパスワードとは別の秘密。

端末入力は現在Linux用。x/termとUnixの端末制御を使い、入力待機をcontextで中断できるようにする。終了時には元の表示設定を戻し、非表示で読めない環境で表示入力へ切り替えない。CLIは生パスワードをファイル・ログへ保存しない。操作の15秒timeoutは端末入力後のハッシュ・DB保存に対するもので、利用者の入力待ち時間やログインセッションに失効時間を設けるものではない。

Backendまたはリポジトリルートで実行する。Makefileが検証用CLIをビルドしてから、疑似端末の試験を呼び出す。

```bash
make verify-user-create
```

この試験にはLinuxのPTYとlibargon2が必要。検証用の架空User1件を保持し、再実行時は同じUserを再利用する。資格情報は `.local/user-create-verification.json`（600・Git対象外）だけに保存し値は表示しない。通常のUser作成コマンドが平文パスワードを保存するという意味ではない。失敗ケースではDBにUserが増えず、重複ケースでは既存値が変わらないこと、非表示入力・Ctrl+Cの表示復元と、保存ハッシュの独立実装での照合を確認する。

## ログアウトAPI（Issue #54）

`POST /api/logout` はCookieで指定されたセッションだけを物理削除してからCookieを削除し、204を返す。Origin必須・完全一致とGo標準CSRF防御をログインと共通化している。本文は不要。Cookie欠落・不正・重複は401、DB障害は500でCookieを残す。削除済みトークンによる再試行も204とする。[API仕様](../docs/API仕様/post-api-logout.md)を参照する。

既存DBへは起動前に `make db-migrate` で版2のDELETE権限を適用する。API自身はmigrationを実行しない。画面からの操作と処理中・失敗時の表示は[画面仕様](../docs/画面仕様/ログイン・本人情報表示.md#ログアウトissue-54)を参照する。

```bash
make verify-logout-api
```

非公開の架空検証Userを再利用し、検証APIを空きポートで別起動する。対象セッションの削除・旧トークン401・再試行204・同じUserの他セッション／他Userの維持・CSRF拒否を確認する。さらに対象の検証行だけをロックし、実DB処理timeoutの500・Cookie保持と、ロック解除後の再試行を検証する。普段のAPIやDBは停止しない。

追加の架空User1件と検証セッションを作る。試験終了時はこの実行で発行したセッションだけをログアウトAPIで削除し、既存セッションは残す。追加Userと非公開の検証資格情報は保持し、次回も再利用する。秘密値は出力せず、資格情報ファイルと一時ログは.local配下・Git対象外とする。

## ログインAPIの実DB検証

```bash
make verify-login-api
```

`make verify-user-create` の非公開検証用Userを再利用し、別ポートに検証APIを起動する。未知ID・誤パスワード・CSRF拒否、NFC照合、Cookie属性、トークンとDBハッシュの対応、再起動後のDBセッション保持を確認する。1回に検証セッション2件を残す。値は表示せず、既存Userやセッションを削除しない。本人情報APIでの認証・同じCookieの期限更新・API再起動後の再認証も確認し、本人情報取得でDBのセッション行が変わらないことを検証する。

## Collection設定の取得（Issue #56）

`make db-migrate` で版3を適用した後、既存の架空Userへ設定を追加する。User作成は従来の非表示入力CLIで先に行う。

```bash
make seed-collections LOGIN_ID=fictional_user
```

seedはローカルDocker DBへの明示的な管理操作で、既存のmigration所有者を使用する。API実行用・User作成用の資格情報へ管理権限を与えない。対象Userから安定したfixture IDを作り、停止中Collection・Schedule・対象・情報源を1トランザクションで追加する。再実行で既存行や更新日時を変更せず、同じfixture IDに異なる内容があれば全体を中止する。既存設定の上書き・削除、Userの自動作成、外部情報取得は行わない。

`GET /api/collections` と `GET /api/collections/{ULID}` はCookie由来のUser IDで所有者を絞る。通常APIは設定テーブルをSELECTできるだけで、設定変更・DDLはできない。認証・取得が失敗したときは固定エラーと構造化ログを使い、生DBエラーや設定本文を出さない。[API仕様](../docs/API仕様/get-api-collections.md)参照。

verifyは2人の既存の架空検証Userを再利用する。新しい環境では、DB準備・migration後に以下の順で検証Userを用意する。通常の画面確認用Userとは別の検証用資格情報を `.local/` に保持するため、値を表示・公開しない。

```bash
make verify-user-create
make verify-logout-api
make verify-collections-api
```

Collectionのverifyは空一覧用の架空User1件を初回だけCLIで作る。2人へ専用seedを追加し、再実行不変・一覧/詳細・配下設定・空配列・401/400・他者/不存在の同一404・SELECT-only/作成者権限隔離・FK/LOOKBACK/一意性/ULIDを実DBで確認する。削除cascade試験はトランザクションをrollbackする。発行した試験セッションだけを最後にログアウトし、架空Userとseedを保持する。

## 架空の保存済みReport

既存Userを用意した上で、ルートから `make db-migrate`、`make seed-reports LOGIN_ID=fictional_user` を実行する。seedは専用の停止中Collection、成功Job/Attempt、Report本文と対象結果・事実・出典・対応・取得失敗を1トランザクションで保存する。AI・外部取得は行わない。既存Collection fixtureとは別の安定IDを使い、再実行は既存値を変更せず、衝突は全体をrollbackする。本文に含むHTML風の文字列も架空の表示検証用である。

`GET /api/reports` と `/api/reports/{ULID}` はCookie認証で本人の保存値だけを返す。ログイン後 `/reports` から詳細を開く。API権限はSELECTだけで、seedをAPI起動へ混ぜない。

`make verify-reports-api` は#53/#54の架空User fixtureがある環境で、空きポートAPIを起動し、再実行/衝突rollback、所有者認可、DB制約/権限、Collection削除後の履歴保持、ログ非混入を確認する。#53/#54 fixture未作成なら先に `make verify-user-create verify-logout-api` を実行する。検証専用の空Userと衝突確認Collection、削除後保持を確認する成功履歴一式は保持する。既存デモCollectionは削除しない。このコマンドは新しい検証履歴を毎回追加するため、大量の繰返し実行は避ける。

Report APIの実DB障害注入と#17全体の障害横断確認は #59、パスワード再設定は[管理コマンドの詳細](../docs/password-reset.md)を参照する。生成・Workerは #19、本格閲覧は #18で扱う。

保存Report seedはfixture namespace v3を使う。対象の業務状態は「重要な変化あり」、現在状態と更新事実の双方に同じ対象の出典を付け、本文・構造化事実・生成入力snapshotを一致させる。旧v1/v2の検証途中履歴が残る環境では、それらは以前の確認用記録であり、現行seedの参照例ではない。既存履歴は変更・削除せず、新規環境にはv3だけを追加する。`make verify-reports-api` はv3を明示して内容一致と全fixture行の再実行不変も確認する。

取得失敗の本文表示は正本のルールに従って情報源の名称・URLだけとし、reasonは構造化行に保持して本文へ含めない。

## パスワード再設定（Issue #58）

既存DBでは初回だけ `make db-provision-password-resetter`、続いて `make db-migrate` を明示実行する。新規DBの `make db-bootstrap` は再設定専用ロールも作る。既存ロール・資格情報は上書きしない。[初期設定と既存環境の追加手順](../docs/local-postgresql.md#再設定用の専用ロール追加issue-58)を参照する。

```bash
make password-reset LOGIN_ID=fictional_user
make verify-password-reset
```

IDを指定し、新パスワードを2回、端末で非表示入力する。共通Argon2idでハッシュ化してから専用ロールで接続し、User更新と全session削除を一体でcommitする。`RESET_DB_PASSWORD_FILE` はDBの秘密ファイルのパスだけを指定でき、既定は `../.local/watchbrief-password-resetter-password`。アプリのパスワードをMake変数・引数に入れない。

不一致・入力不正・対象なしでは変更しない。通信障害で結果不明の場合はDB状態を確認してから再実行する。処理中APIの完了可能性、ロックとPHC再読取による競合制御、再設定同士の順序、専用fixtureの保持範囲と試験の制限は[再設定の詳細](../docs/password-reset.md)にまとめる。

## Collection本体の新規保存（Issue #18）

migration版9を明示適用してAPI・Frontendを起動し、一覧の「新規作成」から停止中Collectionを保存する。名前・任意の調査方針・初回の確認期間を入力できる。配下設定の編集と有効化は、保存後の既存編集モードで扱う。[API契約](../docs/API仕様/post-api-collections.md)と[画面仕様](../docs/画面仕様/コレクションの新規作成.md)を参照する。

`make verify-collection-creation` は、既存の `verify-issue17` の使い捨て環境へ新規保存の試験を追加する。通常DBは停止・初期化せず、専用project・空きポート・privateな資格情報を使い、最後にその環境だけを除去する。Go・Node、Frontend依存、Docker/Compose、goose、Chromiumの準備は[既存検証手順](../docs/verification-issue-17.md)と同じ。Chromiumに補助ライブラリが必要な環境はBROWSER_LIBRARY_PATHを指定する。

APIでは同じ要求の再送と8並列送信、別番号の並列作成・表示順、入力条件・CSRF・他User404、2回目の書込失敗による全rollbackと復旧再試行、削除後の旧要求拒否、最小権限を確認する。ブラウザでは直接URLからログイン復帰、入力エラーとフォーカス、PC/スマホ幅、実DB停止時の入力保持、実際の保存後に応答だけをブラウザで破棄した再試行、一覧・詳細・再読み込み、ログアウト時の下書き消去を確認する。応答破棄はブラウザfetch境界の注入であり、実ネットワーク切断やcommit応答喪失の試験とは区別する。

最初の要求が結果不明になった後は、同じ番号と入力で再試行する。画面離脱・再読み込み・認証状態変更で番号を失った場合は一覧で確認する。DBの要求記録は残るが、別の新規操作の同名作成を防ぐものではない。保存中にログアウトしても、認証通過済みのDB保存まで取り消す保証はない。

CIには通常の単体試験だけを含め、実DB・Chromiumはこの明示コマンドで確認する。実行結果・未確認はIssue/PRへ記録する。

## Collection本体の編集（Issue #74）

版10の明示migration後、停止中Collectionの詳細で「編集」を押し、名前・任意方針・初回確認期間を保存する。通常起動へmigrationは追加しない。詳細URL内で編集を切り替え、保存成功後は現在値をGETする。入力部品は新規作成と共通。配下CRUD・ON/OFF変更・削除・並べ替えの現在の契約と検証入口は、以下の各機能節と[API一覧](../docs/API仕様/README.md)を参照する。

```bash
make verify-collection-update
```

通常DBを停止・初期化せず、既存の専用project/volumeと架空データのrunnerで版1〜10の構築・再適用、作成回帰、更新API/Chromiumを検証する。検証終了時にそのprojectとprivate状態だけを除去する。Chromiumの補助ライブラリが必要なら、`BROWSER_LIBRARY_PATH` にライブラリディレクトリを指定する。値へパスワードを入れない。

更新は版照合と同一要求記録により、先行更新を409で止め、保存済み要求の再送を再更新せず200にする。本体と要求記録の原子性、同時更新・同時再送、他User404、CSRF/入力、DB障害/rollbackと復旧、元作成要求の再送、queued/running/完了履歴・配下の不変、最小列権限を確認する。版の上限超過は全rollbackとする。

ブラウザでは実DB停止時の入力保持、実保存後にfetch境界で応答だけを捨てた再試行、別クライアントの先行保存と最新値確認/編集し直し、詳細/一覧/再読み込み、ログアウト消去を扱う。応答破棄は実ネットワーク断・DB commit応答喪失と区別する。Vitestは不正応答・401・遅い応答・二重送信・画面離脱を応答注入で確認する。

通信と入力条件は[更新API](../docs/API仕様/patch-api-collections.md)、操作は[編集画面](../docs/画面仕様/コレクション本体の編集.md)、保存構造は[DB設計](../docs/database-design.md#collection本体の編集issue-74)。実行結果と未確認範囲は#74と子PRへ記録し、過去#72の結果を今回の動作確認に数えない。

## 本体とWatchTargetの一括保存（Issue #78）

停止中Collectionの本体と、対象名・任意の補足指示の追加・編集を既存PATCHで原子的に保存する。新規対象はONで末尾へ追加し、既存の状態・順序・情報源は維持する。通常起動前にgoose版11を既存の `make db-migrate` で明示適用する必要がある。この変更や `make dev` が通常DBや#21配備版へ自動適用することはない。既存migrationは変更しない。

追加検証入口はルートの `make verify-collection-targets`。`make backend-deps frontend-install tools-install` で依存と既定版ツールを準備する。専用Compose project・空きポート・架空User/設定/履歴だけで新規構築、旧データの保持、APIの並列更新/再送、所有者非開示、巻き戻しと再試行、最小権限、実Chromiumを検証し、専用volumeと秘密ファイルを除去する。ChromiumはPATH・既存Playwright cache・CHROMIUM_BINから検出する。不足共有ライブラリは必要ならBROWSER_LIBRARY_PATHへ別途指定する。通常DBを起動・停止・初期化しない。検証結果はIssue/PRへ記録する。

## 停止中Collection内WatchTargetの並べ替え（Issue #100）

既存編集モードで保存済み/新規WatchTargetを上下移動して、本体・内容変更と一括保存する。`target_order` は全保存済みIDと新規client keyを含む完全列で、既存版・本人lock・要求digest/replayを再利用する。表示順が同じなら既存の疎/同値値・対象updated_atを変えない。goose版15はAPIへ `watch_targets.display_order` のUPDATE列権限だけを追加し、Downではこの列権限だけを戻す。

検証入口はルートの `make verify-watch-target-order`。使い捨てCompose project/volumeと架空データでmigration 15 Up/Down、0/1/複数件、疎/同値/MaxInt32、新規行の途中/先頭/末尾、旧digest/replay、同key再送/版競合/rollback、20変更上限との独立、所有者/CSRF、履歴とON/OFF不変を検証し、Chromiumで実DOM順・情報源の所属・取消・保存後再読込を確認する。通常DBやAWSには接続せず、終了時に通常DB状態不変と専用環境の除去を確認する。Chromium補助ライブラリは必要な場合だけ `BROWSER_LIBRARY_PATH` へ既存ディレクトリを指定する。

## 停止中Collection内WatchTargetのON/OFF（Issue #103）

既存PATCHの対象変更へ任意の`enabled`を追加し、省略時の状態保持と新規対象のON初期値を維持する。状態差分は対象・本体・既存配下編集と同じ一括保存に含め、migration 16は`watch_targets.enabled`のUPDATE列権限だけを追加する。Downでは同列だけを戻し、migration 11/15の既存列権限を維持する。

ルートの `make verify-watch-target-toggle` は隔離Compose project/volume・架空データでmigration 15/16のDown/Upと権限、旧要求digest/replay、0/1/全OFF/混在状態、同key再送/並行競合/rollback、所有者/CSRF/入力拒否、履歴不変を確認する。ChromiumでON→OFF保存→再読込→ON、取消、OFF対象を含む順序/情報源対応、応答喪失時の同一payload/key再送、競合下書きと401/logout消去、既存並べ替え回帰を実行する。通常DB/AWSには接続せず、終了時に通常DB状態不変と使い捨て環境の除去を確認する。

### 情報源の一括保存（Issue #80）

停止中Collection詳細の編集で、保存済み対象の情報源を追加・編集し、本体/対象とまとめて保存する。新規対象には保存後に情報源を追加する。URLは検証・保存・テキスト表示だけを行い、外部アクセスや正規化・重複検査・削除は行わない。契約は[更新API](../docs/API仕様/patch-api-collections.md)を参照。

検証入口はルートの `make verify-collection-sources` と `make verify-collection-source-delete`。後者は使い捨てCompose project/架空データでmigration 17 Down/Up権限、旧要求digest/再送、停止中のqueued/runningを含む履歴保持、原子的削除・所属/上限・競合/rollback、Report GET同値、Chromiumの取消/再編集/結果不明再試行を検証する。goose版17は情報源のDELETEだけを追加し、DownはDELETEだけを戻す。通常DB/本番/EC2には適用せず、通常起動/配備への自動migrationも追加しない。

## Scheduleの一括保存（Issue #82）

停止中CollectionのSchedule追加・cron式編集を既存PATCHに含める。省略維持、最大1件・削除なし。全体版/本人lock/旧digest互換を維持し、版と要求記録まで原子的保存する。goose版13でScheduleのINSERT(id,collection_id,cron_expression)とUPDATE(cron_expression,updated_at)だけを付与する。既存migration1〜12・runtime・依存lockは変更せず、通常起動・配備へmigrationを混ぜない。

`make verify-collection-schedules` は既存sources検証にSchedule API/Chromiumを加える。前提はGo/Node、`make backend-deps frontend-install`（npm ci --ignore-scripts）、既存sqlc/goose、Docker/Compose、Chromium。必要な場合だけBROWSER_LIBRARY_PATHを指定する。使い捨てproject/volume・空きport・架空データを使い、通常DBは停止/初期化/移行せず、最後に通常DBの稼働状態不変と専用環境の除去を確認する。

新規構築、9→10→11→12→13の既存設定/要求保持・再適用、追加/編集/未設定/再表示、8並列再送/全体競合、旧source digest/再送、所属404/CSRF、構文不正、全rollback/復旧、履歴不変・禁止列権限を検証する。Chromiumでは正常系、構文エラー/空欄・フォーカス・390px幅、実DB停止、保存後のfetch境界での応答破棄と正確な再送、競合/比較/明示再編集、認証失効/logout消去を検証する。fetch境界注入は実通信断やDB commit応答喪失とは区別する。実施結果と未確認項目はIssue/PRへ記録する。

cronの限定構文は[更新API](../docs/API仕様/patch-api-collections.md#schedule追加編集)を正とし、Go/TSの小さなvalidatorを共通fixtureで検証する。予定計算ライブラリの追加や#19の実装は行わない。作成済Job/Reportは変更しない。

## 安全なMarkdown表示の隔離検証（Issue #84）

`make verify-report-markdown` は既存の使い捨てCompose runnerで、架空User/保存済みReportと実Chromiumを検証する。`seed-markdown-reports.py` は別namespaceの新しい架空履歴を追加し、旧履歴を上書きしない。既存seedのSQL/権限は共有し、再投入時に不一致なら全体を失敗させる。手動入口は `make seed-markdown-reports LOGIN_ID=fictional_user`。本作業では通常DBへは実行しない。

取得API・DB・本文の変更やmigrationはない。閲覧前後の履歴全体、APIのbody_markdownとDB本文一致、所有者404を検証する。画面・依存/licenseと前提は[Frontend](../frontend/README.md#保存済みreportのmarkdown表示issue-84)を参照。通常DBの稼働状態不変と使い捨てproject/volume/private状態の除去もrunnerが確認する。

## 保存済みReport一覧の追加取得（Issue #86）

GET /api/reportsは認証を先に照合し、初回/続きとも31件までのSELECTから最大30件とnext_cursorを返す。続きは予定時刻とReport IDの降順tuple境界を使い、常にJob.user_idで絞る。既存のSELECT権限/索引で開始し、migrationや権限追加はしない。具体的なv1 cursor正規形・query/認証優先・限界は[API契約](../docs/API仕様/get-api-reports.md#30件ずつのcursor追加取得)を正とする。

`make verify-report-pages` は専用Compose project/空きport/架空Userと新namespace35件のseedを使い、通常DBを起動/停止/移行/初期化しない。Go/Node/Frontend依存、Docker/Compose、既存goose/sqlc・Chromiumが必要。BROWSER_LIBRARY_PATHは既存の不足ライブラリディレクトリを指定でき、OSへは導入しない。終了時に専用project/volume/private状態の除去と通常DB稼働状態不変を確認する。

境界0/30/31/35、同日時と同一秒のマイクロ差/ID逆順、同cursor再試行、新Report挿入、他者/改変cursor・削除済Collection履歴、query拒否/未認証優先、履歴不変と発行済み有効cursor/秘密/本文のログ非混入を検査する。Chromiumでは30+5/終了、実DB停止/復旧/保持、二重操作、安全な詳細、一覧復帰/再読込、401/route/logoutの消去と遅延応答を確認する。実施結果・省略理由はIssue/PRへ記録する。

`make seed-report-pages LOGIN_ID=fictional_user` は別namespaceへ架空35件を原子的追加する手動入口で、既存値の上書きをしない。seedは実生成の成功ではない。この作業では通常DBで実行せず、runner内だけで確認する。本格の日付/Collection/Job状態/home・#19/#20・有効化/配備は含めない。

## 日付別の保存済み予定・結果（Issue #88）

`/reports` 内のリンクから `/reports/daily` を開き、日本時間の日付ごとに保存済みJobの4状態を30件ずつ読む。成功だけ既存Report詳細へ移動する。手動更新は先頭30件へ戻る。生成処理は実行しない。

ルートの `make verify-daily-jobs` は既存verify runnerの専用modeで、使い捨てCompose/架空履歴/Chromiumだけを使う。混合状態・境界/マイクロ秒・JST・所有者/削除済みCollection・不正cursor/認証優先・実DB停止復旧/保持・更新・認証消去/遅延破棄・履歴不変・通常DB稼働状態不変・後片付けと秘密値非混入を検査する。通常DBにseed/migrationを実行しない。seedは実生成成功ではない。事前条件は既存の隔離検証手順と同じで、runtime/lockfileは維持し `npm ci --ignore-scripts` を使う。

契約は[Job一覧API](../docs/API仕様/get-api-generation-jobs.md)と[日付別画面](../docs/画面仕様/日付別の予定・結果一覧.md)。検証結果はIssue/PRに記録する。

## Collection別の保存済み予定・結果（Issue #90）

ルートの `make verify-collection-jobs` は専用Compose project/空きport/架空Userだけを使い、Collection所有者とJob所有者、同一SQL snapshot、空履歴、削除済みCollection、0/30/31/35件、cursor境界、4状態、Report詳細認可、実DB停止・復旧、Chromiumの深URL復帰/選択切替/更新/logoutを確認します。最後に履歴全体と通常DBの状態を照合し、このrun専用projectとprivate fixtureを削除します。通常DBを起動・停止・初期化せず、migrationも追加しません。

依存とChromiumの準備は[既存隔離検証手順](../docs/verification-issue-17.md)と同じです。共有ライブラリが必要な場合は `BROWSER_LIBRARY_PATH` に既存directoryを指定します。実動作確認済みと未確認の区別をIssue/PRへ記録します。

契約は[Collection別Job API](../docs/API仕様/get-api-collection-generation-jobs.md)と[画面仕様](../docs/画面仕様/Collection別の予定・結果一覧.md)を参照してください。

## ホームの最新保存済みReport（Issue #92）

ルートの `make verify-home` は既存verify runnerの専用modeで、使い捨てCompose project・架空User/履歴・Chromiumを使います。ホームの保存済み表示順変更と設定一覧/再読込の一致、認証/CSRF/所有者、同時再送/競合、rollback/retry、表示順migrationのUp/Down列権限、旧作成/更新要求replay互換を確認します。ホームAPIのJST日付・4状態件数・microsecond境界・最新Report/詳細導線/更新/認証復帰も回帰します。通常DBの起動・停止・移行・初期化は行わず、終了時に履歴不変・通常DB状態不変と専用project/private状態の除去を確認します。

JobとAttempt双方の成功条件、複数成功Reportの最新選択、さらに新しいqueued/running/failed Job、現在Collection名とReport履歴名、空Collection、所有者分離、認証復帰・Report詳細・更新・logout、保存履歴不変を検証します。Fixtureは生成処理を実行せず、履歴の読取確認を生成成功とは扱いません。Chromium補助ライブラリが必要なら既存directoryを `BROWSER_LIBRARY_PATH` に指定します。

現在のDB整合性triggerはJob・Attempt・Reportの矛盾した成功/失敗組合せをcommitできないため、「Job=成功・Attempt=失敗・Reportあり」の不正行を使った分岐単独試験は行いません。保存可能な成功行と整合するfailed/running/queued行、成功Reportより新しい非成功Jobを試験し、この不正状態自体は未確認として扱います。

契約は[ホームAPI](../docs/API仕様/get-api-home.md)、[ホーム画面](../docs/画面仕様/ホーム.md)、[保護URLとログイン復帰](../docs/画面仕様/保護URLとログイン復帰.md)を参照してください。

## 保存済みScheduleの削除（Issue #109）

既存PATCHへdelete_schedule_idを追加し、本人Collection所属・停止・全体版・要求記録を確認して、他の明示編集と同一transactionで削除する。旧成功追加/編集再送では復活させない。API契約は[更新API](../docs/API仕様/patch-api-collections.md#schedule削除への拡張issue-109)。必要なmigration18はcollection_schedules DELETEだけを付与し、Downで従来のINSERT/UPDATEや他機能権限を維持する。通常起動/配備への自動適用は追加しない。

検証入口はルートの `make verify-schedule-delete`。既存Go/Node・Docker/Compose・goose・Chromiumが必要で、補助libsはBROWSER_LIBRARY_PATHを使用できる。使い捨てproject/空きport/架空データで権限Down/Up、旧要求互換・所属/認証/CSRF・混在一括保存とrollback、並列再送/競合、queued/runningを含む全履歴/Report・予定時刻保持、画面取消/再編集/応答破棄の正確な再試行、秘密非混入とcleanupを検証する。通常DBの稼働状態は読み取り比較だけを行い、migrationを適用しない。

## 保存済みWatchTargetの削除（Issue #112）

既存PATCHのdelete_target_idsと残存集合の完全target_orderを扱い、source明示削除→対象DELETE/CASCADEを先行させて他の編集/追加・版/要求記録まで同じtransactionで確定する。旧成功対象/source追加編集・順序要求で復活させない。migration19はwatch_targets DELETEだけを追加し、Downでも従来の各列INSERT/UPDATEとsource/Schedule削除権限を維持する。[API](../docs/API仕様/patch-api-collections.md#watchtarget削除への拡張issue-112)を参照。通常起動/配備への自動migrationは追加しない。

入口は `make verify-watch-target-delete`。使い捨てDB/架空データ/Chromiumと既存Go/Node・Docker/Compose・gooseが必要。補助libsはBROWSER_LIBRARY_PATHで指定できる。既存情報源削除回帰も含め、17/19の権限Down/Up、残存順序と最大order対象削除＋新規追加、source明示削除とCASCADEの併用・残存source編集、ON/OFF対象/最後の対象削除、認証/所属/CSRF・並列再送/競合/rollback・旧要求非復活、対応するqueued/running/succeeded snapshot/履歴IDと全Report保持、画面取消/再編集/応答喪失再試行を検証する。専用環境除去・秘密非混入・通常DBの稼働状態不変まで確認し、通常DBは操作しない。

## CollectionのON/OFF保存（Issue #115）

既存PATCHの通常要求へ任意enabledを追加し、状態/版だけの2項目形も同じusecaseで扱う。ON中の通常設定は拒否し、OFF中の設定+ONは保存後の対象/Schedule存在を検査して全体を原子的に確定する。旧要求digest/replay・本人lock/全体版を維持し、状態専用は設定を再送/修復しない。[API](../docs/API仕様/patch-api-collections.md#collection状態への拡張issue-115)が契約の更新先。migration20はcollections.enabled UPDATEだけを追加し、Downは同列権限だけを戻して状態値は変更しない。新規作成のenabled INSERT拒否とOFF既定は維持する。通常起動/配備への自動適用は追加しない。

入口は `make verify-collection-state`。使い捨てDB/架空データ/Chromiumと既存Go/Node・Docker/Compose・gooseが必要。補助libsはBROWSER_LIBRARY_PATHで指定できる。20 Down/Upと既存権限保持、条件不足/保存後集合の全rollback、設定+ON/最小OFFの8並列再送・1版増加、設定/表示順との競合と旧要求非反転、旧設定の停止・全履歴/前回成功時刻保持/Job非作成、実DB停止・成功応答破棄の正確な再送、最新ON再編集と認証消去、秘密非混入・通常DB状態不変とcleanupを検証する。次回予定からの実生成は#19で扱う。

## 確認付きCollection削除（Issue #118）

明示migration21で削除要求記録と最小権限を追加する。通常起動/配備には混ぜない。契約は[削除API](../docs/API仕様/delete-api-collections.md)。`make verify-collection-delete` は既存Go/Node・Docker/Compose・gooseとChromiumを使い、使い捨てDB/架空データだけで権限Down/Up、所有者/版/稼働Job、CASCADEと履歴FK NULL例外、並列再送/rollback・Job FK両方向競合、確認dialog/復旧再送を検証する。必要な既存補助libsはBROWSER_LIBRARY_PATHへ指定できる。通常DBの稼働状態不変・秘密非混入・専用環境除去も確認し、AWS/通常DB操作は行わない。

## PostgreSQLキューの実行開始（Issue #124）

内部契約は[生成キュー](../docs/generation-queue.md)。Worker専用のNOLOGINロールを新規bootstrapで準備する。既存環境では管理者が `make db-provision-generation-worker` を明示実行し、その後migration22を適用する。どちらも通常起動へ混ぜず、既存ロール/資格情報を上書きしない。Worker実プロセスと通常環境のLOGIN/資格情報注入は後続の対象で、現段階では起動しない。

`make verify-generation-queue` は専用使い捨てDB/架空データでWorkerのLOGINを一時設定し、実接続で同ID並列再送・Collection直列/独立・ロック/未来/OFF・rollback/commit応答不明の再照合・権限Down/Up/拒否・元の履歴不変とAPI状態表示を確認する。既存Chromiumで基本画面も確認し、ログ秘密非混入、専用環境除去、通常DBの稼働メタデータ不変を検証する。必要な既存補助libはBROWSER_LIBRARY_PATHへ指定する。管理者DSN/Worker資格情報は専用mode0600ファイルだけで渡し、出力・Gitに含めない。検証結果と未確認はIssue/PRへ記録する。

## 生成入力snapshot builder（Issue #127）

`internal/domain.BuildGenerationSnapshot` は有効対象・配下情報源・調査/初回lookback方針を検証して独立したJSONを返す。Collection全体をJSON化せず、[内部契約](../docs/generation-queue.md#生成入力の構築issue-127)の許可項目だけをコピーする。`ErrGenerationSnapshot` は入力を含まない固定エラー。JSONと元設定は私有データで、ログやAPI応答へ展開しない。

既存のルート `make backend-test` / `make check` に単体/race試験を含める。新しい依存・DB接続・検証用資格情報は不要。Job作成/設定読取transaction/実Workerへの接続と隔離DB・Chromiumでの一連の生成確認は後続であり、この純粋builderの試験を実生成成功とは扱わない。通常DB/既存fixture/historyは変更しない。

## 予定Jobの原子的保存（Issue #130）

[内部契約](../docs/generation-enqueue.md)に従い、`usecase.EnqueueGeneration` は将来Schedulerが選んだ予定を保存する。cronの評価・常駐起動・有効化直後の予定選定は未接続で、外部APIや手動生成機能は追加しない。採用済み入力builderとqueued→running基盤を内部で接続する。

検証は `make verify-generation-enqueue`。既存Go/Node・Docker/Compose・goose・Chromiumが必要で、既存補助libはBROWSER_LIBRARY_PATHへ指定できる。使い捨てDBに限り架空Scheduler/Worker LOGINを準備し、並列重複、設定版/Schedule/ON条件、設定変更/削除との排他、rollbackとcommit応答喪失、snapshot不変、権限Down/Up・拒否と既存画面回帰を確認する。通常DBの起動/停止・migration・role準備は行わない。

新規bootstrapにはScheduler NOLOGIN roleの準備を追加する。既存環境向けには `make db-provision-generation-scheduler` → migration23が必要だが、これは管理者が明示する操作で通常起動へ混ぜない。既存role/資格情報は上書きしない。本作業では通常環境に適用せず、Schedulerプロセス・LOGIN/資格情報注入も未実装。

## Report保存前のWorker既知失敗（Issue #145）

[内部失敗保存契約](../docs/generation-failure.md)は、既に判明した3分類の保存だけを担当する。明示migration25でWorkerへ再照合用failure_type SELECTを追加し、通常起動には混ぜない。`make verify-generation-enqueue` は既存Scheduler/Worker/heartbeatに加え、原子的失敗・再送・rollback/ack喪失・成功/heartbeat競合・権限Down/Upを専用DBで検証する。失敗判定/loop/timeout/監視/DB外ログ接続は後続。
