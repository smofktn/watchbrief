include make/common.mk

# Pass the Make executable without marking dev as a recursive recipe: make -n
# must print the supervisor command rather than execute it.
export WATCHBRIEF_DEV_MAKE := $(MAKE)

FRONTEND_COMMANDS := frontend-install frontend-dev frontend-build frontend-typecheck frontend-preview frontend-audit frontend-test frontend-coverage frontend-test-legacy
BACKEND_COMMANDS := backend-deps backend-dev backend-build backend-fmt backend-test backend-coverage backend-test-db backend-benchmark-password backend-check-input
BACKEND_DIRECT := verify-generation-enqueue db-provision-generation-scheduler verify-generation-queue db-provision-generation-worker verify-home verify-daily-jobs verify-collection-jobs verify-report-pages seed-report-pages verify-report-markdown seed-markdown-reports verify-collection-schedules verify-collection-sources verify-collection-source-delete verify-schedule-delete verify-watch-target-delete verify-collection-delete verify-collection-state verify-collection-targets verify-watch-target-order verify-watch-target-toggle verify-collection-update verify-collection-creation verify-issue17 password-reset verify-password-reset db-provision-password-resetter user-create verify-user-create verify-login-api verify-logout-api seed-collections verify-collections-api seed-reports verify-reports-api tools-install goose-install sqlc-install sqlc-generate sqlc-vet goose-validate db-prepare db-up db-stop db-status db-bootstrap db-migrate db-migration-status db-version db-verify

.PHONY: help dev verify-dev runtime-install runtime-versions build test check coverage $(FRONTEND_COMMANDS) $(BACKEND_COMMANDS) $(BACKEND_DIRECT)

BACKEND_EC2 := test-ec2-db-secrets stage-ec2-db-secrets test-ec2-db-bundle prepare-ec2-db-bundle test-ec2-db-bundle-install test-ec2-db-roles test-ec2-db-migrate test-ec2-goose-install
.PHONY: $(BACKEND_EC2)
$(BACKEND_EC2):
	+@$(MAKE) --no-print-directory -C backend $@

help:
	@printf '%s\n' \
	  'WatchBrief — ルートからの操作' \
	  '  make test-ec2-db-secrets             EC2用秘密ファイル準備を隔離試験' \
	  '  make stage-ec2-db-secrets            公開コード・固定SQL・GooseをSSHで仮配置（適用しない）' \
	  '  make prepare-ec2-db-bundle          固定commitの公開DB SQLだけを梱包（転送しない）' \
	  '  make test-ec2-db-bundle             DB成果物の境界・保持を隔離試験' \
	  '  make test-ec2-db-bundle-install      固定DB SQLの安全な配置試験' \
	  '  make test-ec2-db-roles               SCRAM/権限準備を隔離試験' \
	  '  make test-ec2-db-migrate              固定migration入口を隔離試験' \
	  '  make test-ec2-goose-install           Goose配置を隔離試験' \
	  '  make dev                           DB・API・画面をまとめて起動（Ctrl+CでAPI・画面終了）' \
	  '  make verify-dev                    一括起動の順序・中断・異常終了・多重起動を検証' \
	  '  make frontend-dev / backend-dev     画面・APIを別端末で起動' \
	  '  make frontend-install              Frontend依存を導入' \
	  '  make backend-deps                  Go依存を取得' \
	  '  make build / test / check           両方のビルド / 両方の試験 / 試験と型検査' \
	  '  make verify-daily-jobs            使い捨てDB/Chromiumで日付別予定・結果を検証' \
	  '  make verify-home                   使い捨てDB/Chromiumでホーム順序・本日件数・再送/競合を検証' \
	  '  make verify-collection-jobs        使い捨てDB/ChromiumでCollection別予定・結果を検証' \
	  '  make verify-report-pages          使い捨てDB/ChromiumでReportの追加取得を検証' \
	  '  make seed-report-pages LOGIN_ID=fictional_user  別履歴へ架空35件を追加' \
	  '  make verify-report-markdown       使い捨てDB/Chromiumで安全なMarkdown表示・無通信を検証' \
	  '  make seed-markdown-reports LOGIN_ID=fictional_user  別履歴へ架空Markdownを追加' \
	  '  make verify-collection-schedules  使い捨てDBでSchedule追加・編集・一括保存と画面を検証' \
	  '  make verify-collection-sources   使い捨てDBで情報源の一括保存と画面を検証' \
	  '  make verify-collection-source-delete  使い捨てDB/Chromiumで情報源削除・履歴保持・再送を検証' \
	  '  make verify-schedule-delete   使い捨てDB/ChromiumでSchedule削除・履歴保持・再送を検証' \
	  '  make verify-watch-target-delete  使い捨てDB/Chromiumで対象削除/CASCADE・順序・履歴保持を検証' \
	  '  make verify-collection-delete  使い捨てDB/ChromiumでCollection削除・Job排他・履歴保持を検証' \
	  '  make verify-generation-enqueue  使い捨てDBで予定Jobの原子的保存・競合を検証' \
	  '  make db-provision-generation-scheduler  管理用の明示Scheduler NOLOGINロール準備' \
	  '  make verify-generation-queue  使い捨てDBで実行開始・並列/再送/権限を検証' \
	  '  make db-provision-generation-worker  管理用の明示Worker NOLOGINロール準備' \
	  '  make verify-collection-state   使い捨てDB/ChromiumでCollection ON/OFF・条件・再送/競合を検証' \
	  '  make verify-collection-targets   使い捨てDBで本体・対象の一括保存と画面を検証' \
	  '  make verify-watch-target-order    使い捨てDB/ChromiumでWatchTargetの一括並べ替えと互換性を検証' \
	  '  make verify-watch-target-toggle   使い捨てDB/ChromiumでWatchTargetのON/OFF一括保存と互換性を検証' \
	  '  make verify-collection-update    使い捨てDBで本体編集・競合・再試行・画面を検証' \
	  '  make verify-collection-creation  使い捨てDBでCollection新規保存と再試行を検証' \
	  '  make verify-issue17                使い捨てDBで新規構築・障害復旧・画面を検証' \
	  '  make password-reset LOGIN_ID=fictional_user  非表示入力で再設定・全セッション失効' \
	  '  make db-provision-password-resetter / verify-password-reset' \
	  '  make user-create LOGIN_ID=fictional_user  非表示入力でUser追加' \
	  '  make db-prepare / db-up / db-status / db-stop  DB準備・起動・確認・停止' \
	  '  make db-bootstrap                  ロール初期設定（初回のみ）' \
	  '  make db-migrate / db-migration-status / db-version' \
	  '  make tools-install / sqlc-generate / sqlc-vet / goose-validate' \
	  '  make backend-test-db / db-verify    DB接続・制約・権限の試験' \
	  '  make verify-user-create             PTY試験（検証User1件を保持）' \
	  '  make verify-login-api               DBログイン試験（検証セッション2件を保持）' \
	  '  make verify-logout-api              DBログアウト・旧トークン拒否・障害再試行の試験' \
	  '  make seed-reports LOGIN_ID=fictional_user / verify-reports-api' \
	  '  make seed-collections LOGIN_ID=fictional_user / verify-collections-api' \
	  '  make backend-benchmark-password / backend-check-input' \
	  '  make backend-fmt                    現在のGoコードを整形' \
	  '  make frontend-typecheck / frontend-preview / frontend-audit' \
	  '  make frontend-test                  Vue画面・認証・取得・ルートの試験' \
	  '  make coverage / backend-coverage    両側 / Backendのcoverage（実DB試験は別）' \
	  '  make frontend-coverage             現用Vue/TS全体のV8 coverage' \
	  '  make frontend-test-legacy           旧案の通信試験（参考）' \
	  '  make runtime-install / runtime-versions  asdf版の導入・確認' \
	  'Frontend・Backend側は make -C frontend help / make -C backend help で確認できます。'

$(FRONTEND_COMMANDS): frontend-%:
	+@$(MAKE) --no-print-directory -C frontend $*

$(BACKEND_COMMANDS): backend-%:
	+@$(MAKE) --no-print-directory -C backend $*

# DB recipes live in backend/Makefile as well.
$(BACKEND_DIRECT):
	+@$(MAKE) --no-print-directory -C backend $@

dev:
	@$(PYTHON) scripts/dev.py

verify-dev:
	@$(PYTHON) scripts/verify-dev.py

runtime-install:
	asdf install

runtime-versions:
	asdf current

build: frontend-build backend-build

test: backend-test frontend-test

check: test-ec2-db-secrets test-ec2-db-bundle test-ec2-db-bundle-install test-ec2-db-roles test-ec2-db-migrate test-ec2-goose-install verify-dev backend-test frontend-typecheck frontend-test
	git diff --check

coverage: backend-coverage frontend-coverage
