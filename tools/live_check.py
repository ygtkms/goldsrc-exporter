"""Query real Counter-Strike 1.6 servers found through Valve's master server.

Not part of the unit tests: it needs the internet and real servers change all the
time. The "Live check" workflow runs it by hand and once a week so that protocol
changes on the Valve side show up early.

Usage: python tools/live_check.py [how_many] [host:port ...]

Without addresses it asks the Steam master server for servers; if that cannot be
reached it prints a notice and exits 0, because a missing list is not a bug here.
"""
from __future__ import annotations

import socket
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from goldsrc_exporter.a2s import Client, QueryError  # noqa: E402

# Valve has run the master list under a few names over the years; try each one
MASTERS = [("hl1master.steampowered.com", 27011), ("hl2master.steampowered.com", 27011)]


def master_list(app_filter: str = r"\appid\10\dedicated\1", limit: int = 200) -> list[tuple[str, int]]:
    """Ask the Steam master server for game servers (one page is enough here)."""
    req = b"1\xff0.0.0.0:0\x00" + app_filter.encode() + b"\x00"
    data, errors = b"", []
    for master in MASTERS:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(5)
                sock.sendto(req, master)
                data, _ = sock.recvfrom(65535)
                break
        except OSError as exc:
            errors.append(f"{master[0]}: {exc}")
    if not data:
        raise RuntimeError("no master server answered: " + "; ".join(errors))
    if not data.startswith(b"\xff\xff\xff\xff\x66\x0a"):
        raise RuntimeError("unexpected master server reply")
    out = []
    for i in range(6, len(data) - 5, 6):
        ip = socket.inet_ntoa(data[i:i + 4])
        port = struct.unpack(">H", data[i + 4:i + 6])[0]
        if ip != "0.0.0.0":
            out.append((ip, port))
        if len(out) >= limit:
            break
    return out


def main() -> int:
    """python tools/live_check.py [how_many] [host:port ...]; with addresses, the master list is skipped."""
    args = sys.argv[1:]
    want = int(args.pop(0)) if args and args[0].isdigit() else 5
    if args:
        servers = [(a.rsplit(":", 1)[0], int(a.rsplit(":", 1)[1])) for a in args]
    else:
        try:
            servers = master_list()
        except RuntimeError as exc:
            # Valve's old UDP master names stopped resolving in 2026. Without a server list there is
            # nothing to test, which says nothing about the exporter, so skip instead of failing.
            print(f"::notice::skipped, no servers to query ({exc}). "
                  "Set the LIVE_TARGETS repository variable or pass host:port arguments.")
            return 0
        print(f"master server listed {len(servers)} servers")
    ok = goldsrc = 0
    for ip, port in servers:
        try:
            r = Client(ip, port, timeout=1.5).query(players=True, rules=True)
        except (OSError, QueryError):
            continue
        ok += 1
        goldsrc += r.info.goldsrc_reply
        print(f"{ip}:{port}  {r.info.game!r} map={r.info.map} {r.info.players}/{r.info.max_players} "
              f"bots={r.info.bots} listed_players={len(r.players)} rules={len(r.rules)} "
              f"version={r.info.version!r} ping={r.ping * 1000:.0f}ms")
        if ok >= want:
            break
    print(f"{ok} servers answered fully ({goldsrc} sent the old GoldSrc info reply)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
