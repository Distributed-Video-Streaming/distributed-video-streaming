
import json
import logging
import signal
import threading
import time
import urllib.error
import urllib.request

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from proxy.config import load_config, ConfigError
from proxy.errors import send_error


logger = logging.getLogger("proxy")


# Send request to C++ Backend
def backend_get(config, path):

    url = config.backend_url + path

    request = urllib.request.Request(
        url,
        method="GET"
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=config.backend_timeout_s
        ) as response:

            return (
                response.status,
                response.read(),
                response.headers
            )

    except urllib.error.HTTPError as error:

        return (
            error.code,
            error.read(),
            error.headers
        )

    except urllib.error.URLError as error:

        # Detect timeout wrapped inside URLError
        if isinstance(error.reason, TimeoutError):
            raise TimeoutError from None

        raise


# Check Catalog response
def valid_catalog(body):

    try:
        data = json.loads(body.decode("utf-8"))

    except (UnicodeDecodeError, json.JSONDecodeError):
        return False

    # Accept a list or {"videos": [...]}
    if isinstance(data, dict):
        data = data.get("videos")

    if not isinstance(data, list):
        return False

    for video in data:
        if not isinstance(video, dict):
            return False

    return True


class ProxyHandler(BaseHTTPRequestHandler):

    server_version = "VideoProxy"
    sys_version = ""

    # Add CORS headers to responses
    def end_headers(self):

        self.send_header(
            "Access-Control-Allow-Origin", "*"
        )

        self.send_header(
            "Access-Control-Allow-Methods",
            "GET, OPTIONS"
        )

        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, Range"
        )

        self.send_header(
            "Access-Control-Expose-Headers",
            "Content-Range, Accept-Ranges, Content-Length"
        )

        super().end_headers()

    # Handle OPTIONS request
    def do_OPTIONS(self):

        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # Handle GET requests
    def do_GET(self):

        start_time = time.monotonic()

        status = 500
        bytes_sent = 0
        backend_status = "-"

        try:

            if self.path == "/api/health":

                status, body, headers = self.health_check()

            elif self.path == "/api/videos":

                status, body, headers = self.catalog_check()

            else:

                send_error(
                    self,
                    404,
                    "NOT_FOUND",
                    "Route not found"
                )

                status = 404
                return

            backend_status = getattr(
                self,
                "_backend_status",
                "-"
            )

            self.send_response(status)

            self.send_header(
                "Content-Type",
                headers.get(
                    "Content-Type",
                    "application/json; charset=utf-8"
                )
            )

            self.send_header(
                "Content-Length",
                str(len(body))
            )

            self.end_headers()

            self.wfile.write(body)

            bytes_sent = len(body)

        except (BrokenPipeError, ConnectionResetError):

            status = 499

        except Exception:

            logger.exception("Unexpected proxy error")

            try:
                send_error(
                    self,
                    500,
                    "INTERNAL_ERROR",
                    "Internal proxy error"
                )

            except (BrokenPipeError, ConnectionResetError):
                pass

            status = 500

        finally:

            duration = (
                time.monotonic() - start_time
            ) * 1000

            logger.info(
                "method=%s path=%s status=%s bytes=%s "
                "duration_ms=%.1f backend_status=%s",
                self.command,
                self.path,
                status,
                bytes_sent,
                duration,
                backend_status
            )

    # Health endpoint
    def health_check(self):

        try:

            code, body, headers = backend_get(
                self.server.config,
                "/internal/health"
            )

            self._backend_status = code

            if code == 200:

                data = json.loads(body.decode("utf-8"))

                if (
                    isinstance(data, dict)
                    and data.get("status") == "ok"
                ):

                    result = {
                        "status": "ok",
                        "proxy": "ok",
                        "backend": "ok"
                    }

                    return (
                        200,
                        json.dumps(result).encode("utf-8"),
                        {}
                    )

        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            ValueError
        ):

            self._backend_status = "unavailable"

        result = {
            "status": "degraded",
            "proxy": "ok",
            "backend": "unavailable"
        }

        return (
            503,
            json.dumps(result).encode("utf-8"),
            {}
        )

    # Videos Catalog endpoint
    def catalog_check(self):

        try:

            code, body, headers = backend_get(
                self.server.config,
                "/internal/videos"
            )

            self._backend_status = code

        except TimeoutError:

            return (
                504,
                json.dumps({
                    "error": {
                        "code": "BACKEND_TIMEOUT",
                        "message": "Backend request timed out"
                    }
                }).encode("utf-8"),
                {}
            )

        except (urllib.error.URLError, OSError):

            return (
                503,
                json.dumps({
                    "error": {
                        "code": "BACKEND_UNAVAILABLE",
                        "message": "Backend is unavailable"
                    }
                }).encode("utf-8"),
                {}
            )

        if code != 200:

            return (
                502,
                json.dumps({
                    "error": {
                        "code": "BAD_GATEWAY",
                        "message": "Backend returned an invalid response"
                    }
                }).encode("utf-8"),
                {}
            )

        if not valid_catalog(body):

            return (
                502,
                json.dumps({
                    "error": {
                        "code": "BAD_GATEWAY",
                        "message": "Invalid catalog response"
                    }
                }).encode("utf-8"),
                {}
            )

        # Return the original backend response
        return 200, body, headers


# Create Proxy Server
class ProxyServer(ThreadingHTTPServer):

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, config):

        super().__init__(address, handler)

        self.config = config


# Main function
def main():

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s"
    )

    try:

        config = load_config()

    except ConfigError as error:

        logger.error("Configuration error: %s", error)

        raise SystemExit(2)

    server = ProxyServer(
        ("0.0.0.0", config.proxy_port),
        ProxyHandler,
        config
    )

    logger.info(
        "Proxy running on port %s",
        config.proxy_port
    )

    # Graceful shutdown
    def stop_server(signum, frame):

        threading.Thread(
            target=server.shutdown,
            daemon=True
        ).start()

    signal.signal(signal.SIGINT, stop_server)

    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, stop_server)

    try:

        server.serve_forever()

    finally:

        server.server_close()

        logger.info("Proxy stopped")


if __name__ == "__main__":
    main()
