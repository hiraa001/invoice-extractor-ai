"""Command line: ``invoice-extractor extract ...`` and ``invoice-extractor serve``."""

from __future__ import annotations

import argparse
import glob
import sys
from collections.abc import Sequence
from pathlib import Path

from .exports import DEFAULT_XERO_ACCOUNT_CODE
from .extractor import (
    DEFAULT_EFFORT,
    Document,
    ExtractionError,
    InvoiceExtractor,
    create_client,
    model_from_env,
)


def expand_paths(patterns: Sequence[str]) -> list[Path]:
    """Expand globs ourselves (Windows shells do not) and drop repeats, keeping order."""
    paths: list[Path] = []
    for pattern in patterns:
        if any(ch in pattern for ch in "*?["):
            matches = sorted(glob.glob(pattern))
            if not matches:
                raise FileNotFoundError(f"No files match {pattern}")
            paths.extend(Path(m) for m in matches)
        else:
            paths.append(Path(pattern))
    unique: dict[str, Path] = {}
    for path in paths:
        unique.setdefault(str(path.resolve()), path)
    return list(unique.values())


def build_extractor(args: argparse.Namespace) -> InvoiceExtractor:
    if args.demo:
        from .demo import DemoExtractor

        return DemoExtractor()
    return InvoiceExtractor(
        create_client(),
        model=args.model or model_from_env(),
        effort=args.effort or None,
        server_fallback=not args.no_fallback,
    )


def cmd_extract(args: argparse.Namespace) -> int:
    from .pipeline import process, write_outputs

    try:
        paths = expand_paths(args.files)
        documents = [Document.from_bytes(p.as_posix(), p.read_bytes()) for p in paths]
    except (OSError, ExtractionError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    extractor = build_extractor(args)
    if args.demo:
        print("Demo mode: canned responses for the bundled samples, no API calls.\n")

    batch = process(documents, extractor)
    outputs = write_outputs(
        batch, Path(args.out), xero_account_code=args.xero_account_code, demo=args.demo
    )

    for result in batch.results:
        inv = result.invoice
        mark = "ok    " if result.status == "ok" else "REVIEW"
        print(
            f"{mark}  {result.source}  {inv.supplier.name}  "
            f"{inv.invoice_number or '-'}  {inv.currency} {inv.totals.gross:,.2f}"
        )
        for warning in result.warnings:
            print(f"        - [{warning.code}] {warning.message}")
    for failure in batch.failures:
        print(f"FAILED  {failure.source}: {failure.error}")

    print(f"\nWrote {len(outputs)} files to {Path(args.out).as_posix()}/:")
    for path in outputs.values():
        print(f"  {path.name}")
    return 1 if batch.failures else 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .api import create_app

    extractor = build_extractor(args)
    uvicorn.run(create_app(extractor), host=args.host, port=args.port)
    return 0


def _add_extractor_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--demo", action="store_true", help="offline demo: canned answers for the sample files"
    )
    parser.add_argument(
        "--model", help="Claude model id (default: $ANTHROPIC_MODEL or claude-sonnet-5-5)"
    )
    parser.add_argument(
        "--effort",
        default=DEFAULT_EFFORT,
        help=f"output effort: low, medium, high ... (default {DEFAULT_EFFORT}; '' to omit)",
    )
    parser.add_argument(
        "--no-fallback",
        action="store_true",
        help="do not ask the API to retry on a fallback model if the request is declined",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="invoice-extractor",
        description="Read invoices and receipts with Claude and export checked data.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    extract = sub.add_parser("extract", help="read documents and write the exports")
    extract.add_argument("files", nargs="+", help="PDF or image files (globs allowed)")
    extract.add_argument("--out", default="out", help="output folder (default: out)")
    extract.add_argument(
        "--xero-account-code",
        default=DEFAULT_XERO_ACCOUNT_CODE,
        help=f"Xero account code for bill lines (default {DEFAULT_XERO_ACCOUNT_CODE})",
    )
    _add_extractor_options(extract)
    extract.set_defaults(handler=cmd_extract)

    serve = sub.add_parser("serve", help="run the upload page and JSON API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    _add_extractor_options(serve)
    serve.set_defaults(handler=cmd_serve)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
