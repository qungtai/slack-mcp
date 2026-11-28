"""Offline tests for tools/files.py: upload helpers and download."""
import io
import os
import tempfile
import unittest
from unittest import mock

from slack_mcp.tools import files


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "chart.png")
        with open(self.path, "wb") as f:
            f.write(b"png-bytes")
        self.calls = []

    def fake_api(self, method, payload=None, get=False, **kwargs):
        self.calls.append((method, payload))
        return {
            "files.getUploadURLExternal": {"upload_url": "https://up.example/x", "file_id": "F1"},
            "files.info": {"file": {"permalink": "https://x.slack.com/files/F1", "name": "doc.txt", "mimetype": "text/plain",
                                    "url_private_download": "https://files.example/doc.txt"}},
        }.get(method, {"ok": True})

    def test_upload_unshared_returns_id_and_permalink(self):
        with mock.patch.object(files, "api", self.fake_api), mock.patch.object(files.urllib.request, "urlopen") as urlopen:
            out = files.upload_unshared(self.path)
        self.assertEqual(out, {"file_id": "F1", "permalink": "https://x.slack.com/files/F1"})
        self.assertEqual([m for m, _ in self.calls], ["files.getUploadURLExternal", "files.completeUploadExternal", "files.info"])
        self.assertEqual(self.calls[0][1], {"filename": "chart.png", "length": 9})
        self.assertEqual(self.calls[1][1], {"files": [{"id": "F1", "title": "chart.png"}]})
        request = urlopen.call_args.args[0]
        self.assertEqual((request.full_url, request.data, request.get_method()), ("https://up.example/x", b"png-bytes", "POST"))

    def test_upload_unshared_title(self):
        with mock.patch.object(files, "api", self.fake_api), mock.patch.object(files.urllib.request, "urlopen"):
            files.upload_unshared(self.path, title="Revenue")
        self.assertEqual(self.calls[1][1]["files"][0]["title"], "Revenue")

    def test_upload_to_channel_payload(self):
        with mock.patch.object(files, "api", self.fake_api), mock.patch.object(files.urllib.request, "urlopen"):
            out = files.upload_to_channel("C1", self.path, initial_comment="see", thread_ts="1.2")
        self.assertEqual(out, {"file_id": "F1", "channel_id": "C1"})
        self.assertEqual(self.calls[1], ("files.completeUploadExternal", {
            "files": [{"id": "F1", "title": "chart.png"}], "channel_id": "C1", "initial_comment": "see", "thread_ts": "1.2"}))

    def test_missing_file(self):
        for fn in (files.upload_unshared, lambda p: files.upload_to_channel("C1", p)):
            with self.assertRaises(FileNotFoundError):
                fn(os.path.join(self.dir.name, "nope.png"))

    def test_fetch_private_sends_token_and_enforces_limit(self):
        with mock.patch.object(files, "get_token", return_value="tok"), \
                mock.patch.object(files.urllib.request, "build_opener") as opener:
            urlopen = opener.return_value.open
            urlopen.side_effect = lambda *a, **k: FakeResponse(b"0123456789")
            self.assertEqual(files.fetch_private("https://files.slack.com/a"), b"0123456789")
            self.assertEqual(files.fetch_private("https://files.slack.com/a", 10), b"0123456789")
            with self.assertRaisesRegex(ValueError, "larger than 9 bytes"):
                files.fetch_private("https://files.slack.com/a", 9)
        self.assertEqual(urlopen.call_args.args[0].get_header("Authorization"), "Bearer tok")
        with self.assertRaises(ValueError):
            files.fetch_private("https://example.com/remote")

    def test_download_to_given_and_default_dir(self):
        with mock.patch.object(files, "api", self.fake_api), mock.patch.object(files, "fetch_private", return_value=b"hello"):
            out = files.download_file("F1", self.dir.name)
            self.assertEqual(out["path"], os.path.join(self.dir.name, "F1_doc.txt"))
            self.assertEqual((out["name"], out["mimetype"], out["size"]), ("doc.txt", "text/plain", 5))
            with mock.patch.dict(os.environ, {"SLACK_MCP_DOWNLOAD_DIR": os.path.join(self.dir.name, "dl")}):
                self.assertEqual(files.download_file("F1")["path"], os.path.join(self.dir.name, "dl", "F1_doc.txt"))
        with open(out["path"], "rb") as f:
            self.assertEqual(f.read(), b"hello")

    def test_download_without_content(self):
        with mock.patch.object(files, "api", return_value={"file": {"name": "x"}}):
            with self.assertRaisesRegex(RuntimeError, "no downloadable content"):
                files.download_file("F1", self.dir.name)

    def test_contract(self):
        self.assertEqual(set(files.TOOLS), {"slack_upload_file", "slack_download_file", "slack_public_file_link", "slack_remote_files", "slack_upload_files"})
        for fn, desc, sch in files.TOOLS.values():
            self.assertTrue(callable(fn) and desc)
            self.assertEqual(sch["type"], "object")


if __name__ == "__main__":
    unittest.main()
