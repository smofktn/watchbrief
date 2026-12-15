# EC2-only operator entry point. No default persistent writes or automatic DB initialization.
.DEFAULT_GOAL := help
.PHONY: help db-secrets-check db-secrets-prepare db-bundle-install db-roles-provision db-roles-check db-goose-install db-migration-status db-migration-version db-migrate

help:
	@printf '%s\n' \
	  'EC2 DB operations — sudo make -f /usr/local/libexec/watchbrief/db-operations.mk TARGET' \
	  '  db-secrets-check     Read-only validation; never prints values' \
	  '  db-secrets-prepare   Explicit first preparation; never replaces existing values' \
	  '  db-bundle-install BUNDLE=/tmp/...  Verify/install fixed public SQL only' \
	  '  db-roles-provision   One transaction; create app roles/schema and test TCP passwords' \
	  '  db-roles-check       Verify roles with rollback-only permission probes' \
	  '  db-goose-install GOOSE=/tmp/...  Verify/install pinned Goose only' \
	  '  db-migration-status  Read migration status without creating a ledger' \
	  '  db-migration-version Read current migration version' \
	  '  db-migrate           Explicitly apply pinned forward migrations 1-25'

db-secrets-check:
	/usr/bin/python3 /usr/local/libexec/watchbrief/ec2-db-secrets.py check

db-secrets-prepare:
	/usr/bin/python3 /usr/local/libexec/watchbrief/ec2-db-secrets.py prepare

db-bundle-install:
	@test -n "$(BUNDLE)" || { printf '%s\n' 'BUNDLE must name the staged public archive' >&2; exit 2; }
	/usr/bin/python3 /usr/local/libexec/watchbrief/install-ec2-db-bundle.py "$(BUNDLE)"

db-roles-provision:
	/usr/bin/python3 /usr/local/libexec/watchbrief/ec2-db-provision-roles.py provision

db-roles-check:
	/usr/bin/python3 /usr/local/libexec/watchbrief/ec2-db-provision-roles.py check

db-goose-install:
	@test -n "$(GOOSE)" || { printf '%s\n' 'GOOSE must name the staged pinned binary' >&2; exit 2; }
	/usr/bin/python3 /usr/local/libexec/watchbrief/install-ec2-goose.py "$(GOOSE)"

db-migration-status:
	/usr/bin/python3 /usr/local/libexec/watchbrief/ec2-db-migrate.py status

db-migration-version:
	/usr/bin/python3 /usr/local/libexec/watchbrief/ec2-db-migrate.py version

db-migrate:
	/usr/bin/python3 /usr/local/libexec/watchbrief/ec2-db-migrate.py up
