import threading
import unittest
import urllib.request

from fake_server import FakeServer

from goldsrc_exporter.cli import main
from goldsrc_exporter.exporter import Exporter, parse_target, serve


class ExporterTest(unittest.TestCase):
    def test_parse_target(self):
        t = parse_target("pub=10.0.0.5:27016")
        self.assertEqual((t.label, t.host, t.port), ("pub", "10.0.0.5", 27016))
        self.assertEqual(parse_target("cs.example.org").port, 27015)
        with self.assertRaises(ValueError):
            parse_target("host:notaport")

    def test_metrics_for_up_and_down_servers(self):
        with FakeServer() as up, FakeServer(silent=True) as down:
            exp = Exporter([parse_target(f"pub=127.0.0.1:{up.port}"), parse_target(f"127.0.0.1:{down.port}")],
                           timeout=0.5, player_metrics=True, rules=["mp_timelimit", "missing_cvar"])
            text = exp.collect()
        self.assertIn('goldsrc_up{server="pub"} 1', text)
        self.assertIn(f'goldsrc_up{{server="127.0.0.1:{down.port}"}} 0', text)
        self.assertIn('goldsrc_players{server="pub"} 5', text)
        self.assertIn('goldsrc_bots{server="pub"} 2', text)
        self.assertIn('map="de_dust2"', text)
        self.assertIn('goldsrc_player_score{server="pub",player="alice"} 12', text)
        self.assertNotIn('player=""', text)  # connecting slot left out
        self.assertIn('goldsrc_rule{server="pub",rule="mp_timelimit",value="30"} 1', text)
        self.assertNotIn("missing_cvar", text)
        self.assertEqual(text.count("# TYPE goldsrc_up gauge"), 1)
        self.assertIn("goldsrc_exporter_build_info", text)

    def test_label_escaping(self):
        from goldsrc_exporter.exporter import _labels
        self.assertEqual(_labels(name='a "b" \\ c'), '{name="a \\"b\\" \\\\ c"}')

    def test_http_probe_endpoint(self):
        with FakeServer() as srv:
            httpd = serve(Exporter([], timeout=1), "127.0.0.1", 0)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            port = httpd.server_address[1]
            try:
                body = urllib.request.urlopen(f"http://127.0.0.1:{port}/probe?target=127.0.0.1:{srv.port}").read().decode()
                self.assertIn("goldsrc_up", body)
                self.assertIn('goldsrc_players{server="127.0.0.1:', body)
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/probe?target=bad:port")
                self.assertEqual(cm.exception.code, 400)
            finally:
                httpd.shutdown()

    def test_once_prints_server(self):
        import contextlib
        import io
        with FakeServer() as srv:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--once", f"127.0.0.1:{srv.port}", "--rule", "amxmodx_version"])
        self.assertEqual(code, 0)
        self.assertIn("de_dust2, 5/32 players (2 bots)", out.getvalue())
        self.assertIn("amxmodx_version = 1.10.0.5467", out.getvalue())


if __name__ == "__main__":
    unittest.main()
