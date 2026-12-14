# EC2-only operator entry point. No default writes or automatic DB initialization.
.DEFAULT_GOAL := help
.PHONY: help db-secrets-check db-secrets-prepare

help:
	@printf '%s\n' \
	  'EC2 DB operations — sudo make -f /usr/local/libexec/watchbrief/db-operations.mk TARGET' \
	  '  db-secrets-check     Read-only validation; never prints values' \
	  '  db-secrets-prepare   Explicit first preparation; never replaces existing values'

db-secrets-check:
	/usr/bin/python3 /usr/local/libexec/watchbrief/ec2-db-secrets.py check

db-secrets-prepare:
	/usr/bin/python3 /usr/local/libexec/watchbrief/ec2-db-secrets.py prepare
