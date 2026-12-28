"""A small in-process stand-in for an S3-compatible service.

Objects live in a dictionary. The server is deliberately strict: a request
is refused unless its `Authorization: AWS4-HMAC-SHA256 ...` header is well
formed and carries the right signature, and its `x-amz-content-sha256`
matches the body that actually arrived. Chosen requests can be made to
fail, hang, drop or arrive cut short.
"""

import hashlib
import hmac
import re
import threading
import time
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit
from xml.sax.saxutils import escape

from object_store import S3Config, S3ObjectStore, authorization_header

UNRESERVED = frozenset(
    b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)
AUTHORIZATION = re.compile(
    r"AWS4-HMAC-SHA256 "
    r"Credential=(?P<key>[^/,\s]+)/(?P<date>\d{8})/(?P<region>[^/,\s]+)"
    r"/s3/aws4_request,\s*"
    r"SignedHeaders=(?P<headers>[a-z0-9;-]+),\s*"
    r"Signature=(?P<signature>[0-9a-f]{64})"
)
MAX_CLOCK_SKEW_SECONDS = 15 * 60


def aws_uri_encode(value: str, *, encode_slash: bool) -> str:
    """UriEncode() as the AWS documentation spells it out, byte by byte.

    Written separately from the client so that the two have to agree.
    """
    encoded = []
    for byte in value.encode("utf-8"):
        if byte in UNRESERVED or (byte == 0x2F and not encode_slash):
            encoded.append(chr(byte))
        else:
            encoded.append(f"%{byte:02X}")
    return "".join(encoded)


class FakeS3:
    """Serve one bucket on a free localhost port until closed."""

    def __init__(
        self,
        *,
        bucket="portal-test",
        access_key_id="FAKEACCESSKEYID",
        secret_access_key="fake/Secret+Key=for-tests",
        region="auto",
        base_path="",
    ):
        self.bucket = bucket
        self.access_key_id = access_key_id
        self.secret_access_key = secret_access_key
        self.region = region
        self.base_path = base_path
        self.objects = {}
        self.content_types = {}
        # (method, object key or "" for the bucket itself, status sent or
        # None when no answer was sent), in the order requests arrived.
        self.requests = []
        self._faults = []
        self._lock = threading.Lock()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.daemon_threads = True
        self._server.fake = self
        # The short poll keeps close() from waiting half a second each time.
        threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        ).start()

    @property
    def endpoint(self):
        return f"http://127.0.0.1:{self._server.server_address[1]}{self.base_path}"

    def config(self, **overrides):
        values = {
            "endpoint": self.endpoint,
            "bucket": self.bucket,
            "access_key_id": self.access_key_id,
            "secret_access_key": self.secret_access_key,
            "region": self.region,
        }
        values.update(overrides)
        return S3Config(**values)

    def store(self, *, transfer_timeout=5, **overrides):
        """Return a client for this server that does not linger on retries."""
        return S3ObjectStore(
            self.config(**overrides),
            connect_timeout=5,
            transfer_timeout=transfer_timeout,
            retry_pause=0,
        )

    def environment(self, **extra):
        """Return the CS_PORTAL_S3_* variables that point a server here."""
        return {
            "CS_PORTAL_S3_ENDPOINT": self.endpoint,
            "CS_PORTAL_S3_BUCKET": self.bucket,
            "CS_PORTAL_S3_ACCESS_KEY_ID": self.access_key_id,
            "CS_PORTAL_S3_SECRET_ACCESS_KEY": self.secret_access_key,
            "CS_PORTAL_S3_REGION": self.region,
            **extra,
        }

    def fail(self, method, key, *, status=500, times=1):
        """Answer matching requests with an error status instead."""
        self._add_fault(method, key, "status", status, times)

    def hang(self, method, key, *, seconds, times=1):
        """Keep matching requests waiting, then close without answering."""
        self._add_fault(method, key, "hang", seconds, times)

    def drop(self, method, key, *, times=1):
        """Close the connection of matching requests without answering."""
        self._add_fault(method, key, "hang", 0, times)

    def cut_short(self, key, *, times=1):
        """Send only half of an object's bytes, then close the connection."""
        self._add_fault("GET", key, "cut", None, times)

    def calls(self, method=None):
        """Return the (method, key) pairs seen, optionally for one method."""
        with self._lock:
            return [
                (seen, key) for seen, key, _ in self.requests
                if method is None or seen == method
            ]

    def close(self):
        self._server.shutdown()
        self._server.server_close()

    def _add_fault(self, method, key, kind, value, times):
        with self._lock:
            self._faults.append([method, key, kind, value, times])

    def _take_fault(self, method, key):
        with self._lock:
            for fault in self._faults:
                if fault[0] == method and fnmatchcase(key, fault[1]):
                    fault[4] -= 1
                    if fault[4] <= 0:
                        self._faults.remove(fault)
                    return fault[2], fault[3]
        return None, None


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self._handle()

    do_PUT = do_DELETE = do_HEAD = do_POST = do_GET

    def _handle(self):
        fake = self.server.fake
        url = urlsplit(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        location = unquote(url.path)
        self._key = ""
        if not location.startswith(fake.base_path + "/"):
            self._error(404, "NoSuchBucket", "Nothing is served at this path.")
            return
        bucket, _, key = location[len(fake.base_path) + 1:].partition("/")

        self._key = key
        kind, value = fake._take_fault(self.command, key)
        if kind == "hang":
            self._record(None)
            time.sleep(value)
            self.close_connection = True
            return
        if kind == "status":
            self._error(value, "InternalError", "We encountered an internal error.")
            return

        refusal = self._refusal(url, body)
        if refusal is not None:
            self._error(*refusal)
            return
        if bucket != fake.bucket:
            self._error(404, "NoSuchBucket", "The specified bucket does not exist.")
            return

        query = dict(parse_qsl(url.query, keep_blank_values=True))
        if self.command == "GET" and not key:
            if query.get("list-type") != "2":
                self._error(400, "InvalidRequest", "Only ListObjectsV2 is served.")
                return
            self._list(query)
        elif self.command == "GET":
            with fake._lock:
                content = fake.objects.get(key)
                content_type = fake.content_types.get(key, "binary/octet-stream")
            if content is None:
                self._error(404, "NoSuchKey", "The specified key does not exist.")
            elif kind == "cut":
                self._record(200)
                self.send_response(200)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content[: len(content) // 2])
                self.close_connection = True
            else:
                self._answer(200, content, content_type)
        elif self.command == "PUT" and key:
            with fake._lock:
                fake.objects[key] = body
                fake.content_types[key] = self.headers.get("Content-Type", "")
            self._answer(200)
        elif self.command == "DELETE" and key:
            with fake._lock:
                fake.objects.pop(key, None)
                fake.content_types.pop(key, None)
            self._answer(204)
        else:
            self._error(405, "MethodNotAllowed", "This fake does not serve that.")

    def _refusal(self, url, body):
        """Return (status, code, message) for a request S3 would not accept."""
        fake = self.server.fake
        match = AUTHORIZATION.fullmatch(self.headers.get("Authorization", ""))
        if match is None:
            return 403, "AccessDenied", "The Authorization header is missing or malformed."
        if match["key"] != fake.access_key_id:
            return 403, "InvalidAccessKeyId", "The access key ID does not exist."
        timestamp = self.headers.get("x-amz-date", "")
        try:
            sent = datetime.strptime(timestamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            return 403, "AccessDenied", "x-amz-date is missing or malformed."
        if abs((datetime.now(timezone.utc) - sent).total_seconds()) > MAX_CLOCK_SKEW_SECONDS:
            return 403, "RequestTimeTooSkewed", "The request time is too far from the server time."
        signed = match["headers"].split(";")
        if (
            match["date"] != timestamp[:8]
            or match["region"] != fake.region
            or not {"host", "x-amz-content-sha256", "x-amz-date"} <= set(signed)
            or any(self.headers.get(name) is None for name in signed)
        ):
            return 403, "AuthorizationHeaderMalformed", "The credential scope or the signed headers are wrong."
        payload_hash = self.headers["x-amz-content-sha256"]
        if payload_hash != hashlib.sha256(body).hexdigest():
            return 400, "XAmzContentSHA256Mismatch", "x-amz-content-sha256 does not match the body."
        # The request is canonicalised again from what arrived on the wire,
        # as a real service does, rather than trusting how it was sent.
        expected = authorization_header(
            method=self.command,
            path=aws_uri_encode(unquote(url.path), encode_slash=False),
            query=dict(parse_qsl(url.query, keep_blank_values=True)),
            headers={name: self.headers[name] for name in signed},
            payload_hash=payload_hash,
            access_key_id=fake.access_key_id,
            secret_access_key=fake.secret_access_key,
            region=fake.region,
            timestamp=timestamp,
        )
        if not hmac.compare_digest(expected.rsplit("=", 1)[1], match["signature"]):
            return (
                403,
                "SignatureDoesNotMatch",
                "The request signature we calculated does not match the signature you provided.",
            )
        return None

    def _list(self, query):
        fake = self.server.fake
        prefix = query.get("prefix", "")
        limit = int(query.get("max-keys", "1000"))
        with fake._lock:
            keys = sorted(key for key in fake.objects if key.startswith(prefix))
        contents = "".join(
            f"<Contents><Key>{escape(key)}</Key></Contents>" for key in keys[:limit]
        )
        self._answer(
            200,
            (
                '<?xml version="1.0" encoding="UTF-8"?><ListBucketResult>'
                f"<Name>{fake.bucket}</Name><Prefix>{escape(prefix)}</Prefix>"
                f"<KeyCount>{min(len(keys), limit)}</KeyCount>{contents}"
                "</ListBucketResult>"
            ).encode("utf-8"),
            "application/xml",
        )

    def _error(self, status, code, message):
        self._answer(
            status,
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                f"<Error><Code>{code}</Code><Message>{message}</Message></Error>"
            ).encode("utf-8"),
            "application/xml",
        )

    def _answer(self, status, body=b"", content_type=None):
        self._record(status)
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _record(self, status):
        fake = self.server.fake
        with fake._lock:
            fake.requests.append((self.command, self._key, status))
