"""Command line: python -m dms.cli ingest data/samples | search "Johor Bahru" | list"""

from __future__ import annotations

import argparse

from dms.ner import LABELS
from dms.pipeline import DMS, DEFAULT_DB


def main() -> None:
    parser = argparse.ArgumentParser(prog="dms")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("ingest", help="add a file or every supported file in a folder")
    ingest.add_argument("path")
    search = sub.add_parser("search", help="search documents by entity")
    search.add_argument("query")
    search.add_argument("--label", choices=sorted(LABELS))
    sub.add_parser("list", help="list documents and their entities")
    args = parser.parse_args()

    dms = DMS(args.db)
    if args.command == "ingest":
        from pathlib import Path

        path = Path(args.path)
        ids = dms.ingest_folder(path) if path.is_dir() else [dms.ingest(path)]
        print(f"Ingested {len(ids)} document(s).")
    elif args.command == "search":
        result = dms.search(args.query, args.label)
        print(result.message)
        for hit in result.hits:
            found = ", ".join(f"{e.text} [{e.label}]" for e in hit.matched)
            print(f"  #{hit.doc_id} {hit.filename}: {found}")
    else:
        for doc in dms.store.documents():
            print(f"#{doc['id']} {doc['filename']}")
            for e in dms.store.entities(doc["id"]):
                print(f"    {e.label:<10} {e.text}  ({e.source})")


if __name__ == "__main__":
    main()
