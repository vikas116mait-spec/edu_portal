"""Keep the portal's data in an S3-compatible bucket, standard library only.

A free host wipes its disk on every restart. When the CS_PORTAL_S3_*
variables are set, the bucket is the source of truth and the local disk is
a cache: every write goes to the bucket first, and a file the disk has lost
is fetched back when it is next needed. Any service that accepts path-style
requests signed with AWS Signature Version 4 can be used (Cloudflare R2,
Supabase Storage, Backblaze B2, MinIO, AWS S3).
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import io
import ipaddress
import logging
import os
import re
import ssl
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, NamedTuple
from urllib.parse import quote, unquote, urlsplit
from uuid import UUID

LOGGER = logging.getLogger(__name__)

CATALOG_KEY = "catalog.json"
TEACHERS_KEY = "teachers.json"
# Page texts for searching. The same name is used for the bucket key and
# for the local file, which lives in the upload directory.
TEXT_INDEX_KEY = "search-index.json"
JSON_CONTENT_TYPE = "application/json"
PDF_CONTENT_TYPE = "application/pdf"
# Covers are only ever read back by this server, which looks at the bytes
# to tell the picture format.
COVER_CONTENT_TYPE = "application/octet-stream"
COVER_FILE_PATTERN = re.compile(
    r"(?P<id>[0-9a-f-]{36})\.(?P<version>[0-9a-f]{12})\.cover"
)
# Opening a connection gets a short deadline. Once it is open, the second
# limit is on how long a transfer may stall, not on how long it may take:
# bodies travel in pieces and every piece gets the whole limit.
CONNECT_TIMEOUT_SECONDS = 10
TRANSFER_TIMEOUT_SECONDS = 30
RETRY_PAUSE_SECONDS = 0.5
TRANSFER_CHUNK_BYTES = 256 * 1024
MAX_ERROR_BODY_BYTES = 64 * 1024
USER_AGENT = "portal-object-store/1 (python http.client)"
_REQUIRED_VARIABLES = {
    "endpoint": "CS_PORTAL_S3_ENDPOINT",
    "bucket": "CS_PORTAL_S3_BUCKET",
    "access_key_id": "CS_PORTAL_S3_ACCESS_KEY_ID",
    "secret_access_key": "CS_PORTAL_S3_SECRET_ACCESS_KEY",
}
_CREDENTIAL_HINT = (
    "Check the access key ID, the secret access key and "
    "CS_PORTAL_S3_REGION, and that the key may read, write, delete and "
    "list in this bucket."
)
_CHECK_HINTS = {
    None: "Check CS_PORTAL_S3_ENDPOINT and that the service is reachable.",
    301: "Check CS_PORTAL_S3_ENDPOINT and CS_PORTAL_S3_REGION.",
    307: "Check CS_PORTAL_S3_ENDPOINT and CS_PORTAL_S3_REGION.",
    400: "Check CS_PORTAL_S3_ENDPOINT and CS_PORTAL_S3_REGION.",
    401: _CREDENTIAL_HINT,
    403: _CREDENTIAL_HINT,
    404: "Check CS_PORTAL_S3_BUCKET and CS_PORTAL_S3_ENDPOINT.",
}


class ObjectStoreError(OSError):
    """The bucket refused a request or could not be reached.

    It is an OSError so that code already prepared for a failing disk
    treats a failing bucket the same way.
    """

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def document_key(material_id: str) -> str:
    """Return the bucket key of an uploaded PDF.

    Other files that belong to a document get a helper like this one next
    to it, so every key is spelled in one place.
    """
    return f"documents/{material_id}.pdf"


def cover_key(material_id: str, version: str) -> str:
    """Return the bucket key of one version of a document's cover picture."""
    return f"covers/{material_id}/{version}"


def uri_encode(value: str, *, keep_slash: bool = True) -> str:
    """Percent-encode text the way Signature Version 4 requires.

    Only A-Z, a-z, 0-9, "-", ".", "_" and "~" stay as they are; a space
    becomes %20, never "+". The slash is kept in object keys and encoded
    in query strings.
    """
    return quote(value, safe="/" if keep_slash else "")


def canonical_query(query: Mapping[str, str]) -> str:
    """Return query parameters encoded and sorted as they are signed."""
    return "&".join(
        f"{name}={value}"
        for name, value in sorted(
            (
                uri_encode(name, keep_slash=False),
                uri_encode(value, keep_slash=False),
            )
            for name, value in query.items()
        )
    )


def authorization_header(
    *,
    method: str,
    path: str,
    query: Mapping[str, str],
    headers: Mapping[str, str],
    payload_hash: str,
    access_key_id: str,
    secret_access_key: str,
    region: str,
    timestamp: str,
    service: str = "s3",
) -> str:
    """Return the AWS Signature Version 4 `Authorization` header value.

    `path` is the request path exactly as it is sent (already
    percent-encoded), every header given is signed, and `timestamp` is the
    `x-amz-date` value, such as 20130524T000000Z.
    """
    canonical_headers = {
        name.lower(): " ".join(value.split())
        for name, value in headers.items()
    }
    signed_headers = ";".join(sorted(canonical_headers))
    canonical_request = "\n".join((
        method,
        path,
        canonical_query(query),
        "".join(
            f"{name}:{canonical_headers[name]}\n"
            for name in sorted(canonical_headers)
        ),
        signed_headers,
        payload_hash,
    ))
    date = timestamp[:8]
    scope = f"{date}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join((
        "AWS4-HMAC-SHA256",
        timestamp,
        scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ))
    key = f"AWS4{secret_access_key}".encode("utf-8")
    for part in (date, region, service, "aws4_request"):
        key = hmac.new(key, part.encode("utf-8"), hashlib.sha256).digest()
    signature = hmac.new(
        key, string_to_sign.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return (
        f"AWS4-HMAC-SHA256 Credential={access_key_id}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )


class _Endpoint(NamedTuple):
    secure: bool
    host: str
    port: int
    host_header: str
    base_path: str

    @property
    def url(self) -> str:
        scheme = "https" if self.secure else "http"
        return f"{scheme}://{self.host_header}{self.base_path}"


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _parse_endpoint(endpoint: str) -> _Endpoint:
    """Split an endpoint URL into the parts a request needs."""
    parts = urlsplit(endpoint.strip())
    host = parts.hostname
    try:
        port = parts.port
    except ValueError:
        host = None
    if (
        parts.scheme not in {"http", "https"}
        or not host
        or parts.query
        or parts.fragment
        or parts.username is not None
        or parts.password is not None
    ):
        raise ValueError(
            "CS_PORTAL_S3_ENDPOINT must be a plain URL such as "
            "https://<account>.r2.cloudflarestorage.com, without a query "
            "string or credentials."
        )
    secure = parts.scheme == "https"
    # The key pair and every document travel over this connection.
    if not secure and not _is_loopback(host):
        raise ValueError(
            "CS_PORTAL_S3_ENDPOINT must use https:// (plain http:// is "
            "only accepted for a server on this machine)."
        )
    default_port = 443 if secure else 80
    port = port or default_port
    # The Host header is signed, so it is spelled the way clients send it:
    # brackets around an IPv6 address and no port when it is the default.
    host_header = f"[{host}]" if ":" in host else host
    if port != default_port:
        host_header = f"{host_header}:{port}"
    # Some services serve S3 below a path (Supabase: /storage/v1/s3).
    base_path = uri_encode(unquote(parts.path.rstrip("/")))
    return _Endpoint(secure, host, port, host_header, base_path)


@dataclass(frozen=True)
class S3Config:
    """Where the bucket is and the key pair that may use it."""

    endpoint: str
    bucket: str
    access_key_id: str
    secret_access_key: str = field(repr=False)
    region: str = "auto"
    prefix: str = ""

    def __post_init__(self) -> None:
        endpoint = _parse_endpoint(self.endpoint)
        if not self.bucket or "/" in self.bucket:
            raise ValueError(
                "CS_PORTAL_S3_BUCKET must be a bucket name, not a path."
            )
        if not re.fullmatch(r"[A-Za-z0-9._-]+", self.region):
            raise ValueError(
                "CS_PORTAL_S3_REGION must be a region name such as auto "
                "or ap-south-1."
            )
        # Keys never start with "/" or contain "//", whatever was typed.
        segments = [
            segment for segment in self.prefix.strip().split("/") if segment
        ]
        if any(segment in {".", ".."} for segment in segments):
            raise ValueError(
                'CS_PORTAL_S3_PREFIX must not contain "." or ".." parts.'
            )
        object.__setattr__(self, "endpoint", endpoint.url)
        object.__setattr__(
            self, "prefix", "".join(f"{segment}/" for segment in segments)
        )

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> S3Config | None:
        """Read the CS_PORTAL_S3_* variables; None means store locally."""
        values = {
            name: environ.get(variable, "").strip()
            for name, variable in _REQUIRED_VARIABLES.items()
        }
        if not any(values.values()):
            return None
        missing = [
            _REQUIRED_VARIABLES[name]
            for name, value in values.items()
            if not value
        ]
        if missing:
            raise RuntimeError(
                "S3 storage is only partly configured. Also set "
                f"{', '.join(missing)}, or clear every CS_PORTAL_S3_* "
                "variable to keep uploads on the local disk."
            )
        try:
            return cls(
                **values,
                region=environ.get("CS_PORTAL_S3_REGION", "").strip()
                or "auto",
                prefix=environ.get("CS_PORTAL_S3_PREFIX", ""),
            )
        except ValueError as error:
            raise RuntimeError(str(error)) from error


def _one_line(text: str, limit: int = 300) -> str:
    """Make text from the network safe to put in a one-line log entry."""
    printable = "".join(
        character if character.isprintable() else " " for character in text
    )
    return " ".join(printable.split())[:limit]


def _error_details(body: bytes) -> str:
    """Pull the S3 error code and message out of an XML error answer."""
    text = body.decode("utf-8", "replace")
    found = (
        re.search(rf"<{tag}>([^<]+)</{tag}>", text)
        for tag in ("Code", "Message")
    )
    return _one_line(": ".join(match.group(1) for match in found if match))


class S3ObjectStore:
    """Put, get and delete objects in one bucket."""

    def __init__(
        self,
        config: S3Config,
        *,
        connect_timeout: float = CONNECT_TIMEOUT_SECONDS,
        transfer_timeout: float = TRANSFER_TIMEOUT_SECONDS,
        retry_pause: float = RETRY_PAUSE_SECONDS,
    ) -> None:
        self._config = config
        self._endpoint = _parse_endpoint(config.endpoint)
        # Path-style addresses work on every service this targets and need
        # no DNS name or certificate per bucket.
        self._bucket_path = (
            f"{self._endpoint.base_path}/{uri_encode(config.bucket)}"
        )
        self._connect_timeout = connect_timeout
        self._transfer_timeout = transfer_timeout
        self._retry_pause = retry_pause
        self._tls = (
            ssl.create_default_context() if self._endpoint.secure else None
        )

    @property
    def description(self) -> str:
        """Name the bucket for start-up and error messages."""
        return f'S3 bucket "{self._config.bucket}" at {self._endpoint.host}'

    def check(self) -> None:
        """Prove that the endpoint, the key pair and the bucket work.

        One small listing request exercises all three. It also needs the
        list permission, without which some services answer "forbidden"
        instead of "not found" for an object that does not exist.
        """
        query = {"list-type": "2", "max-keys": "1"}
        if self._config.prefix:
            query["prefix"] = self._config.prefix
        try:
            self._request("GET", query=query)
        except ObjectStoreError as error:
            hint = _CHECK_HINTS.get(error.status, "")
            raise ObjectStoreError(
                f"{str(error).rstrip('.')}. {hint}".rstrip(), error.status
            ) from None

    def put(self, key: str, content: bytes, content_type: str) -> None:
        """Store an object, replacing whatever the key held before."""
        self._request("PUT", key, body=content, content_type=content_type)

    def get(self, key: str) -> bytes | None:
        """Return an object's content, or None when it does not exist."""
        return self._request("GET", key, missing_ok=True)

    def download(self, key: str, destination: Path) -> bool:
        """Copy an object into a file; False when it does not exist.

        The bytes are streamed to a temporary file beside the destination,
        which then replaces it in one step, so nothing ever reads half a
        file. The file is private to the server's user.
        """
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.",
            suffix=".tmp",
            dir=destination.parent,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as output:
                found = self._request(
                    "GET", key, missing_ok=True, sink=output
                ) is not None
                if found:
                    output.flush()
                    os.fsync(output.fileno())
            if found:
                os.replace(temporary, destination)
            return found
        finally:
            temporary.unlink(missing_ok=True)

    def delete(self, key: str) -> None:
        """Remove an object; one that is already gone counts as removed."""
        self._request("DELETE", key, missing_ok=True)

    def undo_put(
        self, key: str, previous: bytes | None, content_type: str
    ) -> None:
        """Put an object back the way it was after a later step failed.

        `previous` is the content to restore, or None when the object did
        not exist before. This is a best effort: a failure here is logged
        rather than raised, so the error that led to the undo is the one
        that gets reported.
        """
        try:
            if previous is None:
                self.delete(key)
            else:
                self.put(key, previous, content_type)
        except OSError as error:
            LOGGER.error(
                "Could not undo the change to %s in the bucket: %s",
                key,
                error,
            )

    def _request(
        self,
        method: str,
        key: str | None = None,
        *,
        query: Mapping[str, str] | None = None,
        body: bytes = b"",
        content_type: str | None = None,
        missing_ok: bool = False,
        sink: BinaryIO | None = None,
    ) -> bytes | None:
        """Send one signed request and return the body of its answer.

        None means the object does not exist (only with `missing_ok`).
        With a `sink` the body is written there instead of returned. A
        connection problem or a 5xx answer is tried once more after a
        short pause; every request made here is safe to repeat.
        """
        path = self._bucket_path
        action = f"Listing {self.description}"
        if key is not None:
            path = f"{path}/{uri_encode(self._config.prefix + key)}"
            action = f"S3 {method} {key}"
        payload_hash = hashlib.sha256(body).hexdigest()
        status: int | None = None
        problem = ""
        for attempt in range(2):
            if attempt:
                time.sleep(self._retry_pause)
            try:
                status, answer = self._send(
                    method,
                    path,
                    query or {},
                    body,
                    content_type,
                    payload_hash,
                    sink,
                )
            except (OSError, http.client.HTTPException) as error:
                status = None
                problem = _one_line(str(error)) or type(error).__name__
                continue
            if 200 <= status < 300:
                return answer
            details = _error_details(answer)
            # A missing bucket is a set-up mistake, not a missing object.
            if status == 404 and missing_ok and "NoSuchBucket" not in details:
                return None
            problem = f"{status} {details}".rstrip()
            if status < 500:
                break
        raise ObjectStoreError(f"{action} failed: {problem}", status)

    def _send(
        self,
        method: str,
        path: str,
        query: Mapping[str, str],
        body: bytes,
        content_type: str | None,
        payload_hash: str,
        sink: BinaryIO | None,
    ) -> tuple[int, bytes]:
        headers = {
            "Host": self._endpoint.host_header,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()),
        }
        if content_type:
            headers["Content-Type"] = content_type
        headers["Authorization"] = authorization_header(
            method=method,
            path=path,
            query=query,
            headers=headers,
            payload_hash=payload_hash,
            access_key_id=self._config.access_key_id,
            secret_access_key=self._config.secret_access_key,
            region=self._config.region,
            timestamp=headers["x-amz-date"],
        )
        # Added after signing: these are not part of the signature.
        headers["User-Agent"] = USER_AGENT
        if body:
            # The body is handed over as a stream so that it is sent in
            # pieces. Stating its length keeps http.client from switching
            # to chunked encoding, which S3 does not accept here.
            headers["Content-Length"] = str(len(body))
        query_string = canonical_query(query)
        target = f"{path}?{query_string}" if query_string else path
        connection = self._connect()
        try:
            connection.request(
                method,
                target,
                body=io.BytesIO(body) if body else None,
                headers=headers,
            )
            response = connection.getresponse()
            succeeded = 200 <= response.status < 300
            if succeeded and sink is not None:
                self._stream(response, sink)
                return response.status, b""
            return response.status, response.read(
                None if succeeded else MAX_ERROR_BODY_BYTES
            )
        finally:
            connection.close()

    def _connect(self) -> http.client.HTTPConnection:
        endpoint = self._endpoint
        if endpoint.secure:
            connection: http.client.HTTPConnection = (
                http.client.HTTPSConnection(
                    endpoint.host,
                    endpoint.port,
                    timeout=self._connect_timeout,
                    blocksize=TRANSFER_CHUNK_BYTES,
                    context=self._tls,
                )
            )
        else:
            connection = http.client.HTTPConnection(
                endpoint.host,
                endpoint.port,
                timeout=self._connect_timeout,
                blocksize=TRANSFER_CHUNK_BYTES,
            )
        try:
            connection.connect()
            connection.sock.settimeout(self._transfer_timeout)
        except BaseException:
            connection.close()
            raise
        return connection

    @staticmethod
    def _stream(response: http.client.HTTPResponse, sink: BinaryIO) -> None:
        # A second attempt starts the file again from the beginning.
        sink.seek(0)
        sink.truncate()
        declared = response.getheader("Content-Length", "")
        received = 0
        while chunk := response.read(TRANSFER_CHUNK_BYTES):
            sink.write(chunk)
            received += len(chunk)
        # Reading in pieces does not notice a connection that closed
        # early, and a cut-off file must never be kept as the document.
        if declared.isdigit() and received != int(declared):
            raise ConnectionError(
                f"the download stopped after {received} of {declared} bytes"
            )


def _is_document_id(name: str) -> bool:
    try:
        return str(UUID(name)) == name
    except ValueError:
        return False


def sync_at_startup(
    store: S3ObjectStore,
    *,
    catalog_path: Path,
    teachers_path: Path,
    upload_dir: Path,
) -> dict[str, str]:
    """Line the local files up with the bucket before the portal loads them.

    The bucket wins: its catalog and teacher accounts replace the local
    files. A local file the bucket does not have yet is uploaded instead,
    which moves an existing installation into the bucket the first time.
    PDFs and cover pictures are not fetched here; each one is restored
    when it is first opened. The page texts used for searching travel with
    the catalog. Returns "restored", "uploaded" or "absent" for "catalog"
    and "teachers".
    """
    outcome = {}
    text_index_path = upload_dir / TEXT_INDEX_KEY
    if store.download(CATALOG_KEY, catalog_path):
        # Without this file searching inside documents finds nothing, so
        # one left over from an older catalog is not kept either.
        if not store.download(TEXT_INDEX_KEY, text_index_path):
            text_index_path.unlink(missing_ok=True)
        outcome["catalog"] = "restored"
    elif catalog_path.is_file():
        # The PDFs go up before the catalog that lists them. If this stops
        # halfway the bucket still has no catalog, so the next start does
        # the move again instead of trusting a half-filled bucket.
        for pdf_path in sorted(upload_dir.glob("*.pdf")):
            if _is_document_id(pdf_path.stem):
                store.put(
                    document_key(pdf_path.stem),
                    pdf_path.read_bytes(),
                    PDF_CONTENT_TYPE,
                )
        for cover_path in sorted(upload_dir.glob("*.cover")):
            named = COVER_FILE_PATTERN.fullmatch(cover_path.name)
            if named and _is_document_id(named["id"]):
                store.put(
                    cover_key(named["id"], named["version"]),
                    cover_path.read_bytes(),
                    COVER_CONTENT_TYPE,
                )
        if text_index_path.is_file():
            store.put(
                TEXT_INDEX_KEY, text_index_path.read_bytes(), JSON_CONTENT_TYPE
            )
        store.put(CATALOG_KEY, catalog_path.read_bytes(), JSON_CONTENT_TYPE)
        outcome["catalog"] = "uploaded"
    else:
        outcome["catalog"] = "absent"

    if store.download(TEACHERS_KEY, teachers_path):
        outcome["teachers"] = "restored"
    elif teachers_path.is_file():
        store.put(
            TEACHERS_KEY, teachers_path.read_bytes(), JSON_CONTENT_TYPE
        )
        outcome["teachers"] = "uploaded"
    else:
        outcome["teachers"] = "absent"
    return outcome
