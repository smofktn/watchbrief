#!/usr/bin/env python3
"""Explicit administrator step: add only the NOLOGIN scheduler role."""
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parent.parent


def main():
    helper = runpy.run_path(str(ROOT / 'scripts/bootstrap-postgres-roles.py'))
    sql = (ROOT / 'backend/db/provision-generation-scheduler.sql').read_text()
    helper['psql'](['--single-transaction', '-q', '-c', sql], '')
    print('Scheduler NOLOGIN role prepared; apply migrations explicitly.')


if __name__ == '__main__':
    main()
