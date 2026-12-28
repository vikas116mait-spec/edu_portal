"""The S3 client: request signing, configuration, and the calls it makes."""

import hashlib
import http.client
import os
import shutil
import socket
import stat
import tempfile
import time
import unittest
from pathlib import Path

from object_store import (
    ObjectStoreError,
    S3Config,
    S3ObjectStore,
    authorization_header,
    canonical_query,
    document_key,
    uri_encode,
)
from tests.fake_s3 import FakeS3, aws_uri_encode

# The worked examples of "Signature Calculations for the Authorization
# Header: Transferring Payload in a Single Chunk (AWS Signature Version 4)":
# https://docs.aws.amazon.com/AmazonS3/latest/developerguide/sig-v4-header-based-auth.html
# Every key, header, hash and signature below is copied from that page.
AWS_ACCESS_KEY_ID = "AKIAIOSFODNN7EXAMPLE"
AWS_SECRET_ACCESS_KEY = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
AWS_HOST = "examplebucket.s3.amazonaws.com"
AWS_TIMESTAMP = "20130524T000000Z"
EMPTY_BODY_HASH = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
PUT_BODY = b"Welcome to Amazon S3."
PUT_BODY_HASH = "44ce7dd67c959e0d3524ffac1771dfbba87d2b6b4b4e99e42034a8b803f8b072"

COMPLETE = {
    "CS_PORTAL_S3_ENDPOINT": "https://account.r2.cloudflarestorage.com",
    "CS_PORTAL_S3_BUCKET": "portal",
    "CS_PORTAL_S3_ACCESS_KEY_ID": "key-id",
    "CS_PORTAL_S3_SECRET_ACCESS_KEY": "very-secret-value",
}


class SignatureTests(unittest.TestCase):
    def sign(self, method, path, payload_hash, *, query=None, headers=None):
        return authorization_header(
            method=method,
            path=path,
            query=query or {},
            headers={
                "Host": AWS_HOST,
                "x-amz-content-sha256": payload_hash,
                "x-amz-date": AWS_TIMESTAMP,
                **(headers or {}),
            },
            payload_hash=payload_hash,
            access_key_id=AWS_ACCESS_KEY_ID,
            secret_access_key=AWS_SECRET_ACCESS_KEY,
            region="us-east-1",
            timestamp=AWS_TIMESTAMP,
        )

    def assert_header(self, header, signed_headers, signature):
        # The page prints the header with no space after the commas. This
        # client adds one; the value is otherwise identical.
        self.assertEqual(
            header.replace(", ", ","),
            "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/"
            f"us-east-1/s3/aws4_request,SignedHeaders={signed_headers},"
            f"Signature={signature}",
        )

    def test_aws_example_get_object(self):
        # The page sends "Range: bytes=0-9 " with a trailing space, which
        # has to be trimmed before it is signed.
        header = self.sign(
            "GET", "/test.txt", EMPTY_BODY_HASH, headers={"Range": "bytes=0-9 "}
        )
        self.assert_header(
            header,
            "host;range;x-amz-content-sha256;x-amz-date",
            "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41",
        )

    def test_aws_example_put_object(self):
        self.assertEqual(hashlib.sha256(PUT_BODY).hexdigest(), PUT_BODY_HASH)
        path = uri_encode("/test$file.text")
        self.assertEqual(path, "/test%24file.text")
        header = self.sign("PUT", path, PUT_BODY_HASH, headers={
            "Date": "Fri, 24 May 2013 00:00:00 GMT",
            "x-amz-storage-class": "REDUCED_REDUNDANCY",
        })
        self.assert_header(
            header,
            "date;host;x-amz-content-sha256;x-amz-date;x-amz-storage-class",
            "98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd",
        )

    def test_aws_example_get_bucket_lifecycle(self):
        header = self.sign("GET", "/", EMPTY_BODY_HASH, query={"lifecycle": ""})
        self.assert_header(
            header,
            "host;x-amz-content-sha256;x-amz-date",
            "fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543",
        )

    def test_aws_example_list_objects(self):
        # Given out of order: parameters are sorted before they are signed.
        header = self.sign(
            "GET", "/", EMPTY_BODY_HASH, query={"prefix": "J", "max-keys": "2"}
        )
        self.assert_header(
            header,
            "host;x-amz-content-sha256;x-amz-date",
            "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7",
        )


class EncodingTests(unittest.TestCase):
    def test_only_unreserved_characters_stay_as_they_are(self):
        self.assertEqual(uri_encode("A-z_0.9~"), "A-z_0.9~")
        self.assertEqual(uri_encode("a b+c/d"), "a%20b%2Bc/d")
        self.assertEqual(uri_encode("a b+c/d", keep_slash=False), "a%20b%2Bc%2Fd")
        self.assertEqual(uri_encode("ünï"), "%C3%BCn%C3%AF")
        self.assertEqual(uri_encode("50%"), "50%25")

    def test_agrees_with_the_rules_written_out_byte_by_byte(self):
        samples = (
            "".join(chr(code) for code in range(0x20, 0x7F)),
            "my portal+data/v 1/documents/a b+c.pdf",
            "ünï cödé/日本語/😀",
            "100%/already%20encoded",
            "tab\there",
        )
        for sample in samples:
            for keep_slash in (True, False):
                with self.subTest(sample=sample, keep_slash=keep_slash):
                    self.assertEqual(
                        uri_encode(sample, keep_slash=keep_slash),
                        aws_uri_encode(sample, encode_slash=not keep_slash),
                    )

    def test_query_is_sorted_and_encoded(self):
        self.assertEqual(
            canonical_query({"prefix": "my portal+data/", "list-type": "2"}),
            "list-type=2&prefix=my%20portal%2Bdata%2F",
        )

    def test_document_key(self):
        self.assertEqual(document_key("0a1b"), "documents/0a1b.pdf")


class ConfigurationTests(unittest.TestCase):
    def test_no_variables_means_local_storage(self):
        self.assertIsNone(S3Config.from_env({}))
        # A hosting dashboard may leave an unused variable set to nothing.
        self.assertIsNone(S3Config.from_env({name: "  " for name in COMPLETE}))
        self.assertIsNone(S3Config.from_env({
            "CS_PORTAL_S3_REGION": "auto", "CS_PORTAL_S3_PREFIX": "portal",
        }))

    def test_required_variables_are_enough(self):
        config = S3Config.from_env(COMPLETE)
        self.assertEqual(
            (config.endpoint, config.bucket, config.access_key_id,
             config.secret_access_key, config.region, config.prefix),
            ("https://account.r2.cloudflarestorage.com", "portal", "key-id",
             "very-secret-value", "auto", ""),
        )

    def test_region_and_prefix_are_optional_extras(self):
        config = S3Config.from_env({
            **COMPLETE,
            "CS_PORTAL_S3_REGION": " ap-south-1 ",
            "CS_PORTAL_S3_PREFIX": "/college//portal/",
        })
        # A key must never start with "/" or contain "//".
        self.assertEqual((config.region, config.prefix), ("ap-south-1", "college/portal/"))

    def test_partial_configuration_names_what_is_missing(self):
        for missing in COMPLETE:
            environ = {name: value for name, value in COMPLETE.items() if name != missing}
            with self.subTest(missing=missing):
                with self.assertRaises(RuntimeError) as caught:
                    S3Config.from_env(environ)
                message = str(caught.exception)
                self.assertIn(missing, message)
                for present in environ:
                    self.assertNotIn(present, message)
                self.assertNotIn("very-secret-value", message)

        with self.assertRaises(RuntimeError) as caught:
            S3Config.from_env({"CS_PORTAL_S3_BUCKET": "portal"})
        for name in COMPLETE:
            if name != "CS_PORTAL_S3_BUCKET":
                self.assertIn(name, str(caught.exception))

    def test_endpoint_must_be_https_unless_it_is_this_machine(self):
        for endpoint in (
            "http://storage.example.com",
            "http://192.0.2.10:9000",
            "http://localhost.example.com",
        ):
            with self.subTest(endpoint=endpoint):
                with self.assertRaisesRegex(RuntimeError, "https://"):
                    S3Config.from_env({**COMPLETE, "CS_PORTAL_S3_ENDPOINT": endpoint})
        for endpoint in (
            "http://127.0.0.1:9000",
            "http://localhost:9000",
            "http://[::1]:9000",
        ):
            with self.subTest(endpoint=endpoint):
                config = S3Config.from_env({**COMPLETE, "CS_PORTAL_S3_ENDPOINT": endpoint})
                self.assertEqual(config.endpoint, endpoint)

    def test_endpoint_must_be_a_plain_url(self):
        for endpoint in (
            "account.r2.cloudflarestorage.com",
            "ftp://storage.example.com",
            "https://",
            "https://storage.example.com/?versionId=1",
            "https://storage.example.com/#top",
            "https://key-id:very-secret-value@storage.example.com",
            "https://storage.example.com:https",
        ):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(RuntimeError) as caught:
                    S3Config.from_env({**COMPLETE, "CS_PORTAL_S3_ENDPOINT": endpoint})
                self.assertIn("CS_PORTAL_S3_ENDPOINT", str(caught.exception))
                self.assertNotIn("very-secret-value", str(caught.exception))

    def test_endpoint_may_serve_s3_below_a_path(self):
        config = S3Config.from_env({
            **COMPLETE,
            "CS_PORTAL_S3_ENDPOINT": "https://Project.Storage.Supabase.co:443/storage/v1/s3/",
        })
        self.assertEqual(
            config.endpoint, "https://project.storage.supabase.co/storage/v1/s3"
        )

    def test_bucket_region_and_prefix_are_checked(self):
        for name, value in (
            ("CS_PORTAL_S3_BUCKET", "portal/uploads"),
            ("CS_PORTAL_S3_REGION", "ap south 1"),
            ("CS_PORTAL_S3_PREFIX", "portal/../another"),
        ):
            with self.subTest(name=name):
                with self.assertRaisesRegex(RuntimeError, name):
                    S3Config.from_env({**COMPLETE, name: value})

    def test_secret_stays_out_of_the_printed_form(self):
        self.assertNotIn("very-secret-value", repr(S3Config.from_env(COMPLETE)))


class ObjectStoreTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeS3()
        self.addCleanup(self.fake.close)
        self.store = self.fake.store()
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory)

    def test_put_get_and_delete(self):
        self.store.put("documents/a.pdf", b"content", "application/pdf")
        self.assertEqual(self.fake.objects, {"documents/a.pdf": b"content"})
        self.assertEqual(self.fake.content_types["documents/a.pdf"], "application/pdf")
        self.assertEqual(self.store.get("documents/a.pdf"), b"content")

        self.store.delete("documents/a.pdf")
        self.assertEqual(self.fake.objects, {})
        self.assertIsNone(self.store.get("documents/a.pdf"))
        # Removing what is already gone succeeds, so a delete can be repeated.
        self.store.delete("documents/a.pdf")

    def test_bodies_larger_than_one_piece_arrive_whole(self):
        content = bytes(range(256)) * 5000 + b"tail"
        self.store.put("big.bin", content, "application/octet-stream")
        self.assertEqual(self.fake.objects["big.bin"], content)
        self.assertEqual(self.store.get("big.bin"), content)
        self.assertTrue(self.store.download("big.bin", self.directory / "big.bin"))
        self.assertEqual((self.directory / "big.bin").read_bytes(), content)

    def test_download_writes_a_private_file_in_one_step(self):
        self.fake.objects["teachers.json"] = b'{"teachers": []}'
        destination = self.directory / "data" / "teachers.json"
        self.assertTrue(self.store.download("teachers.json", destination))
        self.assertEqual(destination.read_bytes(), b'{"teachers": []}')
        self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o600)
        self.assertEqual(os.listdir(destination.parent), ["teachers.json"])

    def test_download_of_a_missing_object_leaves_the_disk_alone(self):
        destination = self.directory / "catalog.json"
        self.assertFalse(self.store.download("catalog.json", destination))
        self.assertEqual(os.listdir(self.directory), [])
        destination.write_bytes(b"local copy")
        self.assertFalse(self.store.download("catalog.json", destination))
        self.assertEqual(destination.read_bytes(), b"local copy")
        self.assertEqual(os.listdir(self.directory), ["catalog.json"])

    def test_check_accepts_a_working_bucket(self):
        self.store.check()
        self.fake.store(prefix="college/portal").check()
        self.assertEqual(self.fake.requests, [("GET", "", 200)] * 2)

    def test_check_says_what_to_fix(self):
        cases = (
            ({"secret_access_key": "not-the-right-secret"}, 403, "secret access key"),
            ({"access_key_id": "SOMEONEELSE"}, 403, "access key ID"),
            ({"region": "eu-west-1"}, 403, "CS_PORTAL_S3_REGION"),
            ({"bucket": "another-bucket"}, 404, "CS_PORTAL_S3_BUCKET"),
        )
        for overrides, status, hint in cases:
            with self.subTest(**overrides):
                with self.assertRaises(ObjectStoreError) as caught:
                    self.fake.store(**overrides).check()
                message = str(caught.exception)
                self.assertEqual(caught.exception.status, status)
                self.assertIn(hint, message)
                self.assertNotIn(self.fake.secret_access_key, message)
                self.assertNotIn("not-the-right-secret", message)
                self.assertNotIn("\n", message)

    def test_check_reports_an_endpoint_that_does_not_answer(self):
        with socket.socket() as unused:
            # Bound but not listening, so a connection is refused at once.
            unused.bind(("127.0.0.1", 0))
            endpoint = f"http://127.0.0.1:{unused.getsockname()[1]}"
            store = self.fake.store(endpoint=endpoint)
            with self.assertRaises(ObjectStoreError) as caught:
                store.check()
        self.assertIsNone(caught.exception.status)
        self.assertIn("CS_PORTAL_S3_ENDPOINT", str(caught.exception))
        self.assertEqual(self.fake.requests, [])

    def test_server_error_is_tried_once_more(self):
        self.fake.fail("PUT", "catalog.json")
        self.store.put("catalog.json", b"{}", "application/json")
        self.assertEqual(self.fake.objects, {"catalog.json": b"{}"})
        self.assertEqual(
            self.fake.requests,
            [("PUT", "catalog.json", 500), ("PUT", "catalog.json", 200)],
        )

    def test_repeated_server_errors_raise_an_oserror(self):
        self.fake.fail("PUT", "catalog.json", status=503, times=5)
        with self.assertRaises(OSError) as caught:
            self.store.put("catalog.json", b"{}", "application/json")
        self.assertIsInstance(caught.exception, ObjectStoreError)
        self.assertEqual(caught.exception.status, 503)
        self.assertIn("catalog.json", str(caught.exception))
        # One retry and no more: a request must not hang on a dead bucket.
        self.assertEqual(self.fake.requests, [("PUT", "catalog.json", 503)] * 2)
        self.assertEqual(self.fake.objects, {})

    def test_refusals_are_not_retried(self):
        store = self.fake.store(secret_access_key="not-the-right-secret")
        with self.assertRaises(ObjectStoreError) as caught:
            store.put("catalog.json", b"{}", "application/json")
        self.assertEqual(caught.exception.status, 403)
        self.assertNotIn("not-the-right-secret", str(caught.exception))
        self.assertEqual(self.fake.requests, [("PUT", "catalog.json", 403)])
        self.assertEqual(self.fake.objects, {})

    def test_missing_bucket_is_an_error_not_a_missing_object(self):
        store = self.fake.store(bucket="another-bucket")
        with self.assertRaises(ObjectStoreError):
            store.get("catalog.json")
        with self.assertRaises(ObjectStoreError):
            store.download("catalog.json", self.directory / "catalog.json")
        with self.assertRaises(ObjectStoreError):
            store.delete("catalog.json")
        self.assertEqual(os.listdir(self.directory), [])

    def test_dropped_connection_is_tried_once_more(self):
        self.fake.objects["catalog.json"] = b"{}"
        self.fake.drop("GET", "catalog.json")
        self.assertEqual(self.store.get("catalog.json"), b"{}")
        self.assertEqual(
            self.fake.requests,
            [("GET", "catalog.json", None), ("GET", "catalog.json", 200)],
        )

    def test_bucket_that_stops_answering_times_out(self):
        # The fake holds each request far longer than the client will wait.
        store = self.fake.store(transfer_timeout=0.2)
        self.fake.hang("GET", "catalog.json", seconds=3, times=2)
        with self.assertRaises(ObjectStoreError) as caught:
            store.get("catalog.json")
        self.assertIsNone(caught.exception.status)
        self.assertIn("timed out", str(caught.exception))
        self.assertEqual(self.fake.requests, [("GET", "catalog.json", None)] * 2)

    def test_download_that_stops_halfway_is_fetched_again(self):
        content = bytes(range(256)) * 64
        self.fake.objects["a.pdf"] = content
        self.fake.cut_short("a.pdf")
        self.assertEqual(self.store.get("a.pdf"), content)

        destination = self.directory / "a.pdf"
        self.fake.cut_short("a.pdf")
        self.assertTrue(self.store.download("a.pdf", destination))
        self.assertEqual(destination.read_bytes(), content)

    def test_half_a_download_is_never_kept(self):
        self.fake.objects["a.pdf"] = bytes(range(256)) * 64
        self.fake.cut_short("a.pdf", times=2)
        with self.assertRaises(ObjectStoreError):
            self.store.download("a.pdf", self.directory / "a.pdf")
        self.assertEqual(os.listdir(self.directory), [])

    def test_keys_with_awkward_characters_are_stored_as_written(self):
        store = self.fake.store(prefix="/my portal+data//ünï/")
        key = "documents/a b+c (1) 50%.pdf"
        store.check()
        store.put(key, b"content", "application/pdf")
        self.assertEqual(list(self.fake.objects), ["my portal+data/ünï/" + key])
        self.assertEqual(store.get(key), b"content")
        self.assertTrue(store.download(key, self.directory / "a.pdf"))
        store.delete(key)
        self.assertEqual(self.fake.objects, {})
        # Every one of those requests was accepted, so each was signed for
        # exactly the path that arrived.
        self.assertEqual(
            [status for _, _, status in self.fake.requests],
            [200, 200, 200, 200, 204],
        )

    def test_endpoint_below_a_path(self):
        fake = FakeS3(base_path="/storage/v1/s3")
        self.addCleanup(fake.close)
        store = fake.store()
        store.check()
        store.put("catalog.json", b"{}", "application/json")
        self.assertEqual(store.get("catalog.json"), b"{}")
        self.assertEqual(fake.objects, {"catalog.json": b"{}"})

        root = fake.endpoint.removesuffix(fake.base_path)
        with self.assertRaises(ObjectStoreError) as caught:
            fake.store(endpoint=root).check()
        self.assertEqual(caught.exception.status, 404)

    def test_undo_put_restores_or_removes_the_object(self):
        self.store.put("catalog.json", b"new", "application/json")
        self.store.undo_put("catalog.json", b"old", "application/json")
        self.assertEqual(self.fake.objects, {"catalog.json": b"old"})
        self.store.undo_put("catalog.json", None, "application/json")
        self.assertEqual(self.fake.objects, {})

    def test_undo_put_reports_a_failure_without_raising(self):
        self.fake.fail("PUT", "catalog.json", times=2)
        with self.assertLogs("object_store", "ERROR") as logs:
            self.store.undo_put("catalog.json", b"old", "application/json")
        self.assertIn("catalog.json", logs.output[0])
        self.assertNotIn(self.fake.secret_access_key, logs.output[0])


class FakeS3Tests(unittest.TestCase):
    """The stand-in has to be as strict as a real service to prove anything."""

    def setUp(self):
        self.fake = FakeS3()
        self.addCleanup(self.fake.close)
        self.host = self.fake.endpoint.removeprefix("http://")

    def send(self, method, key, *, body=b"", sent_body=None, sent_key=None,
             timestamp=None, authorization=None):
        """Sign one request, optionally change it afterwards, and send it."""
        payload_hash = hashlib.sha256(body).hexdigest()
        headers = {
            "Host": self.host,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": timestamp
            or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()),
        }
        headers["Authorization"] = authorization_header(
            method=method,
            path=f"/{self.fake.bucket}/{key}",
            query={},
            headers=headers,
            payload_hash=payload_hash,
            access_key_id=self.fake.access_key_id,
            secret_access_key=self.fake.secret_access_key,
            region=self.fake.region,
            timestamp=headers["x-amz-date"],
        )
        if authorization is not None:
            headers["Authorization"] = authorization
        connection = http.client.HTTPConnection(self.host, timeout=5)
        try:
            connection.request(
                method,
                f"/{self.fake.bucket}/{sent_key or key}",
                body=body if sent_body is None else sent_body,
                headers={name: value for name, value in headers.items() if value},
            )
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8")
        finally:
            connection.close()

    def test_correctly_signed_request_is_served(self):
        self.assertEqual(self.send("PUT", "a.txt", body=b"content")[0], 200)
        self.assertEqual(self.send("GET", "a.txt"), (200, "content"))

    def test_request_without_a_proper_authorization_header_is_refused(self):
        self.fake.objects["a.txt"] = b"content"
        for authorization in (
            "",
            "Bearer abc",
            "AWS FAKEACCESSKEYID:c2lnbmF0dXJl",
            "AWS4-HMAC-SHA256 Credential=FAKEACCESSKEYID, Signature=abc",
        ):
            with self.subTest(authorization=authorization):
                status, answer = self.send("GET", "a.txt", authorization=authorization)
                self.assertEqual(status, 403)
                self.assertNotIn("content", answer)

    def test_signature_must_match_the_request_that_arrives(self):
        self.fake.objects["a.txt"] = self.fake.objects["b.txt"] = b"content"
        status, answer = self.send("GET", "a.txt", sent_key="b.txt")
        self.assertEqual(status, 403)
        self.assertIn("SignatureDoesNotMatch", answer)

    def test_body_must_match_its_declared_hash(self):
        status, answer = self.send(
            "PUT", "a.txt", body=b"content", sent_body=b"another"
        )
        self.assertEqual(status, 400)
        self.assertIn("XAmzContentSHA256Mismatch", answer)
        self.assertEqual(self.fake.objects, {})

    def test_request_signed_long_ago_is_refused(self):
        status, answer = self.send("GET", "a.txt", timestamp=AWS_TIMESTAMP)
        self.assertEqual(status, 403)
        self.assertIn("RequestTimeTooSkewed", answer)


class ClientConstructionTests(unittest.TestCase):
    def test_description_names_the_bucket_but_no_credentials(self):
        description = S3ObjectStore(S3Config.from_env(COMPLETE)).description
        self.assertEqual(
            description, 'S3 bucket "portal" at account.r2.cloudflarestorage.com'
        )


if __name__ == "__main__":
    unittest.main()
