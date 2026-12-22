"""Command line entry point."""
from __future__ import annotations

import argparse
import sys

from . import __version__
from .a2s import Client, QueryError
from .exporter import Exporter, parse_target, serve


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="goldsrc-exporter",
        description="Prometheus exporter for Counter-Strike 1.6, Half-Life and other GoldSrc servers (Source servers work too).")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--listen", default="0.0.0.0:9137", help="address to serve metrics on (default 0.0.0.0:9137)")
    p.add_argument("--target", action="append", default=[], metavar="[NAME=]HOST:PORT",
                   help="server to query on every /metrics scrape (repeatable)")
    p.add_argument("--timeout", type=float, default=2.0, help="seconds to wait for a server (default 2)")
    p.add_argument("--player-metrics", action="store_true",
                   help="also export score and connection time per player (one series per player name)")
    p.add_argument("--rule", action="append", default=[], metavar="CVAR",
                   help="export this server cvar from A2S_RULES as a label, e.g. mp_timelimit (repeatable)")
    p.add_argument("--once", metavar="HOST:PORT", help="query one server, print what it reports and exit")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.once:
        t = parse_target(args.once)
        try:
            r = Client(t.host, t.port, args.timeout).query(players=True, rules=bool(args.rule))
        except (OSError, QueryError) as exc:
            print(f"{t.label}: no answer ({exc})", file=sys.stderr)
            return 1
        i = r.info
        print(f"{i.name}\n  map {i.map}, {i.players}/{i.max_players} players ({i.bots} bots), "
              f"{r.ping * 1000:.0f} ms, game {i.game} ({i.folder}), vac {'on' if i.vac else 'off'}")
        for p in r.players:
            print(f"  {p.score:>4}  {p.duration / 60:6.1f} min  {p.name}")
        for name in args.rule:
            print(f"  {name} = {r.rules.get(name, '(not set)')}")
        return 0
    try:
        targets = [parse_target(t) for t in args.target]
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    host, _, port = args.listen.rpartition(":")
    server = serve(Exporter(targets, args.timeout, args.player_metrics, args.rule), host or "0.0.0.0", int(port))
    print(f"goldsrc-exporter {__version__} on http://{args.listen}/metrics, {len(targets)} target(s)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
