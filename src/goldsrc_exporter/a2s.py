"""Valve server query protocol (A2S) over UDP, standard library only.

Handles what a CS 1.6 / HLDS / ReHLDS server actually sends:
- the 2020 challenge step (S2C_CHALLENGE, 0x41) for A2S_INFO, A2S_PLAYER and A2S_RULES
- GoldSrc's old info reply ('m', 0x6D) as well as the Source reply ('I', 0x49);
  many GoldSrc servers send both, the first one wins
- split replies in both the GoldSrc layout (one byte: packet number << 4 | total)
  and the Source layout, which A2S_RULES on a busy server often needs
"""
from __future__ import annotations

import socket
import struct
import time
from dataclasses import dataclass, field

SIMPLE = b"\xff\xff\xff\xff"
SPLIT = b"\xfe\xff\xff\xff"
CHALLENGE = 0x41
INFO_REQUEST = SIMPLE + b"TSource Engine Query\x00"


class QueryError(Exception):
    pass


@dataclass
class Info:
    name: str = ""
    map: str = ""
    folder: str = ""
    game: str = ""
    players: int = 0
    max_players: int = 0
    bots: int = 0
    protocol: int = 0
    server_type: str = ""
    environment: str = ""
    password: bool = False
    vac: bool = False
    version: str = ""
    goldsrc_reply: bool = False


@dataclass
class Player:
    name: str
    score: int
    duration: float


@dataclass
class Result:
    info: Info
    ping: float
    players: list[Player] = field(default_factory=list)
    rules: dict[str, str] = field(default_factory=dict)


class Reader:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def byte(self) -> int:
        if self.pos >= len(self.data):
            raise QueryError("reply ended early")
        self.pos += 1
        return self.data[self.pos - 1]

    def unpack(self, fmt: str):
        size = struct.calcsize(fmt)
        if self.pos + size > len(self.data):
            raise QueryError("reply ended early")
        value = struct.unpack_from(fmt, self.data, self.pos)[0]
        self.pos += size
        return value

    def string(self) -> str:
        end = self.data.find(b"\x00", self.pos)
        if end < 0:
            raise QueryError("unterminated string")
        raw = self.data[self.pos:end]
        self.pos = end + 1
        return raw.decode("utf-8", errors="replace")

    def left(self) -> int:
        return len(self.data) - self.pos


def parse_info(payload: bytes) -> Info:
    r = Reader(payload)
    kind = r.byte()
    if kind == 0x6D:  # GoldSrc 'm'
        r.string()  # address
        info = Info(goldsrc_reply=True)
        info.name, info.map, info.folder, info.game = r.string(), r.string(), r.string(), r.string()
        info.players, info.max_players, info.protocol = r.byte(), r.byte(), r.byte()
        info.server_type, info.environment = chr(r.byte()).lower(), chr(r.byte()).lower()
        info.password = bool(r.byte())
        if r.byte() == 1:  # mod block
            r.string(), r.string(), r.byte(), r.unpack("<l"), r.unpack("<l"), r.byte(), r.byte()
        if r.left() >= 1:
            info.vac = bool(r.byte())
        if r.left() >= 1:
            info.bots = r.byte()
        return info
    if kind == 0x49:  # Source 'I'
        info = Info(protocol=r.byte())
        info.name, info.map, info.folder, info.game = r.string(), r.string(), r.string(), r.string()
        r.unpack("<h")  # app id
        info.players, info.max_players, info.bots = r.byte(), r.byte(), r.byte()
        info.server_type, info.environment = chr(r.byte()).lower(), chr(r.byte()).lower()
        info.password, info.vac = bool(r.byte()), bool(r.byte())
        if r.left():
            info.version = r.string()
        return info
    raise QueryError(f"unexpected info reply type 0x{kind:02x}")


def parse_players(payload: bytes) -> list[Player]:
    r = Reader(payload)
    if r.byte() != 0x44:
        raise QueryError("not a player reply")
    count = r.byte()
    out = []
    for _ in range(count):
        if not r.left():
            break  # some servers announce more players than they list
        r.byte()  # index
        out.append(Player(r.string(), r.unpack("<l"), r.unpack("<f")))
    return out


def parse_rules(payload: bytes) -> dict[str, str]:
    r = Reader(payload)
    if r.byte() != 0x45:
        raise QueryError("not a rules reply")
    count = r.unpack("<h")
    rules = {}
    for _ in range(count):
        if not r.left():
            break
        name = r.string()  # read the name first: in d[a()] = b(), b() runs before a()
        rules[name] = r.string()
    return rules


class Client:
    def __init__(self, host: str, port: int = 27015, timeout: float = 2.0):
        self.addr = (host, port)
        self.timeout = timeout

    def _recv(self, sock: socket.socket, deadline: float) -> bytes:
        """One logical reply: a simple packet, or split packets put back together."""
        parts: dict[int, bytes] = {}
        total = None
        mode = None
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise QueryError("timed out")
            sock.settimeout(left)
            try:
                data, _ = sock.recvfrom(4096)
            except TimeoutError as exc:
                raise QueryError("timed out") from exc
            if data.startswith(SIMPLE):
                return data[4:]
            if not data.startswith(SPLIT) or len(data) < 10:
                continue
            # GoldSrc: -2, id(4), byte (number << 4 | total), payload
            # Source:  -2, id(4), total, number, size(2), payload
            # the first packet's payload starts with -1, which tells the layouts apart
            if data[12:16] == SIMPLE:
                mode = "source"
            elif data[9:13] == SIMPLE:
                mode = "goldsrc"
            elif mode is None:
                # a later GoldSrc packet has its number in the high nibble, so the byte is >= 16;
                # in the Source layout that byte is the packet total, which stays small
                mode = "goldsrc" if data[8] >= 16 else "source"
            if mode == "goldsrc":
                number, total, body = data[8] >> 4, data[8] & 0x0F, data[9:]
            else:
                if struct.unpack_from("<l", data, 4)[0] < 0:
                    raise QueryError("compressed split replies are not supported")
                total, number, body = data[8], data[9], data[12:]
            parts[number] = body
            if total and all(i in parts for i in range(total)):
                joined = b"".join(parts[i] for i in range(total))
                return joined[4:] if joined.startswith(SIMPLE) else joined

    def _ask(self, sock: socket.socket, request: bytes, deadline: float, append_challenge: bool,
             skip: tuple[int, ...] = ()) -> bytes:
        """Send a request and return its reply, answering challenges and skipping replies of the types in skip."""
        sock.sendto(request + (SIMPLE if append_challenge else b""), self.addr)
        challenges = 0
        while True:
            reply = self._recv(sock, deadline)
            if reply and reply[0] in skip:
                continue  # e.g. the second info reply a GoldSrc server sends
            if reply and reply[0] == CHALLENGE:
                challenges += 1
                if challenges > 3:
                    raise QueryError("server kept asking for a new challenge")
                sock.sendto(request + reply[1:5], self.addr)
                continue
            return reply

    def query(self, players: bool = True, rules: bool = False) -> Result:
        deadline = time.monotonic() + self.timeout
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            start = time.monotonic()
            info_reply = self._ask(sock, INFO_REQUEST, deadline, append_challenge=False)
            ping = time.monotonic() - start
            result = Result(info=parse_info(info_reply), ping=ping)
            if result.info.goldsrc_reply:
                # HLDS usually follows the old reply with a Source one that also carries the version
                try:
                    extra = self._recv(sock, min(deadline, time.monotonic() + 0.25))
                    if extra and extra[0] == 0x49:
                        source = parse_info(extra)
                        result.info.version = source.version
                        result.info.bots = source.bots or result.info.bots
                except QueryError:
                    pass
            if players:
                result.players = parse_players(
                    self._ask(sock, SIMPLE + b"U", deadline, append_challenge=True, skip=(0x49, 0x6D)))
            if rules:
                result.rules = parse_rules(
                    self._ask(sock, SIMPLE + b"V", deadline, append_challenge=True, skip=(0x49, 0x6D, 0x44)))
            return result
