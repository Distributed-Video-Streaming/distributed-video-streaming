import argparse
import csv
import json
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

# CLI Arguments
parser = argparse.ArgumentParser(description="Video streaming diagnostic tool")
parser.add_argument("--server", default="http://localhost:9000")
parser.add_argument("--video-id")
parser.add_argument("--requests", type=int, default=5)
parser.add_argument("--concurrency", type=int, default=2)
parser.add_argument("--timeout", type=float, default=5)
parser.add_argument("--range", dest="byte_range", default="0-1023")
parser.add_argument("--output", default="report.json")
args = parser.parse_args()

# Validate Arguments
if not 1 <= args.requests <= 100:
    parser.error("--requests must be between 1 and 100")
if not 1 <= args.concurrency <= 20:
    parser.error("--concurrency must be between 1 and 20")
if args.timeout <= 0:
    parser.error("--timeout must be greater than 0")
if not args.output.lower().endswith((".json", ".csv")):
    parser.error("--output must end with .json or .csv")

parsed_url = urllib.parse.urlparse(args.server)
if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
    parser.error("--server must be a valid HTTP or HTTPS URL")

match = re.fullmatch(r"(\d+)-(\d+)", args.byte_range)
if not match:
    parser.error("--range must look like 0-1023")

start_byte, end_byte = map(int, match.groups())
if end_byte < start_byte:
    parser.error("Invalid range")

expected_bytes = end_byte - start_byte + 1
if expected_bytes > 1_000_000:
    parser.error("--range must not exceed 1 MB")

base_url = args.server.rstrip("/")

HEALTH_PATH = "/health"
CATALOG_PATH = "/videos"
VIDEO_PATH = "/videos/{id}"

# Build Video URL
def video_url(video_id):
    video_id = urllib.parse.quote(str(video_id), safe="")
    return base_url + VIDEO_PATH.format(id=video_id)

# Shared HTTP Function
def fetch(url, byte_range=None, read_size=1024):
    headers = {}
    if byte_range:
        headers["Range"] = f"bytes={byte_range}"

    request = urllib.request.Request(url, headers=headers)
    start = time.perf_counter()

    try:
        with urllib.request.urlopen(request, timeout=args.timeout) as response:
            return {
                "status": response.status,
                "data": response.read(read_size),
                "headers": dict(response.headers.items()),
                "error": None,
                "time": round(time.perf_counter() - start, 4)
            }
    except urllib.error.HTTPError as e:
        return {
            "status": e.code,
            "data": b"",
            "headers": dict(e.headers.items()) if e.headers else {},
            "error": f"HTTP error {e.code}",
            "time": round(time.perf_counter() - start, 4)
        }
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {
            "status": None,
            "data": b"",
            "headers": {},
            "error": f"Connection/timeout error: {e}",
            "time": round(time.perf_counter() - start, 4)
        }

# Health Check
def health_check():
    result = fetch(base_url + HEALTH_PATH)
    print("Health Check Status:", result["status"])

    success = not result["error"] and result["status"] == 200
    print("Health Check:", "PASS" if success else "FAIL")

    if result["error"]:
        print("Error:", result["error"])

    return success


# Catalog Check
def catalog_check():
    result = fetch(base_url + CATALOG_PATH, read_size=1_000_001)
    print("Catalog Status:", result["status"])

    if result["error"] or result["status"] != 200:
        print("Catalog Check: FAIL")
        if result["error"]:
            print("Error:", result["error"])
        return None

    if len(result["data"]) > 1_000_000:
        print("Catalog Check: FAIL - Response too large")
        return None

    try:
        videos = json.loads(result["data"].decode("utf-8"))["videos"]
        if not isinstance(videos, list) or not videos:
            raise ValueError
        video_id = videos[0]["id"]

    except (ValueError, KeyError, IndexError, TypeError):
        print("Catalog Check: FAIL - Invalid catalog response")
        return None

    print("Videos Found:", len(videos))
    print("Catalog Check: PASS")
    return video_id

# Check Range Response
def check_range_response(result):
    expected_header = f"bytes {start_byte}-{end_byte}/"
    content_range = result["headers"].get("Content-Range", "")
    return (
        result["status"] == 206
        and content_range.startswith(expected_header)
        and len(result["data"]) == expected_bytes
    )

# Range Check
def range_check(video_id):
    result = fetch(
        video_url(video_id),
        byte_range=args.byte_range,
        read_size=expected_bytes + 1
    )
    print("Video Status:", result["status"])
    if result["error"]:
        print("Range Check: FAIL")
        print("Error:", result["error"])
        return False

    print("Content-Range:", result["headers"].get("Content-Range", "Not provided"))
    print("Bytes Received:", len(result["data"]))

    success = check_range_response(result)
    print("Range Check:", "PASS" if success else "FAIL")
    return success

# One Load Test Request
def send_request(number, target_url):
    result = fetch(
        target_url,
        byte_range=args.byte_range,
        read_size=expected_bytes + 1
    )
    success = not result["error"] and check_range_response(result)

    return {
        "request": number,
        "status": result["status"],
        "time_seconds": result["time"],
        "bytes_received": len(result["data"]),
        "result": "success" if success else "failed",
        "error": result["error"] or (
            None if success else "Invalid HTTP range response"
        )
    }

# Concurrent Load Test
def load_test(target_url):
    results = []
    interrupted = False
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
        futures = [
            executor.submit(send_request, i + 1, target_url)
            for i in range(args.requests)
        ]

        try:
            for future in as_completed(futures):
                results.append(future.result())
        except KeyboardInterrupt:
            interrupted = True
            for future in futures:
                future.cancel()
            print("\nLoad Test: INTERRUPTED")

    results.sort(key=lambda item: item["request"])

    for item in results:
        print(
            f"Request {item['request']} | Status: {item['status']} | "
            f"Time: {item['time_seconds']}s | "
            f"Bytes: {item['bytes_received']} | "
            f"{item['result'].upper()}"
        )
    return results, round(time.perf_counter() - start, 4), interrupted
# Create Report
def make_report(results, total_time, interrupted, video_id):
    times = sorted(item["time_seconds"] for item in results)
    success = sum(item["result"] == "success" for item in results)
    statuses = {}

    for item in results:
        status = str(item["status"]) if item["status"] is not None else "no response"
        statuses[status] = statuses.get(status, 0) + 1
    if times:
        latency = {
            "min": times[0],
            "median": round(statistics.median(times), 4),
            "p95": times[max(0, int(0.95 * len(times) + 0.999) - 1)],
            "max": times[-1]
        }
        average = round(statistics.mean(times), 4)
    else:
        latency = {"min": 0, "median": 0, "p95": 0, "max": 0}
        average = 0

    return {
        "server": args.server,
        "video_id": video_id,
        "range": args.byte_range,
        "requested_requests": args.requests,
        "completed_requests": len(results),
        "concurrency": args.concurrency,
        "timeout": args.timeout,
        "successful_requests": success,
        "failed_requests": len(results) - success,
        "average_response_time": average,
        "latency_seconds": latency,
        "throughput_requests_per_second": round(len(results) / total_time, 3) if total_time else 0,
        "status_distribution": statuses,
        "total_time_seconds": total_time,
        "interrupted": interrupted,
        "results": results
    }
# Save Report
def save_report(report):
    try:
        with open(args.output, "w", newline="", encoding="utf-8") as file:
            if args.output.lower().endswith(".json"):
                json.dump(report, file, indent=4)
            else:
                fields = [
                    "request", "status", "time_seconds",
                    "bytes_received", "result", "error"
                ]
                writer = csv.DictWriter(file, fieldnames=fields)
                writer.writeheader()
                writer.writerows(report["results"])
        print("\nReport saved to:", args.output)
    except OSError as e:
        print("Could not save report:", e)

# Main Function
def main():
    try:
        print("\n== Health Check ==")
        if not health_check():
            return 1
        
        print("\n== Catalog Check ==")
        catalog_video_id = catalog_check()
        if catalog_video_id is None:
            return 1

        video_id = args.video_id or catalog_video_id

        print("\n== Range Check ==")
        if not range_check(video_id):
            return 1

        target_url = video_url(video_id)

        print("\n== Load Test ==")
        print("Target:", target_url)
        results, total_time, interrupted = load_test(target_url)
        report = make_report(results, total_time, interrupted, video_id)
        save_report(report)

        if interrupted:
            return 130
        return 0 if report["failed_requests"] == 0 else 1

    except KeyboardInterrupt:
        print("\nProgram interrupted.")
        return 130
if __name__ == "__main__":
    sys.exit(main())