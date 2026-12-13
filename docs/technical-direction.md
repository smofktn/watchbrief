# WatchBrief 技術選定の前提

> **Issue #53の既存案について**：以前のAIが作成した未完成の実装案と、それに伴う文書変更を参考として保持している。具体バージョン、ハッシュ、Cookie・CSRF、migration等は、今回利用者と確認したもの以外は採用済みと扱わない。過去の検証結果も今回の実動作確認とは区別する。現在の進め方は[作業計画](work-plan.md#利用者主体で子issueを進める運用合意済み)を参照する。

> [!NOTE]
> この文書は、技術を選ぶときの目的、重視する性質、採用済みの方針と現在の候補を整理する。候補は採用決定ではない。決定した内容は、理由と影響を記録した上でシステム設計や実装文書へ反映する。

## プロジェクトの目的

WatchBriefの主目的は、個人向けの情報整理Webアプリを作ることである。補助目的として、AWSを使ったサーバー構築と運用を学ぶ。

学習目的であっても、最初から構成を過度に複雑にしない。実際のアプリに意味があり、情報や利用事例が多く、今後にも応用しやすい技術を優先する。

初期にSSHを使う背景には、将来[media-vault](https://github.com/smofktn/media-vault)でRaspberry Piをサーバーとして使う際にも、SSHやLinuxの運用経験を活かしたいという利用者の意向がある。Raspberry Piでの構築は現時点では仮の予定であり、WatchBriefの配備先を変更するものではない。他リポジトリの構成・規約をWatchBriefへ流用する決定でもない。

## 技術選定で重視すること

- 初心者でも構築、障害調査、復旧の流れを理解できること
- 小さく開始し、必要になった段階で拡張できること
- エラーハンドリングと入力検証を明示的に実装できること
- 非同期処理、timeout、部分失敗、重複実行、復旧を扱えること
- DB設計とドメイン設計を実装都合だけで崩さないこと
- 構造化ログと監視により、画面、API、Job、Attemptを追跡できること
- 性能を推測だけで最適化せず、代表的な処理を計測できること
- 認証情報や利用者データをPublicリポジトリへ含めないこと

過度なCQRSやイベントソーシングは初期候補にせず、必要十分な責務分離を目指す。Issue #53のBackendでは、ドメイン・ユースケースへ依存を向ける小さなクリーンアーキテクチャを採用する。HTTP・CLI・DB等の具体実装を外側に置き、必要なインターフェースだけを使う。[責務と依存方向](system-design.md#go内部の依存方向合意済み)を参照する。全面的なDDD実装や、すべての型の抽象化を採用する決定ではない。具体パッケージ・frameworkは必要な段階で確認する。

## 採用済みの方針と現在の候補

| 領域 | 現在の候補・意向 | 状態 |
|---|---|---|
| リポジトリ | Web、worker、共通ドメイン、インフラを同じリポジトリで扱うmonorepo | 有力候補。workspace構成は未決定 |
| 初期インフラ | 画面配信、API、Scheduler、Worker、停止監視、DBをEC2 1台へ同居。保守・障害時の利用停止を許容する | 採用。Issue #11で初期からRDSを使う決定を更新。構築・運用を学びながら段階的にAWSへ任せる |
| 初期OS | 標準版Ubuntu Server 24.04 LTS、x86_64（amd64） | 採用。26.04との比較後、これまで検討した方法で進める意向を優先。具体的な公式AMI・提供元、ソフトウェア互換性、更新・再起動は構築時に確認。24.04が省メモリであると実証した選択ではない |
| 初期EC2サイズ | `t3a.micro`、2 vCPU・1 GiB、On-Demand・Standard credit | 採用。必要な容量・性能を満たす範囲で最小化し、十分かは実測して判断する。[起動設定と料金](system-design.md#初期ec2の作成設定と料金issue-21合意済み)を参照。採用・作成承認と実際の稼働確認は区別する |
| 初期リージョン | 東京（`ap-northeast-1`）にEC2と専用VPCを配置する | 採用。日本からの利用を想定し、近い地域へまとめる。外部AIサービスの利用地域は別途確認 |
| 初期ネットワーク | WatchBrief専用VPCを新規作成し、パブリックサブネットにEC2を置き、Internet Gateway経由で接続する | 採用。デフォルトVPCと分け、初期はIPv4のみ。まずコンソールでVPCのみ手動作成し、各部品を学ぶ。[VPCとサブネットの合意設定](system-design.md#初期ネットワークの方針)を参照。Internet Gatewayとサブネット専用ルートテーブルの設定にも合意。実際の疎通・通信許可は別途確認する |
| 公開IPv4 | Elastic IPを1つ使用する | 採用。EC2停止・起動時もドメインの接続先を維持する。保持中の課金と不要時の解放を管理する |
| 独自ドメイン | 取得して利用するが、具体的な決定は後回しにする。アプリ別の取得と共用親ドメインの利用を比較候補として残す | 共用方針を未決定へ更新。名前の候補にsmofktnが挙がったが、完全な名前、登録事業者、DNS、予算、更新・登録者情報の扱いは未決定。購入は別途確認 |
| アプリの分割 | FrontendとAPIを分離し、EC2上ではAPI、Scheduler、Worker、停止監視を別プロセスで動かす | 採用 |
| Web公開の入口 | 同じEC2のnginxが画面ファイルを配信し、ブラウザのJavaScriptからのAPI要求を中継する | 採用。同じサイトURLで利用する。ドメイン、HTTPS、内部ポートなどの具体設定は未決定 |
| 初期API・DBの接続範囲 | APIプログラムとPostgreSQLはEC2内部からのみ接続可能とし、待受設定とSecurity Groupで外部からの直接接続を許可しない | 採用。具体的なアドレス・ポート・ソケット方式、認証、管理用接続設定は未決定 |
| EC2の管理接続 | 初期は管理回線のグローバルIPに限定したSSH鍵認証。パスワードによるSSHログインは無効化。将来はSession Managerへ早めに移行 | 採用。移行優先度はDBのRDS分離の次くらいが目安。初期鍵はED25519・pemを採用し、[鍵の保管方針](system-design.md#iamos権限秘密情報)に従う。実際のIP、端末上の鍵の配置・権限、OSユーザー・権限、移行時期・手順は未決定 |
| AWS運用者のログイン | IAM Identity Center | #21で採用。東京・単一リージョン・AWS所有キー・追加リージョンなし。Identity Centerディレクトリの作業用ユーザーをグループ経由で初期構築用の管理者権限へ割り当て、認証アプリのMFAを使う。具体設定・残る確認は[現在の設計](system-design.md#aws運用者のログインissue-21合意済み)を参照。採用・実行承認と設定/検証結果は分ける |
| 初期の起動管理 | systemdで各プロセスを管理する | 採用。具体設定は未決定 |
| 初期デプロイ | 運用者が更新を開始する手動デプロイ | 採用。配置・再起動・確認・切り戻しの流れを学び、後の自動化を見据える。スクリプト化、ビルド場所、転送、DB変更対応、自動化方式・時期は未決定 |
| 将来のインフラ | DBをRDSへ分離し、アプリをコンテナ化してECSなどで動かすことを目指す | 将来の方向性として合意。移行時期・条件・具体的な実施順、ECSの採用確定とFargateなどの実行方式は未決定 |
| Frontend | Vue 3・TypeScript・Vite | 利用者と採用に合意。Vueで画面を構成し、TypeScriptで型を検査し、Viteで開発・ビルドする。旧AI案のJavaScript module・独自ビルドは今回の採用構成としない。Node.jsは26.13.0を固定し、依存の具体バージョンと互換性は導入時に確認する |
| UIコンポーネント | PrimeVue | 利用者と採用に合意。Vue 3・TypeScript対応の部品を組み合わせる。標準テーマから始める案で、具体テーマ・版・ライセンス条件は導入時に確認する。有料テンプレート・サポートの購入は含まない |
| Frontend状態管理 | TanStack Query | サーバー状態管理の候補。自動retry・再取得・cache既定値はそのまま採用しない |
| Client store | Piniaは初期候補にしない | 必要性が生じた場合に再検討する |
| Backend | Go。開発用の版は1.27.3 | Go採用とasdfでの版管理に合意。HTTP framework・具体ドライバーは必要な段階で確認する。旧AI案のnet/http等は今回の採用決定と区別する |
| DBアクセス | SQL＋sqlc | 利用者と方針に合意。User保存にはpgx v5.12.0、コード生成はsqlc v1.31.1を固定して使う。旧AI案の比較・版は[参考の実装方式](auth-implementation.md#最小構成と選定)に保持する |
| 初期認証 | アプリのID・パスワード認証とPostgreSQLで管理するサーバー側セッション。Cookieでランダムトークンを渡す | Issue #1で採用。ログアウト時にサーバー側で無効化でき、既存DBを使えることを重視。Basic認証・自己完結型JWTは見送り。Cookieの保護属性・Go標準CSRF防御・Origin完全一致検証は[API共通仕様](API仕様/README.md#cookieの保護とcsrf合意済み)に合意。保存更新等の未決定事項は実装前に具体化。旧AI案とは区別する |
| パスワードハッシュ | Argon2id | 利用者と方式に合意。ランダムsaltを使い、管理コマンドとAPIで同じ処理を共有する。[設計](system-design.md#共通パスワードハッシュ合意済み)に従い、入力条件は[プロダクト仕様](product-definition.md#ユーザーと認証)の合意に従い、初期プロファイル・ライブラリ・保存形式は[共通ハッシュ](password-hashing.md)へ記録する |
| ユーザー作成・パスワード再設定 | 共通ハッシュ処理を使う管理コマンド。再設定では対象Userの全既存セッションを無効化 | Issue #1で再設定時の失効に合意。パスワード更新と失効は同じDBトランザクションで確定。User作成・共通hashの詳細は[Issue #53の基本設計](system-design.md#issue-53の基本設計)から具体化。再設定は[専用CLI・共通transaction advisory lock・PHC再読取](password-reset.md)で実装 |
| ログイン失敗制限・認証専用記録 | 初期MVPでは作り込まず後続改善 #49 へ回す | 利用者の指示を反映。通常の認証・認可・入力検証と既存のエラーログ・秘密情報非出力は維持。具体的な制限・イベント記録・専用監査機能は未採用 |
| 通常実行と管理操作の権限 | アプリの非root実行、DB通常実行用と管理用の権限分離、AWS APIが必要な場合の最小権限IAMロール | #53では[通常API・User作成・migrationの用途別分担](database-design.md#用途別のdb権限合意済み)にも合意。Issue #1で大枠に合意。通常のアプリへOS・DB・AWSの管理権限を渡さない。ユーザー・ロール名、プロセス別の配分、具体設定・試験は実装・構築へ |
| Secretの保管 | 初期のEC2保護ファイル案と、Secrets Managerへの早期移行 | 利用者の意向を記録。具体方式・移行時期・費用は未決定。取得処理をアプリの接続処理から分ける構成は提案。Parameter Storeの中間導入やAWS作成・課金は決定していない |
| migration | gooseによるversioned SQL migration | 利用者と採用に合意。SQLの適用・適用済みバージョン管理をgooseへ任せ、API起動とは別に管理用権限で明示実行する。旧AI案の独自psqlスクリプトは今回の採用方式ではない |
| DBの配置 | 初期はアプリと同じEC2、将来はRDSへ分離 | 採用。自前運用とマネージドサービスの違いを段階的に学ぶ |
| RDSの公開境界 | インターネットへ公開せず、通常のDB接続元をアプリ実行環境に限定する | 将来RDSを使う場合の方針として合意。具体設定と管理用接続経路は未決定 |
| 初期DB製品 | PostgreSQL | 採用。複数プロセスでの利用、自前DBの運用学習、将来同じエンジンでRDSへ移せることを重視。SQLiteは初期の管理が簡単だが、今回の目的から見送る |
| 初期DBストレージ | OS用とは別のDB用EBSへPostgreSQLのデータを保存し、EC2削除時も保持（`DeleteOnTermination=false`） | 採用。初期はOS用8 GiB・DB用2 GiBのgp3、OS用は終了時削除・DB用は保持。DB用は全体を1つのext4として使う。初回作成の照合・承認と再初期化の禁止は[初期EC2の設計](system-design.md#初期ec2の作成設定と料金issue-21合意済み)に従う。保持中は課金対象。マウント先とUUIDによる起動時マウントは同設計に従う。DBデータの具体配置・権限、未マウント時の起動拒否、保持後の管理・削除手順は構築時に具体化・検証する。バックアップではない |
| EBS暗号化 | OS用・DB用とも東京リージョンのAWS管理KMS鍵 `aws/ebs` で暗号化する | 採用。初期にはカスタマー管理鍵を作らず管理負担を抑える。構築時に暗号化状態と使用鍵を確認する |
| DBの具体構成 | ローカルはPostgreSQL 18.6、公式postgres:18.6-bookworm。初期EC2は18系をPGDGからUbuntuへ直接導入 | 採用。ローカルは[ローカルPostgreSQL](local-postgresql.md)、EC2は[導入方針](system-design.md#初期ec2へのpostgresql導入issue-21合意済み)に従う。本番の具体的なパッケージ版・認証・保存先と将来の移行先エンジン（Auroraを含む比較）、サイズ、可用性構成、バックアップ設定、料金見積もりは未決定 |
| AI | Amazon Bedrock、OpenAI API、または併用 | 未決定。BedrockはAWS学習との相性から候補 |
| 情報収集 | AIサービスとは別のWeb検索・取得手段 | 未決定 |
| 外部URL取得のSSRF対策 | 初期MVPで内部向け接続を拒否し、名前解決後の実接続先・転送先にも適用 | Issue #1で大枠に合意。具体アドレス判定・HTTPクライアント・外部サービス側の制御範囲と試験は #20 へ |
| 外部サイトの危険判定 | 悪意あるサイトを拒否する仕組みを将来導入したい意向 | #50で追跡。初期MVPへ追加しない。危険性の定義・方式・サービス・料金は未決定。初期SSRF方針とは別に扱う |
| IaC | Terraformを使う方針。最初はコンソールで手動構築 | #21で比較・合意後、まずAWSの各部品を経験し、その構成を理解しながらTerraformへ記述する順へ更新。実導入時期・配置・state管理・コード化範囲の詳細は未決定。[構築順](system-design.md#構築順費用実装への引き継ぎ)を参照 |

Issue #53の現在の構成と検討中の画面・APIは[基本設計案](system-design.md#issue-53の基本設計)を参照する。旧AI案の具体バージョン・パスワードハッシュ・Cookie・CSRF・配置と比較理由は[参考の実装方式](auth-implementation.md)に保持する。旧案だけを理由に採用しない。Router・TanStack Query・queue等は必要性を確認してから判断する。

Frontendの一次情報は[VueのTypeScript対応](https://vuejs.org/guide/typescript/overview.html)、[Vite](https://vite.dev/guide/)、[PrimeVueのソース・ライセンス](https://github.com/primefaces/primevue)を参照する。UIライブラリは画面部品を担当し、認証・認可・CSRF・APIの入力検証を代替しない。

PrimeVueの採用合意は、最新メジャー版の利用条件への同意を意味しない。npm配布物のPrimeVue 5.0.4と `@primeuix/themes` 3.1.0は、従来のMIT版とは異なるPrimeUI Licenseを記載し、ライセンスキー・Community Licenseの適格条件と年次更新を求めている。これらの版は未導入・未採用とする。利用者へ条件と保守上の制限を説明し、今回はMIT版の4系で進める。配布物：[PrimeVue 5.0.4](https://registry.npmjs.org/primevue/-/primevue-5.0.4.tgz)、[themes 3.1.0](https://registry.npmjs.org/@primeuix/themes/-/themes-3.1.0.tgz)。旧GitHubリポジトリのMIT表記だけで最新版の条件を判断しない。

表示確認用の骨格はPrimeVue 4.5.5と `@primeuix/themes` 1.2.5を固定し、標準テーマAuraを使う。両配布物のライセンスはMITだが、[公式リポジトリ](https://github.com/primefaces/primevue)では4系はセキュリティ修正のみの保守とされ、通常の不具合修正・新機能開発は継続しない。無料の最新版として扱わず、この保守上の制限を維持する。Vue 3.5.44・Vite 8.3.5・plugin-vue 6.0.10・TypeScript 6.0.3・vue-tsc 3.3.14を固定する。TypeScript 7は型検査ツールの対応範囲外のため使わない。現在の起動・ビルド手順は[Frontend](../frontend/README.md)を参照する。

### migrationツール（goose採用）

gooseを使い、`backend/db/goose/000001_create_auth.sql` 等の番号付きSQLでスキーマ変更を管理する。現在のDDLと起動手順は[ローカルPostgreSQL](local-postgresql.md#テーブルmigration)を参照する。旧案のmigrationsディレクトリは参照しない。1ファイルに `-- +goose Up` と `-- +goose Down` を記述し、適用・適用状況の管理をツールへ任せる。Goでスキーマ変更を書く方式やORMの自動migrationは今回の採用に含めない。

sqlcはGoのDBアクセスコードを生成し、gooseは実DBへSQLを適用する。sqlcはgoose形式のmigrationを読み、Down側を無視できる。役割を分け、API起動時にはmigrationを実行せず、通常APIとは別の管理用DB権限で明示実行する。旧AI案の独自psqlによる版管理を採用・完成させる決定ではない。

golang-migrateもSQLベースの代替候補として比較したが、Up/Downを同じファイルで確認でき、sqlcも形式を読めるgooseを採用した。代わりにgoose固有のコメント形式を覚え、ツールの版を管理する必要がある。Downは削除したデータの復元を保証せず、特に初期テーブルの削除は認証データを失うため通常操作にはしない。接続設定の安全な渡し方、権限、transaction・並行実行制御、失敗後の復旧、版固定は導入前に検証する。CLIはv3.29.0を固定し、専用ロールと秘密ファイルで実行する。未検証の範囲を含む実行結果はIssueへ記録する。

一次情報：[gooseのSQL形式](https://pressly.github.io/goose/documentation/annotations/)、[CLI](https://pressly.github.io/goose/documentation/cli-commands/)、[sqlcのmigration対応](https://docs.sqlc.dev/en/stable/howto/ddl.html)、[golang-migrate](https://github.com/golang-migrate/migrate)。


### Node.jsの開発用バージョンとnpm依存の管理

利用者からNodeの脆弱性を懸念する意向があり、開発用Nodeは26.13.0 LTSをasdfで導入し、ルートの `.tool-versions` で固定する。Viteを採用する方針は維持する。npm依存の具体的な構成と以下の運用方針は、依存導入時に確認する提案として区別する。

- Vue・Vite・PrimeVue等の依存を導入する際に、採用する版とNode 26.13.0の互換性を確認する。旧AI案のNode 22固定条件を自動採用しない。
- バージョン固定は更新を止める目的ではない。Node公式のセキュリティ情報とサポート期間を確認し、修正版が出たら影響確認・ビルド・テストを行って更新する。特定の版に脆弱性がないことを保証しない。
- Node本体とnpm依存を分けて確認する。npm依存はlockfileに従う `make frontend-install` で再現性を確保し、開発用を含めた `make frontend-audit` と依存の変更内容を確認する。auditはNode本体の修正状況や未知の問題・悪意あるパッケージがないことを証明するものではない。自動の強制更新を安全性確認の代替にしない。
- Node/Viteは開発・ビルドに使う。本番はViteで作った静的ファイルをnginxで配信し、APIはGoで動かす既存方針を維持する。NodeのHTTPサーバーやVite開発サーバーを本番公開しない。開発・依存取得・ビルド中のリスクは残るので、不要な依存を増やさず、本番の秘密をFrontendへ渡さない。

一次情報：[Nodeのサポート状況](https://nodejs.org/en/about/previous-releases)、[Node 26.13.0 LTS](https://nodejs.org/en/blog/release/v26.13.0)、[2026年10月のセキュリティ修正](https://nodejs.org/en/blog/vulnerability/october-2026-security-releases)、[npm audit](https://docs.npmjs.com/cli/v11/commands/npm-audit/)、[Viteの本番ビルド](https://vite.dev/guide/build.html)。採用依存の監査・互換性試験は依存導入時に行う。

## ブラウザ側のデータ取得

ブラウザ側のcacheは積極的に永続化しない。TanStack Queryなどを採用する場合も、次をWatchBriefの画面仕様に合わせて明示設定する。

- GETの自動retryと回数
- window focus時の再取得
- inactive queryのメモリ保持時間
- HTTP cacheとの責務分担
- 画面に表示する再試行操作との整合

CRUDなど状態を変更する処理は、重複変更を避けるため無条件の自動retryを行わない方向で検討する。具体的なHTTPエラー分類とretry条件はIssue #7で決める。

## 技術選定の進め方

1. 認証、生成ジョブ、インフラなど、選定に必要な要件を対象Issueで整理する。
2. 候補ごとの学習コスト、実装量、運用性、障害時の調査方法を比較する。
3. 必要なら小さな縦切り検証を行い、推測ではなく結果を記録する。
4. 採用理由、見送った案、影響範囲をIssueへ記録する。
5. 決定を `docs/system-design.md`、セットアップ手順、依存関係定義へ反映する。

## 関連Issue

- [#1 認証・公開境界・秘密情報](https://github.com/smofktn/watchbrief/issues/1)
- [#7 生成ジョブの失敗時動作・ログ・再実行](https://github.com/smofktn/watchbrief/issues/7)
- [#9 WatchBriefのアプリ構想](https://github.com/smofktn/watchbrief/issues/9)
- [#11 EC2 1台構成のインフラ・運用](https://github.com/smofktn/watchbrief/issues/11)

User保存用の現在のsqlc生成とpgx接続・試験は[Backendの手順](../backend/README.md#sqlcとuser保存の準備)を参照する。端末入力用x/term v0.47.0・ULID v2.1.2を管理コマンドで使用する。現在の手順は[架空User作成](../backend/README.md#架空userの作成)を参照する。

## 日付別履歴の読み取り（Issue #88）

既存Vue/Go/SQL＋sqlc、共通session/useResourceで構築し、新しい依存・runtime・migrationを追加しない。[Job一覧API](API仕様/get-api-generation-jobs.md)は既存成功Report一覧と異なるJob用cursorを使い、Frontendはcursorを解読・再生成しない。固定30件のkeysetと手動更新で開始する。

## Collection別履歴の読み取り（Issue #90）

既存Collection一覧API・Job用cursor・認証session/useResourceを使い、追加依存/runtime/DBスキーマ/migration/index/権限を増やさない。選択画面と選択Collectionの深いURLを分ける。候補を取得後に履歴APIを呼ぶが、APIはブラウザ側の選択や先行確認を信頼せず、CollectionとJobの所有者条件をSQLで再検証する。

共通化は既存Job cursor・認証・UI資源管理に限る。#88の日付グループ/全Job読み取りを無理にCollection featureへ統合しない。cursorはCollectionスコープや認可を表さず、切替時には破棄し、SQLは各ページでCollection条件を固定する。

選択URLのroute切替中だけは、同じ認証epochで直前の候補GETが確認したCollection候補をメモリ保持し、次の候補GETが検証済みになった時点で置き換える。明示更新、取得失敗、route外遷移、logout/identity recheckで直ちに消し、abort後の古い応答を候補へ反映しない。候補はUI選択肢の表示専用で、履歴APIの認可を代替しない。画面状態の境界は[Collection別画面仕様](画面仕様/Collection別の予定・結果一覧.md#urlと認証)を参照する。

## ホームの最新Report表示（Issue #92）

既存Vue/Go/SQL+sqlc、session/useResource、Markdown安全表示を再利用し、保護画面 `/home` と読み取りAPI `GET /api/home` を追加する。API応答は現在Collectionの `{id, name, latest_report_id}` のみに絞り、本文・snapshot・保存時Collection名をホーム用JSONへ複製しない。保存済み成功Reportは各Collection内で `scheduled_at DESC, report.id DESC` の先頭を使う。新runtime・依存・migration・権限・indexは追加しない。

3つの主要ナビの本人情報リンク枠をホームへ接続する一方、`/me`、`/` のredirect、ログイン後の既定先は維持する。新 `/home` は認証済み保護URL allowlistへ追加し、深いURLのログイン復帰を試験する。当日状態・並べ替え・次回予定はこの範囲外である。

## ホームの本日予定状態（Issue #94）

既存Vue/Go/SQL+sqlc、認証session/useResource、`generation_jobs(user_id, scheduled_at, id)`索引、API SELECT権限を再利用する。時計はusecaseで差し替え可能にして、一度読んだ時刻からJST当日境界を作り、既存ホームqueryへUTC境界を渡す。1つのSQL snapshotで現在Collection、本日Job.statusの4件数、最新成功Report IDを読む。

runtime、依存、テーブル、migration、index、権限は追加しない。件数0の欄省略は画面側の判断で、Job0件を失敗や未実行と解釈しない。詳細な応答と表示契約は[API](API仕様/get-api-home.md)・[ホーム](画面仕様/ホーム.md)を参照する。

## ホームからのCollection表示順変更（Issue #96）

既存Vue/Go/SQL+sqlc、session/useResource、Collection全体versionとowner advisory transaction lock namespace 18を再利用する。並べ替えの期待状態と本人の全順序を比較し、`display_order,id` の現状態と各行versionが一致した場合だけ一括保存する。専用要求digest/replay記録と必要列だけのDB権限にmigrationを追加し、runtime・外部依存・表示順一意制約・登録件数上限は追加しない。

Collection削除APIも同じowner lockを共有し、順序更新との競合を直列化する。ホームのReport主導線/本日件数、既存設定一覧、認証epoch/route/logout消去と遅延破棄は維持する。具体契約は[API](API仕様/put-api-collection-order.md)・[画面](画面仕様/ホーム.md#collection表示順の変更issue-96)を参照する。

## WatchTarget表示順の一括保存（Issue #100）

既存Collection PATCHへ任意の完全 `target_order` と新規対象client keyを追加する。保存済みIDと未保存行を一列にして送り、本体/対象変更/順序/全体版/request digestを既存本人単位lock・同一transactionへまとめる。旧要求では追加値を省略して既存digestを保つ。同じ表示順なら対象order値を正規化しない。実際の移動だけ `display_order` を変更し、既存UPDATE権限に列権限を一つ追加する。新規登録総数制限、一意制約、削除/ONOFF/有効化、生成は追加しない。契約は[更新API](API仕様/patch-api-collections.md#watchtarget並べ替えへの拡張issue-100)と[画面](画面仕様/コレクション本体の編集.md#watchtarget並べ替えissue-100)を参照する。

## 保存済み情報源の削除（Issue #106）

既存Vue/Go/SQL+sqlc、PATCH、owner lock namespace 18、Collection全体version、request digest/replayを再利用し、任意の `delete_source_ids` で削除を表す。省略/空は維持。旧payloadのJSON field順/digest形を保つため末尾のomitemptyフィールドとして追加し、過去要求照合を現在所属の検証より先に維持する。migration17は `information_sources` のDELETEだけを追加し、Downでその権限だけを戻す。新API、即時保存、依存追加は行わない。Job等の履歴は物理的にもAPI上も変更しない。

## WatchTarget有効状態の一括保存（Issue #103）

既存Collection PATCHのtargets行だけへ既存対象用のoptional enabledを加え、未指定と明示falseを区別する。新規対象はON固定。既存lock/version/request digest/replayと他の配下変更を共有し、旧正規化JSON・過去digestを変えない。migration16はAPIへenabled列UPDATEだけを追加し、Downも同列だけを戻す。ON/OFFだけではInformationSourceを変更せず、同一要求で明示された情報源編集は既存どおり保存する。Job/Attempt/Report/input_snapshotは不変。runtime/依存・新API/要求表・Collection有効化/削除・生成は追加しない。migrationのUp/Down試験は対象版へdown-toして実施し、既存14/15と今回16の確認後に検出したlatest版へup-toで戻す。詳細は[API](API仕様/patch-api-collections.md#watchtargetの有効状態変更issue-103)と[画面](画面仕様/コレクション本体の編集.md#watchtargetの有効状態issue-103)を参照する。

## 保存済みSchedule削除（Issue #109）

既存Vue/Go/sqlc・PATCHへ末尾omitemptyのdelete_schedule_idを追加し、旧digest/replayを維持する。schedule変更との同時指定を拒否し、所属限定DELETEを同じowner lock/version transactionへ組み込む。migration18はSchedule DELETEだけを追加する。Frontendは削除予定/取消を既存下書きに含め、最新値への置換と認証/routeの消去を共通化する。runtime/依存、新API/要求表は追加しない。詳細は[API](API仕様/patch-api-collections.md#schedule削除への拡張issue-109)を参照する。

## 保存済みWatchTarget削除（Issue #112）

既存PATCH末尾へomitemptyのdelete_target_idsを追加し旧digest/replayを保つ。完全target_orderは残存対象＋新規行とし、配下source明示削除→所属限定対象DELETE/CASCADEを先行させ、既存の対象追加/編集/並べ替え・source/Schedule変更・版/要求記録を同じtransactionで確定する。migration19は対象DELETEだけを追加。Vueの既存下書きへ削除予定を加え、配下入力保持・取消・最新値置換・認証/route消去を共用する。runtime/依存・即時保存APIは追加しない。[API](API仕様/patch-api-collections.md#watchtarget削除への拡張issue-112)を参照する。

## Collection状態保存（Issue #115）

既存PATCH・Vue編集composable・Go usecase/adapter・SQL+sqlcを再利用する。通常要求の任意enabledと最小2項目の状態専用形を区別し、正規化末尾のenabled/state_only omitemptyで旧digest/replayを保持する。state_onlyは内部の形識別でwireへ露出しない。新要求表/別API/依存は追加しない。migration20はenabled列UPDATEだけを追加し、同じowner lock/全体版transactionでON条件と1版増加・要求記録を確定する。[API](API仕様/patch-api-collections.md#collection状態への拡張issue-115)を参照する。

## Collection削除（Issue #118）

既存Go/pgx/sqlc/gooseとVue構成を使い、新依存を追加しない。専用DELETEと最小要求記録、native modal dialog、世代/認証照合と正確な再送を使う。専用隔離DBで両方向FK競合とrollbackを確認し、履歴比較では削除Collectionの完了Job.collection_idのNULL化だけを許容する。[契約](API仕様/delete-api-collections.md)。

## PostgreSQL待機キューと実行開始（Issue #19・#124）

UX・テスト容易性・実装コストの優先委任により既存PostgreSQLのGenerationJob表を待機キューに採用。既存Go/pgx/sqlc/gooseを使い、新依存/外部サービスを追加しない。[キュー契約](generation-queue.md)を参照。実行開始の基盤から分割し、timeout等の未決値・Worker/監視の実プロセスは後続で具体化する。
