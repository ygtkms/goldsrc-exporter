"""A tiny fake GoldSrc server that answers A2S queries the way HLDS/ReHLDS do."""
import socket
import struct
import threading

SIMPLE = b"\xff\xff\xff\xff"


def s(text: str) -> bytes:
    return text.encode() + b"\x00"


def goldsrc_info(players=5, bots=2) -> bytes:
    return (SIMPLE + b"m" + s("127.0.0.1:27015") + s("Test Server | de_dust2 7/24") + s("de_dust2")
            + s("cstrike") + s("Counter-Strike") + bytes([players, 32, 48]) + b"dl" + bytes([0, 1])
            + s("http://example.org") + s("") + b"\x00" + struct.pack("<ll", 1, 184000000) + bytes([0, 1])
            + bytes([1, bots]))


def source_info(players=5, bots=2) -> bytes:
    return (SIMPLE + b"I" + bytes([48]) + s("Test Server | de_dust2 7/24") + s("de_dust2") + s("cstrike")
            + s("Counter-Strike") + struct.pack("<h", 10) + bytes([players, 32, bots]) + b"dl" + bytes([0, 1])
            + s("1.1.2.7/Stdio") + b"\x00")


def players_payload(names) -> bytes:
    body = b"D" + bytes([len(names)])
    for i, (name, score, dur) in enumerate(names):
        body += bytes([i]) + s(name) + struct.pack("<lf", score, dur)
    return SIMPLE + body


def rules_payload(rules: dict) -> bytes:
    body = b"E" + struct.pack("<h", len(rules))
    for k, v in rules.items():
        body += s(k) + s(v)
    return SIMPLE + body


def split_goldsrc(payload: bytes, size: int) -> list[bytes]:
    chunks = [payload[i:i + size] for i in range(0, len(payload), size)]
    return [b"\xfe\xff\xff\xff" + struct.pack("<l", 77) + bytes([(n << 4) | len(chunks)]) + c for n, c in enumerate(chunks)]


def split_source(payload: bytes, size: int) -> list[bytes]:
    chunks = [payload[i:i + size] for i in range(0, len(payload), size)]
    return [b"\xfe\xff\xff\xff" + struct.pack("<l", 78) + bytes([len(chunks), n]) + struct.pack("<h", 1248) + c
            for n, c in enumerate(chunks)]


class FakeServer:
    def __init__(self, players=None, rules=None, info_challenge=True, double_info=True, split_players=True,
                 split_rules=True, silent=False):
        self.players = players if players is not None else [("alice", 12, 600.5), ("bob", 3, 61.0), ("", 0, 2.0)]
        self.rules = rules or {"mp_timelimit": "30", "amxmodx_version": "1.10.0.5467", "sv_contact": "admin"}
        self.info_challenge, self.double_info = info_challenge, double_info
        self.split_players, self.split_rules, self.silent = split_players, split_rules, silent
        self.challenge = struct.pack("<l", 0x1234ABCD)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.sock.close()

    def _send(self, packets, addr):
        for p in reversed(packets):  # out of order on purpose
            self.sock.sendto(p, addr)

    def _run(self):
        while True:
            try:
                data, addr = self.sock.recvfrom(2048)
            except OSError:
                return
            if self.silent:
                continue
            if data.startswith(SIMPLE + b"T"):
                if self.info_challenge and not data.endswith(self.challenge):
                    self.sock.sendto(SIMPLE + b"A" + self.challenge, addr)
                    continue
                self.sock.sendto(goldsrc_info(), addr)
                if self.double_info:
                    self.sock.sendto(source_info(), addr)
            elif data[4:5] in (b"U", b"V"):
                if data[5:9] != self.challenge:
                    self.sock.sendto(SIMPLE + b"A" + self.challenge, addr)
                    continue
                if data[4:5] == b"U":
                    payload = players_payload(self.players)
                    self._send(split_goldsrc(payload, 20) if self.split_players else [payload], addr)
                else:
                    payload = rules_payload(self.rules)
                    self._send(split_source(payload, 30) if self.split_rules else [payload], addr)
