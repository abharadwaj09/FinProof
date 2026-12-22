"""Server-only PDF storage. Materialized paths live only inside their context."""

import os
import re
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from .config import upload_dir


class StorageError(OSError):
    """Do not propagate provider response bodies or credentials to the caller."""


class StorageBackend(Protocol):
    def put(self, document_id: str, source: Path) -> None: ...
    def materialize(self, document_id: str) -> AbstractContextManager[Path]: ...
    def delete(self, document_id: str) -> None: ...


def object_name(document_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", document_id):
        raise StorageError("Invalid object name")
    return document_id + ".pdf"


def pdf_path(document_id: str) -> Path:
    return upload_dir() / object_name(document_id)


class LocalStorage:
    def put(self, document_id: str, source: Path) -> None:
        target = pdf_path(document_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as data, target.open("xb") as output:
            try:
                copyfileobj(data, output)
            except OSError:
                target.unlink(missing_ok=True)
                raise

    @contextmanager
    def materialize(self, document_id: str) -> Iterator[Path]:
        path = pdf_path(document_id)
        if not path.is_file():
            raise FileNotFoundError
        yield path

    def delete(self, document_id: str) -> None:
        pdf_path(document_id).unlink(missing_ok=True)


class SupabaseStorage:
    def __init__(self, url: str, key: str, bucket: str):
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.path.strip("/")
            or parts.query
            or parts.fragment
            or not key.strip()
            or not re.fullmatch(r"[A-Za-z0-9_-]+", bucket)
        ):
            raise ValueError(
                "Check SUPABASE_URL, SUPABASE_SERVICE_KEY and SUPABASE_BUCKET"
            )
        self.base = url.rstrip("/") + "/storage/v1/"
        self.bucket = bucket
        self.headers = {"apikey": key}
        # Legacy service_role keys are JWTs. New secret keys are API keys only.
        if not key.startswith("sb_secret_"):
            self.headers["Authorization"] = "Bearer " + key

    @contextmanager
    def _client(self) -> Iterator[httpx.Client]:
        try:
            with httpx.Client(
                base_url=self.base,
                headers=self.headers,
                follow_redirects=False,
                timeout=30,
            ) as client:
                info = client.get("bucket/" + self.bucket)
                info.raise_for_status()
                metadata = info.json()
                if (
                    not isinstance(metadata, dict)
                    or metadata.get("public") is not False
                ):
                    raise StorageError("A private bucket is required")
                yield client
        except (httpx.HTTPError, ValueError):
            raise StorageError("Storage request failed") from None

    def put(self, document_id: str, source: Path) -> None:
        name = object_name(document_id)
        with self._client() as client, source.open("rb") as data:
            client.post(
                f"object/{self.bucket}/{name}",
                content=data,
                headers={"Content-Type": "application/pdf", "x-upsert": "false"},
            ).raise_for_status()

    @contextmanager
    def materialize(self, document_id: str) -> Iterator[Path]:
        name = object_name(document_id)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            with (
                self._client() as client,
                client.stream(
                    "GET", f"object/authenticated/{self.bucket}/{name}"
                ) as response,
            ):
                if response.status_code == 404:
                    raise FileNotFoundError
                response.raise_for_status()
                with path.open("xb") as output:
                    for chunk in response.iter_bytes():
                        output.write(chunk)
            yield path

    def delete(self, document_id: str) -> None:
        name = object_name(document_id)
        with self._client() as client:
            client.request(
                "DELETE", f"object/{self.bucket}", json={"prefixes": [name]}
            ).raise_for_status()


def storage_backend() -> StorageBackend:
    backend = os.getenv("STORAGE_BACKEND", "local")
    if backend == "local":
        return LocalStorage()
    if backend == "supabase":
        return SupabaseStorage(
            os.getenv("SUPABASE_URL", ""),
            os.getenv("SUPABASE_SERVICE_KEY", ""),
            os.getenv("SUPABASE_BUCKET", ""),
        )
    raise ValueError("STORAGE_BACKEND must be local or supabase")


def pdf_source(document_id: str) -> AbstractContextManager[Path]:
    return storage_backend().materialize(document_id)
