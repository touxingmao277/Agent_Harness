"""Regression tests for binary transfers from the Docker sandbox."""
import io
import tarfile
import unittest
from unittest.mock import Mock

from src.agent.backends.custom_opensandbox import CustomOpenSandbox


def _archive_with_file(name: str, content: bytes) -> bytes:
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        info = tarfile.TarInfo(name=name)
        info.size = len(content)
        archive.addfile(info, io.BytesIO(content))
    return stream.getvalue()


class TestSandboxBinaryFiles(unittest.TestCase):
    def test_read_file_bytes_uses_untruncated_archive_data(self):
        payload = b"\x89PNG\r\n\x1a\n" + b"x" * 100_001
        backend = CustomOpenSandbox.__new__(CustomOpenSandbox)
        backend._container = Mock()
        backend._container.get_archive.return_value = (
            iter([_archive_with_file("chart.png", payload)]),
            {"name": "chart.png"},
        )
        backend.execute = Mock(side_effect=AssertionError("binary read used text execution"))

        self.assertEqual(
            backend.read_file_bytes("/workspace/charts/chart.png"), payload
        )
        backend._container.get_archive.assert_called_once_with(
            "/workspace/charts/chart.png"
        )


if __name__ == "__main__":
    unittest.main()
