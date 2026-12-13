  # WatchBrief 作業計画と将来候補の追跡

## この一覧の位置付け

既存Issueと設計文書から、初期実装への引き継ぎと将来候補を整理した一覧である。棚卸しの出典はIssue #1・#3・#7・#9・#10・#11・#14の本文・コメントと各設計文書。旧Issue #2・#4・#5・#6・#8は廃止経緯を確認した。

ここは作業の追跡先と進行順の提案をまとめる。機能仕様の正本は[プロダクト仕様](product-definition.md)。Issue起票は候補の採用・MVPへの追加・着手順の合意ではない。AWS作成・課金・外部公開は別途合意してから扱う。Issueのclose/reopenは利用者の明示指示時だけ行う。

Issue本文の古い表現より、後の合意コメントと正本文書を優先する。ブランチ・コミット・PRの状態はGitHubと作業ツリーで都度確認する。

## Issue #1の整理状況と完了条件

初期ユーザー作成・再設定の骨格と、再設定時の全既存セッション無効化に合意した。パスワード更新と無効化を一体で確定し、具体ハッシュ・User作成は#53、再設定CLI・競合制御は[再設定の詳細](password-reset.md)を参照する。本番の管理接続・運用検証は構築時に扱う。

ログイン失敗制限と認証専用記録は、利用者の指示により初期MVPでは作り込まず #49 へ回す。既存の認証・認可・エラーログと秘密情報非出力は維持する。

初期MVPでは内部・メタデータ宛ての取得を拒否するSSRF対策を行い、名前解決後の実接続先と転送先にも適用する大枠に合意した。具体ライブラリ・設定・異常系と外部サービス側の制御範囲は #20、取得拒否・部分失敗は #7 へ引き継ぐ。公開サイト自体の悪意を判定する機能は将来対応 #50 とする。Cookie・CSRFの具体方式は合意どおり実装時の詳細設計へ残す。

大枠の議題は整理した。Secret保管・注入の初期案と早期移行意向は未決定範囲を明記して引き継ぎ、正常フロー・分類・権限・交換／漏えい対応・後続Issueの整合を確認して設計PRにまとめる。実装・AWS構築・全詳細値の決定をこのIssueの完了条件へ加えない。

残る作業は設計文書・引き継ぎの最終確認とPRレビューであり、追加の大枠相談は予定していない。レビューで仕様変更が必要になれば未決定として相談する。Issueを閉じる操作は利用者の明示指示時だけ行う。

## 実装開始までの推奨順（未合意の計画案）

1. #1 の設計文書と引き継ぎをレビューする。
2. #17 は下記の子Issueへ分けて進める。最初は #53 の「架空User作成→ログイン→本人情報表示」までを実装・検証し、その後にログアウト、元URLへの復帰、設定・保存済みReport取得、再設定を足す。架空データで確認し、Report生成やAWS構築を前提にしない。
3. #18 の設定編集・閲覧へ広げる。#7 で非同期処理とログ・障害時の全体像を揃え、#19 のScheduler→Worker→DB→Report閲覧を検証用応答でつなぐ。
4. #20 で外部AI・検索・取得方式を比較して接続する。料金の発生する検証は別途確認する。
5. #21・#22 で初期EC2配備と運用を具体化する。構成・料金・公開の合意後に作成・検証する。

#7の全設定値や #23以降の将来候補をすべて完了するまで、#17の実装開始を待たせる計画にはしない。ただし各実装で必要な認証・入力検証・整合性・秘密情報の扱いは、その部分の実装と合わせて設計・確認する。最初の正常系を通しただけで異常系・公開準備が完了したとは扱わない。

## Issue #17の子Issueと最初の確認範囲（合意済み）

利用者と、小さく動作確認できる単位で進めることに合意した。#17は全体の追跡先として維持し、最初の完了範囲を全体フローから #53へ絞る。各子Issueで必要な詳細設計→実装→確認を行い、後続の詳細をすべて決めてから着手する進め方にはしない。

| 順序 | 子Issue | 確認する動作 |
|---|---|---|
| 1 | [#53](https://github.com/smofktn/watchbrief/issues/53) | 架空Userを管理コマンドで作成し、ログインして本人情報を表示する |
| 2 | [#54](https://github.com/smofktn/watchbrief/issues/54) | ログアウト後、同じセッショントークンの利用を拒否する |
| 3 | [#55](https://github.com/smofktn/watchbrief/issues/55) | 保護URLからログインへ遷移し、成功後に安全な元URLへ戻る |
| 4 | [#56](https://github.com/smofktn/watchbrief/issues/56) | 自分の架空Collection設定を取得・表示し、他Userの設定は取得させない |
| 5 | [#57](https://github.com/smofktn/watchbrief/issues/57) | 自分の保存済みReportを取得し、他Userは404、Collection削除後も認可を維持する |
| 6 | [#58](https://github.com/smofktn/watchbrief/issues/58) | パスワード再設定後に全既存セッションを拒否し、同時処理でも失効がすり抜けないことを確認する |
| 7 | [#59](https://github.com/smofktn/watchbrief/issues/59) | DB障害・復旧とログ非混入を横断確認し、全体の起動・検証手順をまとめる |

Issue #53の既存AI実装案は[認証の実装方式](auth-implementation.md)、その起動案は[ローカル手順](local-development.md)、過去の検証状況は[担当記録](verification-issue-53.md)を参照する。参考として残す未完成の案であり、利用者の採用決定・今回の実装成果とは区別する。

認証・認可・CSRF・入力検証・整合性・秘密情報保護は各処理の実装時から扱い、最後の横断確認へ延期しない。必要な依存・完了条件は各子Issueで管理する。#53でログイン・本人情報取得を通しただけで、#17全体を完了したとは扱わない。

### 利用者主体で子Issueを進める運用（合意済み）

今回の #17完了作業では、利用者の明示依頼により残る子Issueをサブエージェントへ順次委任し、実装・セルフレビュー・独立レビューと修正・親向けPR・親へのマージまで進める。通常フォルダーを使い、同時に複数担当が編集しない。既存仕様の変更・未採用候補の一括採用を承認するものではない。Issue状態変更と #17からmainへのマージは今回の委任範囲に含めない。以下は一般の相談時の進め方として維持する。

以前のCodex担当・レビューセッションを起動する運用と、その後の利用者がコードを書く運用は、以下の進め方へ更新する。

- API設計・画面設計・アーキテクチャは利用者とAIが一緒に検討する。全体像を短く示した後、一度に1つの議題を扱い、提案と合意済みを区別する。
- 合意した範囲の実装・テスト・セルフレビューはAIが担当し、実際の動作を確認してから次へ進む。通常の実装上の細部は理由を説明して判断し、利用者体験や合意済み仕様を変える判断は相談する。未合意の工程をまとめて実装したり、別エージェント・Codex担当・tmux監督処理を起動したりしない。
- 通常の作業フォルダーでブランチを切り替え、worktreeは使わない。#17の子Issueは必要な成果をコミットした#17を起点にブランチを作る。未コミット変更はブランチの履歴に含まれないため、分岐前に内容と基点を確認する。
- #17の全体管理・レビューを扱うメインセッションと、子Issueの支援セッションを区別する。同じ作業フォルダーで同時に編集やブランチ切替をしない。
- 実装後はセルフレビューし、指摘修正と必要な再検証を行う。実動作確認済み・文書のみ確認・未確認を分け、未解決を完了扱いにしない。
- 明示された継続委任では、窓口が正本・未完了範囲から次の小子Issueを選定して担当へ指示し、子Issueごとに設計→設計セルフレビュー/修正→実装/テスト→実装・テストのセルフレビュー/修正→必要な再テスト→Issue全体セルフレビュー→窓口独立レビュー→親への統合を1件ずつ進める。次Issueは窓口が選定し、実装担当の並行/先行着手は含まない。正本にない機能・要件変更・外部サービスの採用、Issue状態変更、AWS/通常DB操作は別途扱う。
- 利用者が継続委任と親→main統合を明示した対象範囲では、窓口が子の親統合後に親向けmain PRを作り、最新head CI成功後に統合できる。これはその明示委任の範囲だけに適用し、将来の別作業に対する恒久的・無条件の許可ではない。実装担当は子/親いずれもmergeしない。
- 決定は担当docs、経緯・進捗・検証結果はIssue・PRへ残す。既存AI案は参考として残し、具体方式を利用者の採用決定として扱わない。実行ログ、セッションID、制御用ファイルはGitへ追加しない。
- Issueのclose/reopenは引き続き利用者の明示指示時だけ行う。

設定編集・本格的なReport閲覧は #18、生成処理は #19、外部接続は #20、AWS配備は #21、運用監視は #22、ログイン試行制限・認証専用記録は #49へ分ける。機能仕様・業務ルールを変更する分割ではなく、技術の具体方式は必要な段階で詳細化し、採用理由と影響する設計へ記録する。

現在のローカル構築・正常経路・実DB停止と復旧の横断検証は[起動・確認手順](verification-issue-17.md)を参照する。手順と実行結果を区別し、結果はIssue/PRへ記録する。

## PRの自動検証（Issue #70・合意済み）

[#70](https://github.com/smofktn/watchbrief/issues/70)は、#17・#68の既存Make入口をGitHub Actionsへ接続する最小CIを担当する。main向けPRで依存準備→テスト・型検査・差分検査→ビルドを実行し、GitHub上で結果を確認する。runtimeの正本は `.tool-versions`、利用手順と対象外は[CI手順](../CONTRIBUTING.md#ciissue-70)を参照する。実行結果はIssue・PRに記録する。

実DB・PTY・Chromium E2EのCI化やcoverageの強制は含めない。手動配備・HTTPS・復旧は #21、手動手順を確立した後の配備自動化は #29に分ける。今回のCI採用は #29の方式採用やAWS作成・課金・公開の承認を意味しない。

## 初期実装・構築への引き継ぎ

| Issue | 対象 | 主な入力 |
|---|---|---|
| [#17](https://github.com/smofktn/watchbrief/issues/17) | 実装：Vue・Go・PostgreSQLでログインからReport取得・ログアウトまで通す | docs/system-design.md のIssue #1認証フロー、docs/database-design.md の認証セッション |
| [#18](https://github.com/smofktn/watchbrief/issues/18) | 実装：コレクション設定の編集と保存済みReportの閲覧をつなぐ | docs/product-definition.md の画面構成、docs/database-design.md |
| [#19](https://github.com/smofktn/watchbrief/issues/19) | 実装：Scheduler・Worker・停止監視による生成Jobの一連の処理を通す | docs/domain-model.md の状態遷移、docs/system-design.md の生成フロー |
| [#20](https://github.com/smofktn/watchbrief/issues/20) | 実装準備・実装：外部AIとWeb検索・情報取得の方式を比較して接続する | docs/technical-direction.md のAI・情報収集、docs/product-definition.md の自動生成 |
| [#21](https://github.com/smofktn/watchbrief/issues/21) | 構築：初期EC2構成への配備・HTTPS・手動更新と復旧を検証する | docs/system-design.md の初期配置・構築順・運用設計案 |
| [#22](https://github.com/smofktn/watchbrief/issues/22) | 実装・運用：非公開ログ・監視・障害調査と停止再開を整える | docs/system-design.md のログ・監視・障害対応、docs/product-definition.md のエラー方針 |

#1は認証・公開境界、#7はJob・ログ・復旧の設計を引き続き担当する。バージョン・ORM・migration・queue・ブラウザの取得／cache設定等は上記Issueの必要な段階で決め、技術候補ごとの採用Issueは重複して作らない。

## Issue #21の初回配備範囲（合意済み）

作業は[#21の子Issue一覧](https://github.com/smofktn/watchbrief/issues/21)で追跡する。完了済みの構築も記録対象とし、実施状況・確認方法・未確認の制限は各Issueで管理する。Issueのopen/closedと実施状況を混同しない。

| 子Issue | 担当範囲 |
|---|---|
| [#148](https://github.com/smofktn/watchbrief/issues/148) | AWS作業用ログインとSSH管理接続 |
| [#149](https://github.com/smofktn/watchbrief/issues/149) | EC2・専用ネットワーク・暗号化EBS・Elastic IP |
| [#150](https://github.com/smofktn/watchbrief/issues/150) | DB用EBSのext4・UUIDマウントとOS再起動後の接続 |
| [#151](https://github.com/smofktn/watchbrief/issues/151) | PGDGのPostgreSQL本体導入と自動DB作成抑止 |
| [#152](https://github.com/smofktn/watchbrief/issues/152) | 初回DB作成と未マウント・誤マウント時の起動拒否 |
| [#153](https://github.com/smofktn/watchbrief/issues/153) | 用途別ロール・Secret・明示migration |
| [#154](https://github.com/smofktn/watchbrief/issues/154) | 成果物・非root実行・systemd・nginxの配置 |
| [#155](https://github.com/smofktn/watchbrief/issues/155) | ドメイン・DNS・HTTPS |
| [#156](https://github.com/smofktn/watchbrief/issues/156) | 初回配備の実ブラウザ受入確認 |
| [#157](https://github.com/smofktn/watchbrief/issues/157) | 手動更新・稼働版確認・切り戻し |
| [#158](https://github.com/smofktn/watchbrief/issues/158) | 再起動・停止復旧・保持EBS再接続と最小運用 |
| [#159](https://github.com/smofktn/watchbrief/issues/159) | 依存機能完成後のJob生成からReport閲覧までの全体確認 |

初回配備の受入確認と、依存機能完成後の全体確認は分ける。子Issueの起票は未合意の具体設定や外部操作の採用・実行承認を意味しない。

DBはPostgreSQL 18系をPGDGからUbuntuへ直接導入する。[導入と初回DB作成を分ける方針](system-design.md#初期ec2へのpostgresql導入issue-21合意済み)に従い、具体手順・実行結果はIssue #21へ記録する。方式の採用を導入・検証済みとは扱わない。

EC2は必要な容量・性能を満たす範囲で最小化し、検証開始は `t3a.micro`・メモリ1 GiB、OS用8 GiB＋DB用2 GiBのgp3とする。[採用した起動設定と料金](system-design.md#初期ec2の作成設定と料金issue-21合意済み)を参照する。認証・DB・OS等を含む使用量を実測し、構成変更は費用と影響を合意してから行う。初回はCollection本体の作成・編集までを含む版を使い、HTTPSのログインから保存・再表示・ログアウトを通す。[利用者向けの確認範囲](product-definition.md#ec2初回配備の確認範囲issue-21合意済み)と[統合・配備・運用の進め方](system-design.md#issue-21の初回配備の進め方合意済み)を参照する。#18の残機能、#19・#20の完成を初回の前提にせず、#21全体に残るJob生成の確認とは区別する。マージ・課金・外部公開はそれぞれ別途明示指示・合意後に実施する。

HTTPSは回線・IPを限定せず本人が利用する方針に合意した。管理SSHのIP制限は維持し、#49未実装による制限を公開判断に含める。具体構成の採用や外部公開を実行する承認とは分け、AWS接続手段・既存環境を読み取り確認してから構築対象と料金・影響を提示する。

AWSの運用者ログインはIAM Identity Centerを採用する。[現在の設計と未決定事項](system-design.md#aws運用者のログインissue-21合意済み)に従い、Identity Centerディレクトリの作業用ユーザー・グループ・初期構築用の管理者権限・認証アプリのMFAを設定する。利用者による画面操作・ログインの確認と、AWS API/CLIでの設定照合を分けてIssueへ記録する。MFAの要求・復旧、CLIのSSO一時認証、既存リソース・料金状況の読み取り確認を残す。

Terraformを使う方針に合意した後、まずコンソールで手動構築し、AWSの各部品を理解しながらTerraformへ対応づける順へ変更した。[構築順と未決定の詳細](system-design.md#構築順費用実装への引き継ぎ)に従い、コードの一括適用を先行させない。手動作成した資源を後で取り込む際は、importとplanで重複作成・置換・削除が起きないことを確認する。stateの保管・復旧等を含むIaC全体の整備は#30と分けて扱う。

## 将来の改善・移行候補

| Issue | 対象 | 状態 |
|---|---|---|
| [#23](https://github.com/smofktn/watchbrief/issues/23) | 将来移行：SecretをEC2の保護ファイルからSecrets Managerへ移す | 早期移行の意向 |
| [#24](https://github.com/smofktn/watchbrief/issues/24) | 将来移行：同居PostgreSQLを非公開RDSへ分離する | 将来の方向性に合意 |
| [#25](https://github.com/smofktn/watchbrief/issues/25) | 将来移行：SSHからSession Managerへ管理接続を切り替える | 早期移行の方向性に合意 |
| [#26](https://github.com/smofktn/watchbrief/issues/26) | 将来移行：アプリをコンテナ化しECS等の実行先へ移す | 将来の方向性に合意 |
| [#27](https://github.com/smofktn/watchbrief/issues/27) | 将来整備：DBバックアップ・復元手順と復元試験を用意する | 将来整備の方向性・本運用前に見直し |
| [#28](https://github.com/smofktn/watchbrief/issues/28) | 将来整備：Report本文を非公開Gitへ副次アーカイブする | 将来整備の方向性に合意 |
| [#29](https://github.com/smofktn/watchbrief/issues/29) | 将来改善：手動デプロイの手順確立後に配置・確認を自動化する | 候補・方式未採用 |
| [#30](https://github.com/smofktn/watchbrief/issues/30) | 技術検討：初期構成の再現手順とIaCの導入時期・方式を決める | #21では手動構築後にTerraformへ対応づける方針。実導入時期・state管理・範囲の詳細は未決定 |
| [#31](https://github.com/smofktn/watchbrief/issues/31) | 将来改善：生成Jobの自動retryと再実行ルールを設計する | MVP後の優先改善候補 |
| [#32](https://github.com/smofktn/watchbrief/issues/32) | 将来検討：メールによるパスワードリセットを提供する | 機能候補・採用未決定 |
| [#33](https://github.com/smofktn/watchbrief/issues/33) | 将来検討：時間によるセッション失効と複数端末ログアウト管理 | 機能候補・採用未決定 |
| [#34](https://github.com/smofktn/watchbrief/issues/34) | 将来検討：ホームに次回の生成予定時刻を表示する | 機能候補・採用未決定 |
| [#35](https://github.com/smofktn/watchbrief/issues/35) | 将来検討：通常の履歴・確認期間を変えないテスト生成と手動生成の要否 | 機能候補・採用未決定 |
| [#36](https://github.com/smofktn/watchbrief/issues/36) | 将来検討：AIによるReportタイトルを付ける | 機能候補・採用未決定 |
| [#37](https://github.com/smofktn/watchbrief/issues/37) | 将来検討：事実ごとの出来事日付をReportへ表示する | 機能候補・採用未決定 |
| [#38](https://github.com/smofktn/watchbrief/issues/38) | 将来検討：Reportを通常一覧から隠すアーカイブを追加する | 機能候補・採用未決定 |
| [#39](https://github.com/smofktn/watchbrief/issues/39) | 将来検討：Report内の用語まとめと利用者の手動メモ | 機能候補・採用未決定 |
| [#40](https://github.com/smofktn/watchbrief/issues/40) | 将来検討：生成Attempt履歴・失敗詳細と情報源の技術情報を画面表示する | 機能候補・採用未決定 |
| [#41](https://github.com/smofktn/watchbrief/issues/41) | 将来改善：情報源URLの正規化と同一対象内の重複検査を検討する | 問題発生時の改善候補 |
| [#42](https://github.com/smofktn/watchbrief/issues/42) | 早期改善候補：編集途中の未保存変更を破棄する前に確認する | 早期改善候補・採用時期未決定 |
| [#43](https://github.com/smofktn/watchbrief/issues/43) | 将来検討：予定とJobを比較して生成の実行漏れを画面に表示する | 必要性が生じた場合の候補 |
| [#44](https://github.com/smofktn/watchbrief/issues/44) | 将来検討：Userと生成履歴の削除・保持期間を安全に設計する | 必要性が生じた場合の候補 |
| [#45](https://github.com/smofktn/watchbrief/issues/45) | 将来検討：Reportの全文検索・高度なフィルタとコレクション横断表示 | 機能候補・優先度未決定 |
| [#46](https://github.com/smofktn/watchbrief/issues/46) | 将来検討：設定変更等を追跡する独立した監査記録 | 必要性が生じた場合の候補 |
| [#47](https://github.com/smofktn/watchbrief/issues/47) | 将来検討：Report生成完了・失敗をメールやPushで利用者へ通知する | 初期対象外・採用未決定 |
| [#48](https://github.com/smofktn/watchbrief/issues/48) | 将来検討：Report等のエクスポート・大きな添付物とS3利用の要否 | 機能・保存先候補・採用未決定 |
| [#49](https://github.com/smofktn/watchbrief/issues/49) | MVP後の改善：ログイン試行制限と認証イベント記録 | 利用者の指示により初期MVPの作り込みから延期 |
| [#50](https://github.com/smofktn/watchbrief/issues/50) | 将来対応：悪意ある外部サイトの判定と取得拒否 | 将来機能として希望あり。具体方式・サービス・費用は未決定 |

既存 #14 はインフラ移行全体の親として維持し、#24・#25・#26を具体作業の追跡先とする。Secrets Manager早期移行の意向は#23、バックアップは#27、Git本文アーカイブは#28へ分けた。独立した改善は別Issueにし、同じ文脈の用語まとめ・メモ、失敗詳細・Attempt表示、User／履歴の削除等はIssue内でそれぞれ採否を判断する。

## 出典と対応範囲

| 出典の将来項目・引き継ぎ | 追跡先 |
|---|---|
| メール再設定、時間失効・端末ログアウト | #32・#33。管理コマンドの初期運用・Cookie／CSRFは#1→#17 |
| ログイン失敗制限・認証専用イベント記録 | #49。初期MVPの必須実装から外し、認証・認可と既存のエラーログは#17・#7で維持 |
| 悪意ある外部サイトの判定・取得拒否 | #50。初期MVPで実装する内部宛て拒否のSSRF対策とは分けて将来検討 |
| 次回予定、テスト・手動生成、AIタイトル、事実日付、画面上のアーカイブ、用語・メモ | #34〜#39 |
| 自動retry、Attempt履歴・失敗技術情報、URL重複・正規化、未保存変更確認 | #31・#40〜#42 |
| Job未作成の表示、User／履歴保持・削除、検索・高度フィルタ・横断表示、監査記録、利用者通知 | #43〜#47 |
| DBバックアップ、非公開Git本文アーカイブ、export・大きな添付物等のS3候補 | #27・#28・#48 |
| Secrets Manager、RDS、Session Manager、コンテナ／ECS | #23〜#26、親#14 |
| 手動配備後の自動化、IaC導入判断 | #29・#30。最初の手動配備・再現手順は#21 |
| バージョン・配置・DB物理設計・ORM・migration・権限・管理コマンド | #17・#18・#21。必要な部分から詳細化 |
| queue・cron・timeout・heartbeat・停止検知・失敗分類・ログ／監視・retry可否 | #7→#19・#22。実際の自動retry導入は#31 |
| AI・検索・構造化出力・出典・SSRF・生成費用・外部送信条件 | #20。秘密情報・公開境界は#1を入力にする |

廃止済みのPages／VitePress・静的ファイル中心の生成、旧Basic認証、初期SQLite・初期RDS、取消Job、開始時の最新設定利用、共用親ドメイン確定等は、後の合意で更新されたため再起票しない。会員登録・ユーザー管理画面・公開Report・投資専用機能等の「対象外」としか示されていないものは、将来の採用意向と解釈しない。Raspberry Piの話は他リポジトリでの学習活用の背景であり、WatchBriefの作業Issueへ追加しない。

## 確認状況の扱い

この一覧は設計と追跡先を示し、実装・構築済みを意味しない。文書検査やレビューの実施結果は対象PRへ記録する。アプリ・AWS・移行・復旧の実動作は未確認であり、各担当Issueで検証する。

## Issue #18の最初の確認範囲（合意済み）

最初はCollection本体の新規作成を通す。入力範囲と利用者向けの振る舞いは[プロダクト仕様](product-definition.md#collection本体の新規作成issue-18の最初の範囲合意済み)、具体画面は[新規作成](画面仕様/コレクションの新規作成.md)、保存契約は[作成API](API仕様/post-api-collections.md)を参照する。結果不明時にも同じ要求・入力の再試行で重複作成しない方式に合意した。具体契約は作成APIで管理する。

最初のCollection本体作成と重複しない再試行は、子Issue [#72](https://github.com/smofktn/watchbrief/issues/72)として独立したまとまりで扱うことに合意した。ブランチはmain→#18→#72、子PRのbaseは#18とする。#18は全体の追跡先として維持し、最初の経路だけで完了扱いにしない。

利用者の依頼に基づき、次の検討対象として子Issue [#74](https://github.com/smofktn/watchbrief/issues/74)「既存Collection本体の編集・保存・再表示」を選定した。最初の正常系は、作成済みの停止中Collectionで名前・調査方針・初回確認期間を変更し、保存後の詳細・一覧・再読み込みで確認する経路とする。競合時は入力を保持して保存を止め、最新値を確認して編集し直す方針に合意した。版番号と更新要求番号で競合と同一保存操作の再試行を区別する方式にも合意し、本体編集の実装・検証を進める。具体契約は[更新API](API仕様/patch-api-collections.md)と[編集画面](画面仕様/コレクション本体の編集.md)へ記録する。現在の合意範囲は[本体編集の仕様](product-definition.md#collection本体の編集issue-74)を参照する。

その後は、配下設定の編集、有効化・削除・並べ替え、履歴・ホームの閲覧、安全なMarkdown表示を動作確認できるまとまりで進める案とする。後続工程の一括実装や、残りの子Issue・PRの分け方はまだ合意していない。

## Issue #18の次の確認範囲（範囲合意済み）

停止中Collection配下のWatchTargetの対象名・任意の補足指示の追加と編集を扱う。[合意範囲と未決定事項](product-definition.md#停止中collectionのwatchtarget追加編集issue-18範囲合意済み)を参照する。画面・API・入力範囲と子Issue #78に合意し、本体と対象の一括保存を実装する。子PRは既存方針どおり#18をbaseとする。

合意したWatchTarget一括保存は子Issue [#78](https://github.com/smofktn/watchbrief/issues/78)で実装・検証・セルフレビューする。親#18の設計commitから子#78を作り、PRのbaseは#18とする。

## 情報源追加・編集（Issue #18）

代理回答で停止中Collectionの情報源追加/編集・本体/対象との一括保存を採用した。親#18に具体契約を記録してcommit後、子Issue/ブランチで実装・隔離DB/画面検証・セルフレビューを進める。子PRのbaseは#18。今回だけで親全体の完了とはしない。

入力・保存契約は[正本](product-definition.md#停止中collectionの情報源追加編集issue-18)と[更新API](API仕様/patch-api-collections.md#情報源追加編集への拡張issue-18)を参照する。

子Issueは[#80](https://github.com/smofktn/watchbrief/issues/80)。親設計commitから子ブランチ#80を作り、子PRのbaseを#18とする。

## 停止中CollectionのSchedule追加・編集（Issue #82）

利用者から設計回答を委任された上ペインの代理判断で採用。既存編集に日本時間raw cronを追加し、本体・対象・情報源と一括保存する。詳細→追加→保存→再読込→式編集→保存/再表示を最小正常系とし、全体版・旧要求互換・原子性・入力保持・認証消去を維持する。契約は[更新API](API仕様/patch-api-collections.md#schedule追加編集)、操作は[編集画面](画面仕様/コレクション本体の編集.md#schedule追加編集issue-82)。

Schedule削除/Collection状態は[更新API](API仕様/patch-api-collections.md)、Collection削除は[削除API](API仕様/delete-api-collections.md)で扱う。次回予定表示は#34、生成/実行は#19、AI/外部取得は#20。この個別範囲だけで#18全体の完了とはしない。通常DB/本番/EC2への版13適用と配備は別途扱う。

## 保存済みReportの安全なMarkdown表示

利用者がこの既存ペインだけへ実装・検証・セルフレビュー/修正・親#18向けPR提出までを明示依頼。上ペインの設計代理判断に基づき、所有Report深いURL→ログイン復帰→見出し/段落/強調/リスト/コード/出典リンク→再読込→logoutを通す。本格一覧/home・生成/外部取得・Collection有効化は別作業。#18全体は未完了。

具体的な表示契約は[画面仕様](画面仕様/保存済みReportの取得.md#安全なmarkdown表示)を参照する。

この表示作業は子Issue [#84](https://github.com/smofktn/watchbrief/issues/84)。親の設計commit起点の子ブランチで実装し、PR base=#18とする。

## 保存済み成功Report一覧の追加取得

利用者の継続委任と上ペインの代理判断で、成功Report一覧の30件ずつcursor追加取得を小さな子作業とする。35件→30件→残り5件/終了→安全な詳細→一覧/再読込→logoutを先に通し、境界/精度/失敗復旧/認証を隔離検証する。子PR base=#18、担当ペインはマージ/Issue状態変更をせず監督レビューへ提出する。#18全体は未完了。

具体契約は[取得API](API仕様/get-api-reports.md#30件ずつのcursor追加取得)を参照する。

追加取得の子Issueは[#86](https://github.com/smofktn/watchbrief/issues/86)。親の設計commitを起点に子ブランチで実装し、監督レビュー用PRを#18へ提出する。

## 日付別の保存済み予定・結果一覧（Issue #88）

利用者の直接了承に基づく[#18の採用記録](https://github.com/smofktn/watchbrief/issues/18#issuecomment-7208655478)を正本へ反映し、親設計commitから子#88を作る。既存レポート→日付別30件→続き→成功詳細→更新/再読込→logoutを先に通し、混合4状態・境界/精度/JST・所有者/削除済みCollection・障害保持/復旧・認証/遅延破棄を使い捨てCompose/Chromiumで検証する。

唯一の実装担当がセルフレビュー/修正後にbase=#18の子PRを提出し、窓口が独立レビューと親への統合を担当する。実装担当はマージ/Issue状態変更をしない。親#18全体は未完了。通常DB/AWS/元AWSフォルダーの変更は対象外。具体契約は[API](API仕様/get-api-generation-jobs.md)と[画面](画面仕様/日付別の予定・結果一覧.md)。

## Collection別の保存済み予定・結果一覧（Issue #90）

既存のCollection別履歴仕様を `/reports/collections` の選択と `/reports/collections/{ULID}` の履歴閲覧へつなぐ。本人の現在Collectionだけを選び、選択Collectionの保存済みJobを30件ずつ新しい順に取得する。成功だけ既存詳細へ移動する。API/画面/認可/cursor/削除競合の具体契約は[API](API仕様/get-api-collection-generation-jobs.md)・[画面](画面仕様/Collection別の予定・結果一覧.md)・関連設計を参照する。

親#18へ設計commitを反映した後、そのcommitを起点に子#90を作り、PR baseを#18とする。Collection候補→履歴→成功詳細→戻る/再読込→logoutを最小正常系として、隔離DB/架空データ/Chromiumで境界・認可・削除・切替競合・失敗保持を検証する。home、生成・外部取得、Collection編集/有効化/削除/並べ替えは範囲外。窓口が独立レビュー・親への統合を行い、実装担当はmerge・Issue状態変更を行わない。親#18全体は未完了。

## ホームの最新保存済みReport（Issue #92）

親#18の設計commitを反映後、そのcommitから子#92を作り、PR baseを#18とする。ホームに本人の現在Collectionを既存順で表示し、最新保存済み成功Reportがある場合だけ既存詳細へリンクする。ホームからReport詳細→再読込/手動更新→logoutを最小正常系とし、所有者・空/未生成・最新選択・改名/削除・失敗復旧・認証/遅延破棄を隔離環境で検証する。

当日予定状態・Collection順序も現在のHome契約で扱い、Collection状態/削除は各更新/削除契約へ分ける。次回予定は#34とし、生成/外部アクセス/過去Job復元は行わない。親#18全体の受入範囲は[横断確認](collection-workflow-verification.md)で照合する。契約は[API](API仕様/get-api-home.md)・[画面](画面仕様/ホーム.md)と関連設計を参照する。

## ホームの本日予定状態（Issue #94）

現在CollectionごとにJST本日の保存済みGenerationJobを4状態別に数え、ホームの最新Report導線へ補助表示する。Jobが0件なら状態欄を出さず、既存のReportなし表示は独立して維持する。時刻境界・JSON・表示細部は正本と[API](API仕様/get-api-home.md)・[画面](画面仕様/ホーム.md)に従う。

並べ替え・Collection削除/有効化、次回予定#34、生成・外部取得・cronからの過去Job復元は対象外。実装は親#18の子Issue/PRとして扱い、親全体を完了扱いにしない。

## ホームからのCollection表示順変更（Issue #96）

ホームで現在の本人Collectionを一括並べ替えし、成功後にホーム・既存設定一覧・再読込へ反映する。保存要求は完全な現在順/versionを前提条件にし、owner lock namespace 18と同一transaction内の要求digest/replay・一括更新で競合、応答喪失、部分保存を扱う。表示順一意制約なし、同値時ID順、既存versionと要求互換を維持する。API・画面の詳細契約は[get API](API仕様/get-api-home.md)、[順序更新API](API仕様/put-api-collection-order.md)、[ホーム](画面仕様/ホーム.md)を参照する。

ON/OFF、最新Report導線、本日状態、既存一覧/詳細、作成/編集と認証epochの消去を保つ。Collection削除機能は現行にないため追加せず、将来実装時はowner lockを共有する。#18は未完了。

## 停止中CollectionのWatchTarget並べ替え（Issue #100）

利用者の継続サイクル委任に基づき、窓口が既存正本の未完了範囲から選定した1件。親#18を最新mainへ同期した後、親設計commitから子#100を分岐し、設計セルフレビュー→実装/隔離検証→実装・試験セルフレビュー/修正→必要な再検証→Issue全体セルフレビュー→base=#18の子PRへ進める。窓口が独立レビューと子PR統合を担当し、その後の親→main PR作成と最新head CI成功後の統合も、今回利用者から明示された継続委任の範囲内で窓口が担当する。これは他の将来作業を無条件に許可する記録ではなく、実装担当はmergeもIssue状態変更もしない。

停止中Collectionの既存編集で保存済み/新規WatchTargetを上下移動し、本体と配下変更を最後に一括保存する。小文字UUID v4 client keyと完全target_order、同じ順序の疎/同値値維持、既存PATCH digest/replay、本人lock namespace 18、Collection全体version、列単位DB権限を同期する。新しい登録総数上限、対象削除/ON-OFF/有効化、生成・外部取得は追加しない。詳細は[正本](product-definition.md#停止中collectionのwatchtarget並べ替えissue-100)、[更新API](API仕様/patch-api-collections.md#watchtarget並べ替えへの拡張issue-100)、[画面](画面仕様/コレクション本体の編集.md#watchtarget並べ替えissue-100)と関連設計を参照する。

最初に隔離DBとChromiumで、既存複数対象と新規1対象を混ぜて上下移動し、編集内容も一緒に保存、詳細・設定一覧・再読込で同じ順序を確認する。失敗時は全体rollbackと入力保持を確かめ、通常DB・AWS・元AWSフォルダーには触れない。

## 保存済みInformationSourceの削除（Issue #106）

利用者の継続サイクル委任のもと窓口が正本の未完了範囲から選定した1件。親#18を最新mainへ同期後、親設計commitから子#106を分岐し、設計self-review→実装/隔離DB・Chromium試験→両self-review/修正と必要再試験→Issue全体self-review→base=#18の子PRへ進める。窓口が独立レビューと親/毎Issue main統合を担当し、実装担当はmerge/Issue状態変更をしない。この委任は本Issueのみで、未合意機能を無条件に承認しない。

保存済みsource削除を既存PATCHへ任意 `delete_source_ids` として加え、空/省略は維持、sources追加/編集/削除合計20変更行・既存1MiB制限、旧digest/replay、owner lock/version、原子性を維持する。migration17はInformationSource DELETEだけを許可する。最後の1件も削除可能だがWatchTargetは残す。Job/Attempt/Report/input_snapshotと履歴source_id/本文は不変。削除確認dialog、即時DELETE API、Collection/WatchTarget/Schedule削除、Collection有効化、生成/外部取得は含めない。詳細は[正本](product-definition.md#情報源)、[更新API](API仕様/patch-api-collections.md#情報源削除への拡張issue-106)、[編集画面](画面仕様/コレクション本体の編集.md#保存済み情報源削除issue-106)と関連設計を参照する。

## 停止中CollectionのWatchTarget ON/OFF（Issue #103）

継続サイクル委任のもと窓口が既存正本の未完了範囲から選定した1件。親#18を最新mainへ同期し、親設計commitから子#103を分岐する。設計セルフレビュー→実装/隔離DB・Chromium試験→実装/試験セルフレビューと修正→必要再試験→Issue全体セルフレビュー→base=#18の子PRへ進める。窓口が子PRの親統合と親からmain向けPR/最新CI後の統合を担当し、実装担当はmerge/Issue状態変更をしない。これは本件の継続委任であり、未合意の新機能を自動採用する記録ではない。

停止中Collectionの既存対象のON/OFFだけを既存PATCHの一括保存へ加える。省略時の状態保持、新規対象はON、既存順/lock/version/旧digest-replay/原子性を維持し、migration16でenabled列だけをUPDATE許可する。全OFFの停止中Collectionを許可するがCollection有効化要件は変えず、生成/削除は追加しない。ON/OFFだけではInformationSourceを変更せず、同じ要求で明示された情報源編集は既存契約どおり保存する。履歴は不変。migration14/15/16のUp/Down確認は固定latest番号に依存せず、各対象版の試験後に検出済み最新migrationへ戻す。[正本](product-definition.md#停止中collection内watchtargetのonoff-issue-103)、[API](API仕様/patch-api-collections.md#watchtargetの有効状態変更issue-103)、[画面](画面仕様/コレクション本体の編集.md#watchtargetの有効状態issue-103)を参照する。

## 停止中CollectionのSchedule削除（Issue #109）

継続委任に従い正本の未完了範囲から選ぶ小作業。親#18へ必要設計を記録し子#109へ分け、設計レビュー→最小正常系→実装/試験レビューと修正・再試験→Issue全体レビュー→子PRの親統合→main向けPRの最新head CI成功後の統合を行う。唯一の編集者として1件ずつ進め、Issue状態変更・元AWSフォルダー編集・AWS/通常DB操作・新agent/pane/worktree追加は行わない。

既存詳細の削除予定→全体保存→再表示を通し、最小DELETE権限Down/Up、所属/認証/CSRF、旧要求非復活、停止/version/lock/原子性・並列再送/競合/rollback、画面取消/失敗保持/再試行/最新値置換/認証消去、全履歴/秘密/通常DB状態不変とcleanupを隔離DB/Chromiumで確認する。Collection/Target削除、有効化・生成/外部取得は含めない。詳細は[正本](product-definition.md#停止中collectionのschedule削除issue-109)・[API](API仕様/patch-api-collections.md#schedule削除への拡張issue-109)・[画面](画面仕様/コレクション本体の編集.md#保存済みschedule削除issue-109)へ集約する。

## 停止中CollectionのWatchTarget削除（Issue #112）

継続委任に従い正本の未完了範囲から選ぶ1件。親設計commit→子#112で最小正常系→設計/実装/試験/Issue全体のセルフレビューと修正・必要再試験→子PRの親統合→main向けPRの最新head CI成功後の統合を行う。唯一の編集者として進め、Issue状態変更・元AWSフォルダー編集・AWS/通常DB操作・新agent/pane/worktree追加は禁止。

対象削除予定→全体保存→再表示を先に通し、配下CASCADEと全履歴保持・最小権限Down/Up、旧要求非復活、所属/認証/CSRF、並べ替え/同時source変更/上限/原子性・並列再送/競合/rollback、取消/最新値再編集/認証消去・秘密/通常DB状態不変とcleanupを隔離DB/Chromiumで確認する。Collection有効化/削除・生成/外部取得は別作業。[正本](product-definition.md#停止中collectionのwatchtarget削除issue-112)・[API](API仕様/patch-api-collections.md#watchtarget削除への拡張issue-112)・[画面](画面仕様/コレクション本体の編集.md#保存済みwatchtarget削除issue-112)を参照する。

## CollectionのON/OFF保存（Issue #115）

継続委任の採用済み残作業から選ぶ1件。親設計commitから子#115を分岐し、設計/実装/試験/Issue全体をセルフレビューして修正と必要再試験を行い、子PR→親→main向けPRを最新head CI成功後に統合する。唯一の編集者として1件ずつ進め、Issue状態変更・元AWSフォルダー編集・AWS/通常DB操作・新agent/pane/worktree追加は禁止。

不足条件/ON切替無効→OFF中の設定+ON保存→詳細/一覧/再読込・ホームの版反映/最新Report維持→ON中の状態専用OFF保存→設定再編集を通す。最小列権限Down/Up、旧要求互換/状態再送、認証/CSRF/所有者/版・ON条件/原子性、設定/順序との競合・並列再送/rollback、結果不明/下書き保持/最新値再編集/認証消去と遅延破棄、Job非作成・全履歴/前回成功時刻/秘密/通常DB状態不変・cleanupを隔離DB/Chromiumで確認する。Collection削除・Scheduler/Worker/次回計算/外部取得は別作業。[正本](product-definition.md#collectionのonoff保存issue-115)・[API](API仕様/patch-api-collections.md#collection状態への拡張issue-115)・[画面](画面仕様/コレクション本体の編集.md#collectionのonoff保存issue-115)を参照する。

## Collection削除（Issue #118）

採用済み残作業として確認付きCollection削除を1件選定。設計セルフレビュー後、子ブランチで実装/試験/セルフレビューを行い、子PRの親統合→最新head CI成功後のmain統合を順に進める。Issue状態変更・AWS/通常DB操作・新agent/pane/worktreeは行わない。[契約](API仕様/delete-api-collections.md)。

## 設定と履歴の横断受入確認（Issue #121）

Collection削除の統合後、#18の合意済み範囲を要件/担当契約/実装/既存隔離modeの対応表で照合する。[確認計画](collection-workflow-verification.md)に従い、既存機能を逐次検証して残作業と未確認を整理する。新機能や生成基盤の未決方式を採用せず、結果はIssue/PRへ記録して子/親/mainの統合順と最新head CI確認を守る。Issue状態変更・AWS/通常DB操作・新agent/pane/worktreeは行わない。

## PostgreSQL待機キューと実行開始（Issue #19・#124）

#19の最初の小Issueを#124の[Job実行開始基盤](generation-queue.md)に絞る。親への設計commit/push→子分岐→設計/実装/試験セルフレビューと修正→子PR/親統合→最新head CI成功後main統合を順に行う。Worker本体・Scheduler・停止監視は次の小Issueで接続し、#19全体未完了を維持する。Issue状態/AWS/通常DB/元AWSフォルダー/new agent/pane/worktreeは変更しない。

## 生成入力builder（Issue #127）

#124の次は、正本で合意済みの生成入力をJSONへ固定する[内部builder](generation-queue.md#生成入力の構築issue-127)に絞る。親#19への設計commit/pushを起点に子分岐し、正常系・不正/境界・不変性を単体/raceで確認する。DB保存/cron/実Worker/Report保存は後続で、#19全体は未完了。単独担当による別パスのセルフレビューと別人独立レビューを区別する。

## 予定Jobの原子的保存（Issue #130）

#127のbuilderを[予定Jobの原子的保存](generation-enqueue.md)へ接続する。新規保存の設定整合性と同予定の再照合を扱い、専用DBで並列/設定変更・削除競合/rollback/commit応答喪失と最小権限を検証する。子PR→親#19→main向けPRの最新head CI成功後統合を行い、cron起動/実生成と#19全体完了は含めない。

## 5欄cron式と候補時刻の照合（Issue #133）

既存のraw cron契約に従う純粋domain照合を小Issueとして分ける。Asia/Tokyoの暦要素、Vixieの日/曜日規則、日曜0/7を既存共通fixtureと境界試験で確認する。Schedulerの時刻探索・tick/遅延方針・並列排他・Job保存の接続は未決定のまま後続に残し、今回採用しない。

## 指定候補分のSchedule評価とJob保存（Issue #136）

呼出元から渡したUTC分境界1点で現在のON Scheduleを評価し、一致したCollectionだけ既存のsnapshot/Job同一transaction保存へ渡す。同じ候補分の並列/再送と設定競合で重複・古いsnapshotを作らないことを隔離DBで確認する。定期起動・遅延候補の選択・停止中の過去分復元・複数Scheduler全体排他・Worker/Report保存は未決/後続のまま扱う。

## 検証済み生成結果の原子的な保存（Issue #139）

既存Claimが開始したrunning Attemptへ、Worker側で検証・Markdown組立済みの合成結果を渡す。Report一式とAttempt/Jobの成功を同一transactionで保存し、失敗時は全rollback後に`persistence_error`を別transactionで確定する。実Worker/provider/取得・検証・Markdown builder、heartbeat/timeout/停止監視は含めず、最小権限とcommit再送/競合を隔離DBで確認する。

## GenerationAttempt heartbeatの単発更新基盤（Issue #142）

Claim済み`running` AttemptのheartbeatをWorkerの実接続から単発更新する。時刻は単調に保ち、同一要求の再送とcommit応答不明を再試行可能にする。既存grantを再利用し、DB状態と既存Report/APIを確認する。呼出周期、timeout、停止監視・失敗確定、常駐Workerは対象外として未決のまま残す。

## Report保存前の既知失敗保存（Issue #145）

既に判明したWorker失敗3分類を[内部保存基盤](generation-failure.md)からJob/Attemptへ原子的に保存する。判定方式やtimeout/停止監視を決めず、既存成功保存・heartbeatとの排他と再送を専用DBで確認する。子PR→親#19→最新head CI後main統合を行い、通常DB/AWS・Issue状態は変更しない。
