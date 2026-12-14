# EC2-only operator entry point. No default writes or automatic DB initialization.
.DEFAULT_GOAL := help
.PHONY: help db-secrets-check db-secrets-prepare db-bundle-install db-roles-provision db-roles-check

help:
	@printf '%s\n' \
	  'EC2 DB operations — sudo make -f /usr/local/libexec/watchbrief/db-operations.mk TARGET' \
	  '  db-secrets-check     Read-only validation; never prints values' \
	  '  db-secrets-prepare   Explicit first preparation; never replaces existing values' \
	  '  db-bundle-install BUNDLE=/tmp/...  Verify/install fixed public SQL only' \
	  '  db-roles-provision   One transaction; create app roles/schema and test TCP passwords' \
	  '  db-roles-check       Read-only check after provisioning'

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
