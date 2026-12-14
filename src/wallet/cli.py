"""Operational commands:  python -m wallet.cli <command>"""

import argparse
import json
import sys

from wallet.db.session import get_session_factory
from wallet.services import auth_service, idempotency, reconciliation
from wallet.services.uow import run_use_case


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wallet.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    admin = sub.add_parser("create-admin", help="create an admin user")
    admin.add_argument("email")
    admin.add_argument("password")
    sub.add_parser("purge-idempotency", help="delete expired idempotency keys (run from cron)")
    sub.add_parser("reconcile", help="verify ledger invariants; exit 1 on any violation")
    args = parser.parse_args(argv)
    factory = get_session_factory()

    if args.command == "create-admin":
        user = auth_service.create_user(factory, args.email, args.password, role="admin")
        print(f"created admin {user.email} ({user.id})")
    elif args.command == "purge-idempotency":
        print(f"deleted {run_use_case(factory, idempotency.purge_expired)} expired keys")
    else:
        report = reconciliation.reconcile(factory)
        print(json.dumps(report.as_dict(), indent=2))
        return 0 if report.ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
