"""Command line: paper-meta extract, paper-meta score."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from paper_meta import __version__
from paper_meta.extract import FIELDS, empty_record, extract
from paper_meta.fill import fill
from paper_meta.pages import PageError, RunError, check, load, make_client, save, scrape, target_url, unwrap
from paper_meta.score import ref_key, score, table


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # the records are JSON, whatever the console uses
    ap = argparse.ArgumentParser(prog="paper-meta", description="Research paper pages to metadata records.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="command", required=True)

    ex = sub.add_parser("extract", help="write one record per paper")
    ex.add_argument("refs", nargs="*", metavar="REF", help="DOI, arXiv id or URL")
    ex.add_argument("-f", "--file", type=Path, help="text file with one REF per line")
    ex.add_argument("--fill", action="store_true",
                    help="also ask for the JSON format and use it for missing fields (5 credits a page, not 1)")
    ex.add_argument("--save-pages", type=Path, metavar="DIR", help="keep the scraped pages for later runs")
    ex.add_argument("--pages", type=Path, metavar="DIR", help="read saved pages, no key or credits needed")
    ex.add_argument("--out", type=Path, help="JSON file to write (default: stdout)")

    sc = sub.add_parser("score", help="compare records with checked values")
    sc.add_argument("records", type=Path)
    sc.add_argument("truth", type=Path)

    args = ap.parse_args(argv)
    try:
        return _extract(args) if args.command == "extract" else _score(args)
    except (RunError, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


def _extract(args) -> int:
    if args.out and not args.out.parent.is_dir():
        raise RunError(f"no such folder: {args.out.parent}")
    if args.out and args.out.is_dir():
        raise RunError(f"{args.out} is a folder")
    if args.out:
        _check_writable(args.out)
    if args.pages:
        if args.refs or args.file or args.fill or args.save_pages:
            raise RunError("--pages reads saved pages only, it can't be combined with REF, -f, --fill or --save-pages")
        paths = sorted(args.pages.glob("*.json"))
        if not paths:
            raise RunError(f"no .json files in {args.pages}")
        pages = _saved_pages(args.pages, paths)
    else:
        refs = _refs(args)
        if args.save_pages:
            args.save_pages.mkdir(parents=True, exist_ok=True)
            tempfile.TemporaryFile(dir=args.save_pages).close()
        pages = _scrape_all(make_client(), refs, args)

    records, written = [], True
    try:
        for page in pages:
            records.append(_record(page))
            print(_summary(records[-1]), file=sys.stderr)
    finally:
        # also when the run stops halfway, those pages are already paid for
        if records:
            written = _write(records, args.out)
    if not written:
        return 2
    return 1 if any("error" in r for r in records) else 0


def _check_writable(path: Path) -> None:
    """Fail before credits are spent. Appending leaves an existing file as it is."""
    real = Path(os.path.realpath(path))
    if not real.exists():
        real.open("a").close()
        real.unlink()
    elif real.is_file():
        real.open("a").close()


def _write(records: list[dict], out: Path | None) -> bool:
    """False if the file could not be written and the records went to stdout instead."""
    text = json.dumps(records, indent=2, ensure_ascii=False) + "\n"
    if out:
        try:
            out.write_text(text, encoding="utf-8")
            return True
        except OSError as e:
            print(f"error: could not write {out}, printing the records instead: {e}", file=sys.stderr)
    sys.stdout.write(text)
    return not out


def _saved_pages(folder: Path, paths: list[Path]):
    pages = []
    for path in paths:
        try:
            pages.append(load(path))
        except RunError as e:
            print(f"warning: skipped {e}", file=sys.stderr)
    if not pages:
        raise RunError(f"no saved pages in {folder}")
    # a failure is out of date once the same paper has been read
    read = {ref_key(p["input"]) for p in pages if "error" not in p}
    return [p for p in pages if "error" not in p or ref_key(p["input"]) not in read]


def _refs(args) -> list[str]:
    refs = list(args.refs)
    if args.file:
        lines = args.file.read_text(encoding="utf-8-sig").splitlines()
        refs += [s.strip() for s in lines if s.strip() and not s.lstrip().startswith("#")]
    if not refs:
        raise RunError("give at least one DOI, arXiv id or URL, or --pages DIR")
    unique = {}
    for ref in map(unwrap, refs):
        target_url(ref)  # a typo should not surface after half the credits are spent
        unique.setdefault(ref_key(ref), ref)
    return list(unique.values())


def _scrape_all(client, refs, args):
    for ref in refs:
        try:
            page = scrape(client, ref, fill=args.fill)
        except PageError as e:
            page = {"input": ref, "url": target_url(ref), "error": str(e)}
        if args.save_pages:
            save(page, args.save_pages)
        yield page


def _record(page: dict) -> dict:
    try:
        if "error" in page:
            raise PageError(page["error"])
        check(page)
    except PageError as e:
        return {**empty_record(page["input"], page["url"]), "error": str(e)}
    return fill(extract(page, page["input"]), page)


def _summary(rec: dict) -> str:
    if "error" in rec:
        return f"FAILED  {rec['input']}: {rec['error']}"
    line = f"{len(FIELDS) - len(rec['missing'])}/{len(FIELDS)}     {rec['input']}"
    if rec["missing"]:
        line += f"  missing: {', '.join(rec['missing'])}"
    return "\n".join([line] + [f"        {w}" for w in rec["warnings"]])


def _score(args) -> int:
    records, truth = _read_json(args.records), _read_json(args.truth)
    if not isinstance(records, list) or not all(isinstance(r, dict) and "input" in r for r in records):
        raise RunError(f"{args.records}: not a list of records")
    result = score(records, truth)
    print(table(result))
    print(f"\n{result['papers']} papers, {len(result['unread'])} not read")
    for ref in result["unread"]:
        print(f"  not read: {ref}")
    if result["unlabelled"]:
        count = len(result["unlabelled"])
        print(f"{count} record{'' if count == 1 else 's'} without labels, ignored")
        for ref in result["unlabelled"]:
            print(f"  no labels: {ref}")
    for m in result["mismatches"]:
        print(f"  {m['outcome']}: {m['input']} {m['field']}\n    got  {_short(m['got'])}\n    want {_short(m['want'])}")
    return 0


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise RunError(f"{path}: {e}") from None


def _short(value) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 200 else text[:197] + "..."


if __name__ == "__main__":
    sys.exit(main())
