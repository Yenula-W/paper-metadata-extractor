"""Command line: paper-meta extract, paper-meta score."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from paper_meta import __version__
from paper_meta.extract import FIELDS, empty_record, extract
from paper_meta.fill import fill
from paper_meta.pages import PageError, RunError, check, load, make_client, save, scrape, target_url
from paper_meta.score import ref_key, score, table


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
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


def _extract(args) -> int:
    if args.out and not args.out.parent.is_dir():
        raise RunError(f"no such folder: {args.out.parent}")
    if args.out and args.out.is_dir():
        raise RunError(f"{args.out} is a folder")
    if args.pages:
        if args.refs or args.file or args.fill or args.save_pages:
            raise RunError("--pages reads saved pages only, it can't be combined with REF, -f, --fill or --save-pages")
        paths = sorted(args.pages.glob("*.json"))
        if not paths:
            raise RunError(f"no .json files in {args.pages}")
        pages = map(load, paths)
    else:
        refs = _refs(args)
        if args.save_pages:
            args.save_pages.mkdir(parents=True, exist_ok=True)
        pages = _scrape_all(make_client(), refs, args)

    records = []
    try:
        for page in pages:
            records.append(_record(page))
            print(_summary(records[-1]), file=sys.stderr)
    finally:
        # also when the run stops halfway, those pages are already paid for
        if records:
            _write(records, args.out)
    return 1 if any("error" in r for r in records) else 0


def _write(records: list[dict], out: Path | None) -> None:
    text = json.dumps(records, indent=2, ensure_ascii=False) + "\n"
    if out:
        out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def _refs(args) -> list[str]:
    refs = list(args.refs)
    if args.file:
        lines = args.file.read_text(encoding="utf-8").splitlines()
        refs += [s.strip() for s in lines if s.strip() and not s.lstrip().startswith("#")]
    if not refs:
        raise RunError("give at least one DOI, arXiv id or URL, or --pages DIR")
    unique = {}
    for ref in refs:
        target_url(ref)  # a typo should not surface after half the credits are spent
        unique.setdefault(ref_key(ref), ref)
    return list(unique.values())


def _scrape_all(client, refs, args):
    for ref in refs:
        try:
            page = scrape(client, ref, fill=args.fill)
        except PageError as e:
            yield {"input": ref, "url": target_url(ref), "error": str(e)}
            continue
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
