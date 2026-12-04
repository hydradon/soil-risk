"""Command line: `soilrisk ingest check|run`, `soilrisk explain`, `soilrisk serve`."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date

from soilrisk.config import load_settings
from soilrisk.ingest.sources import INGEST_ORDER, register_sources
from soilrisk.store.db import connect, init_schema


def _open_db(settings):
    con = connect(settings.db_path)
    init_schema(con)
    register_sources(con)
    from soilrisk.scoring import config as score_cfg

    con.execute(
        "INSERT OR IGNORE INTO score_config (version, weights_json, created_at) "
        "VALUES (?, ?, datetime('now'))",
        (score_cfg.VERSION, json.dumps(score_cfg.as_dict())),
    )
    con.commit()
    return con


def cmd_ingest(args) -> int:
    from soilrisk.ingest import pipeline
    from soilrisk.ingest.http import Fetcher

    settings = load_settings()
    con = _open_db(settings)
    fetcher = Fetcher(settings.user_agent, settings.request_delay_s)
    sources = args.source or None
    try:
        if args.action == "check":
            outcomes = pipeline.check(con, settings, fetcher, date.today(), sources)
        else:
            outcomes = pipeline.run(con, settings, fetcher, date.today(), sources, args.force)
    finally:
        fetcher.close()
    failed = False
    for o in outcomes:
        print(f"{o.source_id:15} {o.status:11} {o.reason}")
        if args.verbose and o.profile:
            print(json.dumps(o.profile, indent=2, default=str))
        failed |= o.status == "failed"
    return 1 if failed else 0


def cmd_explain(args) -> int:
    from soilrisk.service import LocationError, RiskService

    settings = load_settings()
    service = RiskService.from_settings(settings)
    try:
        if args.city:
            result = service.risk_for_city(args.city, args.province)
        else:
            result = service.risk_for_point(args.lat, args.lon)
    except LocationError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    uvicorn.run("soilrisk.api.main:app", host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="soilrisk", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    ingest = sub.add_parser("ingest", help="check or load data sources")
    ingest.add_argument("action", choices=["check", "run"])
    ingest.add_argument("--source", action="append", choices=INGEST_ORDER,
                        help="limit to one source (repeatable)")
    ingest.add_argument("--force", action="store_true", help="load even if nothing changed")
    ingest.add_argument("-v", "--verbose", action="store_true", help="print profiling reports")
    ingest.set_defaults(func=cmd_ingest)

    explain = sub.add_parser("explain", help="print the risk result for one location")
    where = explain.add_mutually_exclusive_group(required=True)
    where.add_argument("--lat", type=float)
    where.add_argument("--city")
    explain.add_argument("--lon", type=float)
    explain.add_argument("--province")
    explain.set_defaults(func=cmd_explain)

    serve = sub.add_parser("serve", help="start the API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    if args.command == "explain" and args.lat is not None and args.lon is None:
        parser.error("--lat needs --lon")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
