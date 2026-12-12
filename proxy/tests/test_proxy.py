
import json
import threading
import unittest

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import urlopen, Request
from urllib.error import HTTPError

from proxy.config import Config, ConfigError, load_config
from proxy.server import ProxyServer, ProxyHandler, valid_catalog


# Fake Backend
class FakeBackend(BaseHTTPRequestHandler):

    def do_GET(self):

        if self.path == "/internal/health":

            status = 200
            body = b'{"status":"ok"}'

        elif self.path == "/internal/videos":

            status = 200
            body = b'[{"id":"video1"}]'

        else:

            status = 404
            body = b'{}'

        self.send_response(status)

        self.send_header(
            "Content-Type",
            "application/json"
        )

        self.send_header(
            "Content-Length",
            str(len(body))
        )

        self.end_headers()

        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


# Test Configuration
class ConfigTests(unittest.TestCase):

    def test_default_port(self):

        config = load_config()

        self.assertEqual(
            config.proxy_port,
            8080
        )

    def test_invalid_port(self):

        import os

        old_value = os.environ.get("PROXY_PORT")

        try:

            os.environ["PROXY_PORT"] = "70000"

            with self.assertRaises(ConfigError):
                load_config()

        finally:

            if old_value is None:
                os.environ.pop("PROXY_PORT", None)
            else:
                os.environ["PROXY_PORT"] = old_value

    def test_invalid_timeout(self):

        import os

        old_value = os.environ.get("BACKEND_TIMEOUT_S")

        try:

            os.environ["BACKEND_TIMEOUT_S"] = "0"

            with self.assertRaises(ConfigError):
                load_config()

        finally:

            if old_value is None:
                os.environ.pop("BACKEND_TIMEOUT_S", None)
            else:
                os.environ["BACKEND_TIMEOUT_S"] = old_value


# Test Catalog Validation
class CatalogTests(unittest.TestCase):

    def test_valid_catalog(self):

        result = valid_catalog(
            b'[{"id":"video1"}]'
        )

        self.assertTrue(result)

    def test_invalid_catalog(self):

        result = valid_catalog(
            b'{"wrong":"data"}'
        )

        self.assertFalse(result)

    def test_invalid_json(self):

        result = valid_catalog(
            b'not json'
        )

        self.assertFalse(result)


# Test Proxy Endpoints
class ProxyTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        # Start Fake Backend
        cls.backend = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            FakeBackend
        )

        threading.Thread(
            target=cls.backend.serve_forever,
            daemon=True
        ).start()

        config = Config(
            proxy_port=0,
            backend_url=(
                f"http://127.0.0.1:{cls.backend.server_port}"
            ),
            backend_timeout_s=2
        )

        # Start Proxy
        cls.proxy = ProxyServer(
            ("127.0.0.1", 0),
            ProxyHandler,
            config
        )

        threading.Thread(
            target=cls.proxy.serve_forever,
            daemon=True
        ).start()

        cls.base_url = (
            f"http://127.0.0.1:{cls.proxy.server_port}"
        )

    @classmethod
    def tearDownClass(cls):

        cls.proxy.shutdown()
        cls.proxy.server_close()

        cls.backend.shutdown()
        cls.backend.server_close()

    def test_health_endpoint(self):

        with urlopen(
            self.base_url + "/api/health"
        ) as response:

            data = json.loads(response.read())

            self.assertEqual(response.status, 200)
            self.assertEqual(data["backend"], "ok")

    def test_catalog_endpoint(self):

        with urlopen(
            self.base_url + "/api/videos"
        ) as response:

            data = json.loads(response.read())

            self.assertEqual(response.status, 200)
            self.assertEqual(data[0]["id"], "video1")

    def test_unknown_route(self):

        with self.assertRaises(HTTPError) as error:

            urlopen(
                self.base_url + "/wrong"
            )

        self.assertEqual(
            error.exception.code,
            404
        )

    def test_options_cors(self):

        request = Request(
            self.base_url + "/api/videos",
            method="OPTIONS"
        )

        with urlopen(request) as response:

            self.assertEqual(response.status, 204)

            self.assertEqual(
                response.headers[
                    "Access-Control-Allow-Origin"
                ],
                "*"
            )


if __name__ == "__main__":
    unittest.main()
