"""Operational CLI:  python -m app.cli <command>
  seed                              create default settings, products and the bootstrap admin
  import-legacy --sales F --expenses F [--commit]   load the pre-template August workbooks through the normal review pipeline
"""
import argparse
import sys

from .db import Base, SessionLocal, engine
from .ingest.legacy import parse_legacy_expenses, parse_legacy_sales
from .ingest.pipeline import commit_file, process_file, register_upload
from .logging_setup import setup_logging
from .seed import seed


def main(argv=None):
    ap = argparse.ArgumentParser(prog="app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed")
    sub.add_parser("create-tables")
    lg = sub.add_parser("import-legacy")
    lg.add_argument("--sales")
    lg.add_argument("--expenses")
    lg.add_argument("--commit", action="store_true", help="also commit accepted rows (warnings still need --include-warnings)")
    lg.add_argument("--include-warnings", action="store_true")
    a = ap.parse_args(argv)
    setup_logging("INFO")
    if a.cmd == "create-tables":
        Base.metadata.create_all(engine)
        return 0
    with SessionLocal() as db:
        if a.cmd == "seed":
            seed(db)
            print("seeded")
            return 0
        seed(db)
        batch_id = None
        for path, ds, parser in ((a.sales, "sales", parse_legacy_sales), (a.expenses, "expenses", parse_legacy_expenses)):
            if not path:
                continue
            f = register_upload(db, open(path, "rb").read(), path.split("/")[-1], ds, batch_id, "Legacy import", None, legacy=True)
            batch_id = f.batch_id
            f = process_file(db, f.id, parsed=parser(path))
            print(f"[{ds}] file #{f.id} status={f.status} counts={f.counts}")
            if a.commit and f.status == "validated":
                f = commit_file(db, f.id, None, include_warnings=a.include_warnings, note="legacy import")
                print(f"[{ds}] committed: {f.counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
