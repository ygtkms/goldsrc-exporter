"""Turn A2S query results into Prometheus text format and serve them over HTTP."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__
from .a2s import Client, QueryError, Result


@dataclass
class Target:
    label: str
    host: str
    port: int


def parse_target(text: str) -> Target:
    """'host', 'host:port' or 'name=host:port'."""
    label, _, addr = text.rpartition("=")
    host, _, port = addr.rpartition(":") if ":" in addr else (addr, "", "27015")
    if not host or not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError(f"bad target {text!r}, expected host:port or name=host:port")
    return Target(label or f"{host}:{port}", host, int(port))


def _esc(v: str) -> str:
    return v.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(**kv: str) -> str:
    return "{" + ",".join(f'{k}="{_esc(str(v))}"' for k, v in kv.items()) + "}"


HELP = {
    "goldsrc_up": ("gauge", "1 if the server answered the query, 0 if not"),
    "goldsrc_query_seconds": ("gauge", "Round trip of the A2S_INFO query"),
    "goldsrc_players": ("gauge", "Players reported by the server, bots included"),
    "goldsrc_bots": ("gauge", "Bots reported by the server"),
    "goldsrc_max_players": ("gauge", "Player slots"),
    "goldsrc_info": ("gauge", "Server details as labels, always 1"),
    "goldsrc_player_score": ("gauge", "Score of each connected player (only with --player-metrics)"),
    "goldsrc_player_connected_seconds": ("gauge", "How long each player has been connected (only with --player-metrics)"),
    "goldsrc_rule": ("gauge", "Selected server cvars as labels, always 1 (only with --rule)"),
}


def render(samples: list[tuple[str, str, float]]) -> str:
    out, seen = [], set()
    for name, labels, value in samples:
        if name not in seen and name in HELP:
            kind, text = HELP[name]
            out += [f"# HELP {name} {text}", f"# TYPE {name} {kind}"]
            seen.add(name)
        out.append(f"{name}{labels} {value:g}")
    return "\n".join(out) + "\n"


def samples_for(target: Target, result: Result | None, player_metrics: bool, rules: list[str]) -> list[tuple[str, str, float]]:
    s = _labels(server=target.label)
    if result is None:
        return [("goldsrc_up", s, 0)]
    i = result.info
    out = [
        ("goldsrc_up", s, 1),
        ("goldsrc_query_seconds", s, round(result.ping, 4)),
        ("goldsrc_players", s, i.players),
        ("goldsrc_bots", s, i.bots),
        ("goldsrc_max_players", s, i.max_players),
        ("goldsrc_info", _labels(server=target.label, name=i.name, map=i.map, game=i.game, folder=i.folder,
                                 version=i.version, vac=str(int(i.vac)), password=str(int(i.password))), 1),
    ]
    if player_metrics:
        for p in result.players:
            if not p.name:
                continue  # connecting slot
            pl = _labels(server=target.label, player=p.name)
            out.append(("goldsrc_player_score", pl, p.score))
            out.append(("goldsrc_player_connected_seconds", pl, round(p.duration, 1)))
    for rule in rules:
        if rule in result.rules:
            out.append(("goldsrc_rule", _labels(server=target.label, rule=rule, value=result.rules[rule]), 1))
    return out


class Exporter:
    def __init__(self, targets: list[Target], timeout: float = 2.0, player_metrics: bool = False,
                 rules: list[str] | None = None, client=Client):
        self.targets, self.timeout = targets, timeout
        self.player_metrics, self.rules = player_metrics, rules or []
        self.client = client

    def probe(self, target: Target) -> list[tuple[str, str, float]]:
        try:
            result = self.client(target.host, target.port, self.timeout).query(
                players=self.player_metrics, rules=bool(self.rules))
        except (OSError, QueryError):
            result = None
        return samples_for(target, result, self.player_metrics, self.rules)

    def collect(self, targets: list[Target] | None = None) -> str:
        targets = self.targets if targets is None else targets
        start = time.monotonic()
        samples: list[tuple[str, str, float]] = []
        if targets:
            with ThreadPoolExecutor(max_workers=min(16, len(targets))) as pool:
                for part in pool.map(self.probe, targets):
                    samples += part
        samples.sort(key=lambda s: list(HELP).index(s[0]))
        text = render(samples)
        text += ("# HELP goldsrc_exporter_scrape_seconds Time spent querying all servers for this scrape\n"
                 "# TYPE goldsrc_exporter_scrape_seconds gauge\n"
                 f"goldsrc_exporter_scrape_seconds {time.monotonic() - start:.4f}\n"
                 "# HELP goldsrc_exporter_build_info Exporter version, always 1\n"
                 "# TYPE goldsrc_exporter_build_info gauge\n"
                 f'goldsrc_exporter_build_info{{version="{__version__}"}} 1\n')
        return text


def make_handler(exporter: Exporter):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/metrics":
                self._send(200, exporter.collect())
            elif url.path == "/probe":
                target = parse_qs(url.query).get("target", [""])[0]
                try:
                    self._send(200, exporter.collect([parse_target(target)]))
                except ValueError as exc:
                    self._send(400, f"{exc}\n")
            elif url.path == "/":
                self._send(200, "goldsrc-exporter: see /metrics, or /probe?target=host:port\n", "text/plain")
            else:
                self._send(404, "not found\n", "text/plain")

        def _send(self, code: int, body: str, ctype: str = "text/plain; version=0.0.4"):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    return Handler


def serve(exporter: Exporter, host: str, port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(exporter))
