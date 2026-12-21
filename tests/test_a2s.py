import unittest

from fake_server import FakeServer, source_info

from goldsrc_exporter.a2s import Client, QueryError, parse_info


class A2STest(unittest.TestCase):
    def test_goldsrc_server_with_challenge_and_split_replies(self):
        with FakeServer() as srv:
            r = Client("127.0.0.1", srv.port, timeout=2).query(players=True, rules=True)
        self.assertTrue(r.info.goldsrc_reply)
        self.assertEqual((r.info.map, r.info.players, r.info.max_players, r.info.bots), ("de_dust2", 5, 32, 2))
        self.assertEqual(r.info.game, "Counter-Strike")
        self.assertTrue(r.info.vac)
        self.assertEqual(r.info.version, "1.1.2.7/Stdio")  # taken from the second, Source-style reply
        self.assertEqual([p.name for p in r.players], ["alice", "bob", ""])
        self.assertEqual(r.players[0].score, 12)
        self.assertAlmostEqual(r.players[0].duration, 600.5, places=1)
        self.assertEqual(r.rules["amxmodx_version"], "1.10.0.5467")
        self.assertGreaterEqual(r.ping, 0)

    def test_server_without_challenge_or_split(self):
        with FakeServer(info_challenge=False, double_info=False, split_players=False, split_rules=False) as srv:
            r = Client("127.0.0.1", srv.port, timeout=2).query(players=True, rules=True)
        self.assertEqual(len(r.players), 3)
        self.assertEqual(r.rules["mp_timelimit"], "30")

    def test_source_info_reply(self):
        info = parse_info(source_info(players=7, bots=1)[4:])
        self.assertFalse(info.goldsrc_reply)
        self.assertEqual((info.players, info.bots, info.version), (7, 1, "1.1.2.7/Stdio"))

    def test_timeout(self):
        with FakeServer(silent=True) as srv, self.assertRaises(QueryError):
            Client("127.0.0.1", srv.port, timeout=0.3).query()

    def test_truncated_reply(self):
        with self.assertRaises(QueryError):
            parse_info(b"m127.0.0.1:27015\x00Name\x00")


if __name__ == "__main__":
    unittest.main()
