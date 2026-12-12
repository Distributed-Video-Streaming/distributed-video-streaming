
import json


def send_error(handler, status, code, message):

    body = json.dumps({
        "error": {
            "code": code,
            "message": message
        }
    }).encode("utf-8")

    handler.send_response(status)

    handler.send_header(
        "Content-Type",
        "application/json; charset=utf-8"
    )

    handler.send_header(
        "Content-Length",
        str(len(body))
    )

    handler.end_headers()

    handler.wfile.write(body)
