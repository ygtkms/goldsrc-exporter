# goldsrc-exporter

[![CI](https://github.com/ygtkms/goldsrc-exporter/actions/workflows/ci.yml/badge.svg)](https://github.com/ygtkms/goldsrc-exporter/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

Prometheus exporter for Counter-Strike 1.6, Half-Life, Day of Defeat and other GoldSrc game servers. It asks each server the same questions the in-game server browser asks (Valve's A2S query protocol) and turns the answers into metrics: whether the server is up, how fast it answers, players, bots, slots, the current map and any cvars you pick.

It is one small Python package with no dependencies, and it also works with Source servers.

## What it handles

HLDS and ReHLDS servers answer queries in a few ways that query code has to expect:

- They often send two replies to one info query, the old GoldSrc one (`m`) followed by the Source one (`I`).
- Since 2020 they answer the first query with a challenge number that has to be sent back.
- Player and rule lists come split over several UDP packets in the GoldSrc layout, which is different from Source's.

goldsrc-exporter handles all three, and its tests run against a fake server that behaves this way.

## Install

```sh
pip install git+https://github.com/ygtkms/goldsrc-exporter
```

Or with Docker:

```sh
docker build -t goldsrc-exporter https://github.com/ygtkms/goldsrc-exporter.git
docker run -p 9137:9137 goldsrc-exporter --target pub=203.0.113.10:27015
```

## Quick check

Before setting up Prometheus, see what a server reports:

```sh
goldsrc-exporter --once 203.0.113.10:27015 --rule amxmodx_version
```

```
My CS 1.6 Server | de_dust2
  map de_dust2, 14/32 players (2 bots), 23 ms, game Counter-Strike (cstrike), vac on
    12    10.0 min  alice
     3     1.0 min  bob
  amxmodx_version = 1.10.0.5467
```

## Run

```sh
goldsrc-exporter --target pub=203.0.113.10:27015 --target war=203.0.113.10:27016
```

Metrics are served on `http://localhost:9137/metrics`. Each scrape queries every target in parallel. `name=` before an address sets the `server` label; without it the label is `host:port`.

| Option | What it does |
|---|---|
| `--listen ADDR:PORT` | Where to serve metrics (default `0.0.0.0:9137`) |
| `--target [NAME=]HOST:PORT` | Server to query on every scrape, repeatable |
| `--timeout SECONDS` | How long to wait for a server (default 2) |
| `--player-metrics` | Also export score and connection time per player |
| `--rule CVAR` | Export a server cvar such as `mp_timelimit` or `amxmodx_version`, repeatable |
| `--once HOST:PORT` | Query one server, print the result and exit |

For many servers, use the multi-target mode instead: Prometheus calls `/probe?target=host:port` and you keep the server list in `prometheus.yml`. See [examples/prometheus.yml](examples/prometheus.yml).

## Metrics

| Metric | Meaning |
|---|---|
| `goldsrc_up` | 1 if the server answered, 0 if not |
| `goldsrc_query_seconds` | How long the info query took |
| `goldsrc_players` | Players, bots included (that is how the server counts them) |
| `goldsrc_bots` | Bots |
| `goldsrc_max_players` | Slots |
| `goldsrc_info` | Always 1, with `name`, `map`, `game`, `folder`, `version`, `vac` and `password` labels |
| `goldsrc_player_score`, `goldsrc_player_connected_seconds` | Per player, only with `--player-metrics` |
| `goldsrc_rule` | Always 1, with `rule` and `value` labels, only with `--rule` |
| `goldsrc_exporter_scrape_seconds` | Time spent on the whole scrape |

Real players are `goldsrc_players - goldsrc_bots`. Per-player metrics create one series per player name, so leave them off on public servers with many different visitors.

## Alerts

[examples/alerts.yml](examples/alerts.yml) has three rules: server not answering for 3 minutes, server full for 10 minutes, and slow query replies.

[examples/alerts_test.yml](examples/alerts_test.yml) tests them with `promtool test rules examples/alerts_test.yml`. CI runs those tests on every pull request, so a change to a rule that stops it from firing fails the build. A server counts as full when real players take every slot; bots don't count, because most servers kick a bot to let a player in.

## Grafana

[examples/grafana-dashboard.json](examples/grafana-dashboard.json) is a dashboard you can import as is (Dashboards → New → Import). It asks which Prometheus to use and has a server picker at the top. It shows whether each server answers, real players against slots, bots, query time, and a table with the name, map and version of every server.

## Running as a service

[examples/goldsrc-exporter.service](examples/goldsrc-exporter.service) is a systemd unit that runs the exporter as an unprivileged dynamic user.

## Development

```sh
pip install -e .
PYTHONPATH=tests python -m unittest discover -s tests
```

The tests start a fake GoldSrc server on localhost that sends challenges, double info replies and split packets, so no real game server is needed.

To try it against real servers, run `python tools/live_check.py 5 host:port host:port`. The "Live check" workflow does the same from GitHub Actions: start it by hand with a list of servers, or set a `LIVE_TARGETS` repository variable (space separated `host:port`) for the weekly run. Without either it skips, because Valve's old UDP master server list no longer answers.

## License

MIT
