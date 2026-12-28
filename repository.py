"""Persistent catalog and PDF storage for the local portal."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from catalog import Catalog, Material, Subject
from object_store import (
    CATALOG_KEY,
    COVER_CONTENT_TYPE,
    JSON_CONTENT_TYPE,
    PDF_CONTENT_TYPE,
    TEXT_INDEX_KEY,
    S3ObjectStore,
    cover_key,
    document_key,
)
from search import (
    MAX_INDEX_CHARACTERS,
    DocumentText,
    clean_pages,
    dump_texts,
    load_texts,
    search_documents,
)

LOGGER = logging.getLogger(__name__)
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
# A cover is a picture of the first page, about 600 pixels wide.
MAX_COVER_BYTES = 200 * 1024
MAX_PAGE_COUNT = 100_000
# A cover's address carries the start of its hash, so a new picture gets a
# new address and browsers may keep each one for good.
COVER_URL_PATTERN = re.compile(
    r"/api/covers/(?P<id>[0-9a-f-]{36})/(?P<version>[0-9a-f]{12})"
)
MAX_FOLDER_NAME_LENGTH = 100
MAX_SUBJECT_NAME_LENGTH = 80
MAX_SUBJECT_CODE_LENGTH = 32
MAX_SUBJECT_DESCRIPTION_LENGTH = 200
MAX_SUBJECT_ICON_LENGTH = 12
MAX_TITLE_LENGTH = 200
MAX_DESCRIPTION_LENGTH = 2000
MAX_FILE_NAME_LENGTH = 255
PDF_TRAILER_SEARCH_BYTES = 2048


def cover_content_type(content: bytes) -> str | None:
    """Name the picture format of a cover, or None for anything else."""
    if content[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


class PortalRepository:
    """Own catalog persistence and uploaded PDF files."""

    def __init__(
        self,
        catalog_path: Path,
        upload_dir: Path,
        store: S3ObjectStore | None = None,
        *,
        starter_text_path: Path | None = None,
    ) -> None:
        self._catalog_path = catalog_path
        self._upload_dir = upload_dir
        # With a store the bucket is the source of truth and both paths
        # above are a cache that the host may wipe on restart.
        self._store = store
        self._lock = threading.RLock()
        self._catalog = Catalog.load(catalog_path)
        # Page texts for searching: those of uploads are kept beside the
        # PDFs, those of the documents that ship with the site are read
        # from the project and never written.
        self._text_path = upload_dir / TEXT_INDEX_KEY
        self._texts = load_texts(self._text_path)
        self._starter_texts = (
            load_texts(starter_text_path) if starter_text_path else {}
        )

    @property
    def catalog(self) -> Catalog:
        """Return the current immutable catalog snapshot."""
        # Read without the lock: the snapshot is immutable and replaced in
        # one assignment, and a writer may hold the lock for seconds while
        # it talks to the bucket. The health check must not wait for that.
        return self._catalog

    @property
    def storage(self) -> str:
        """Say where uploads are kept: "s3" with a bucket, else "local"."""
        return "local" if self._store is None else "s3"

    def add_pdf(
        self,
        *,
        title: str,
        subject: str,
        folder: str,
        description: str,
        file_name: str,
        content: bytes,
        page_count: int = 0,
        cover: bytes | None = None,
        text_pages: tuple[str, ...] = (),
    ) -> Material:
        """Validate and persist a PDF and its catalog record.

        The page count, the cover picture and the page texts come from the
        uploader's browser. They only decorate the listing and feed the
        search, so anything wrong with them is dropped, never an error.
        """
        cleaned_title = self._clean_title(title)
        cleaned_description = self._clean_description(description)
        cleaned_file_name = self._validate_pdf(file_name, content)
        material_id = str(uuid.uuid4())
        material = Material(
            id=material_id,
            title=cleaned_title,
            subject=subject,
            folder=folder,
            description=cleaned_description,
            file_name=cleaned_file_name,
            file_size=len(content),
            pdf_url=f"/api/files/{material_id}",
            created_at=datetime.now(timezone.utc).isoformat(),
            page_count=self._clean_page_count(page_count),
        )

        with self._lock:
            # Checks the subject and folder before anything is stored.
            updated_catalog = self._catalog.with_material(material)
            file_path = self._upload_dir / f"{material_id}.pdf"
            # The bucket goes first: if it refuses, nothing here changed.
            self._put_remote_pdf(material_id, content)
            cover_url = ""
            try:
                self._upload_dir.mkdir(parents=True, exist_ok=True)
                self._atomic_write(file_path, content)
                cover_url = self._store_cover(material_id, cover)
                if cover_url:
                    material = replace(material, cover_url=cover_url)
                    updated_catalog = self._catalog.with_material(material)
                self._persist_catalog(updated_catalog)
            except OSError:
                self._undo_remote_pdf(material_id, None)
                file_path.unlink(missing_ok=True)
                self._discard_cover(cover_url)
                raise
            self._catalog = updated_catalog
            self._store_text(material_id, text_pages)

        return material

    def add_folder(self, subject: str, folder_name: str) -> str:
        """Persist a new folder under an existing subject."""
        cleaned_name = folder_name.strip()
        if not cleaned_name:
            raise ValueError("Enter a folder name.")
        if len(cleaned_name) > MAX_FOLDER_NAME_LENGTH:
            raise ValueError(
                "Folder names must be "
                f"{MAX_FOLDER_NAME_LENGTH} characters or fewer."
            )

        with self._lock:
            updated_catalog = self._catalog.with_folder(
                subject,
                cleaned_name,
            )
            self._persist_catalog(updated_catalog)
            self._catalog = updated_catalog

        return cleaned_name

    def add_subject(
        self,
        *,
        name: str,
        code: str,
        description: str,
        icon: str,
        first_folder: str = "",
    ) -> Subject:
        """Create a subject and optionally its first folder."""
        cleaned_name = self._clean_required_text(
            name,
            "subject name",
            MAX_SUBJECT_NAME_LENGTH,
        )
        cleaned_code = self._clean_required_text(
            code,
            "subject code",
            MAX_SUBJECT_CODE_LENGTH,
        )
        cleaned_icon = self._clean_required_text(
            icon,
            "subject icon",
            MAX_SUBJECT_ICON_LENGTH,
        )
        cleaned_description = description.strip()
        if len(cleaned_description) > MAX_SUBJECT_DESCRIPTION_LENGTH:
            raise ValueError(
                "Subject descriptions must be "
                f"{MAX_SUBJECT_DESCRIPTION_LENGTH} characters or fewer."
            )
        cleaned_first_folder = first_folder.strip()
        if len(cleaned_first_folder) > MAX_FOLDER_NAME_LENGTH:
            raise ValueError(
                "Folder names must be "
                f"{MAX_FOLDER_NAME_LENGTH} characters or fewer."
            )

        subject = Subject(
            name=cleaned_name,
            code=cleaned_code,
            description=cleaned_description,
            icon=cleaned_icon,
            folders=(cleaned_first_folder,) if cleaned_first_folder else (),
        )
        with self._lock:
            updated_catalog = self._catalog.with_subject(subject)
            self._persist_catalog(updated_catalog)
            self._catalog = updated_catalog
        return subject

    def delete_folder(self, subject: str, folder_name: str) -> int:
        """Remove a folder, its metadata, and locally stored PDFs."""
        with self._lock:
            removed_materials = tuple(
                material for material in self._catalog.materials
                if material.subject == subject
                and material.folder == folder_name
            )
            updated_catalog = self._catalog.without_folder(
                subject,
                folder_name,
            )
            self._persist_catalog(updated_catalog)
            self._catalog = updated_catalog
            self._remove_uploaded_files(removed_materials)
            self._forget_removed_texts()
        return len(removed_materials)

    def update_subject(
        self,
        current_name: str,
        *,
        name: str,
        code: str,
        description: str,
        icon: str,
    ) -> Subject:
        """Change a subject's details; its documents follow a rename."""
        cleaned_name = self._clean_required_text(
            name,
            "subject name",
            MAX_SUBJECT_NAME_LENGTH,
        )
        cleaned_code = self._clean_required_text(
            code,
            "subject code",
            MAX_SUBJECT_CODE_LENGTH,
        )
        cleaned_icon = self._clean_required_text(
            icon,
            "subject icon",
            MAX_SUBJECT_ICON_LENGTH,
        )
        cleaned_description = description.strip()
        if len(cleaned_description) > MAX_SUBJECT_DESCRIPTION_LENGTH:
            raise ValueError(
                "Subject descriptions must be "
                f"{MAX_SUBJECT_DESCRIPTION_LENGTH} characters or fewer."
            )
        with self._lock:
            current = next(
                (
                    item for item in self._catalog.subjects
                    if item.name == current_name
                ),
                None,
            )
            if current is None:
                raise ValueError(f"Unknown subject: {current_name}")
            updated_subject = replace(
                current,
                name=cleaned_name,
                code=cleaned_code,
                description=cleaned_description,
                icon=cleaned_icon,
            )
            updated_catalog = self._catalog.with_updated_subject(
                current_name,
                updated_subject,
            )
            self._persist_catalog(updated_catalog)
            self._catalog = updated_catalog
        return updated_subject

    def delete_subject(self, subject_name: str) -> int:
        """Remove a subject, its folders, documents, and local PDFs."""
        with self._lock:
            removed_materials = tuple(
                material for material in self._catalog.materials
                if material.subject == subject_name
            )
            updated_catalog = self._catalog.without_subject(subject_name)
            self._persist_catalog(updated_catalog)
            self._catalog = updated_catalog
            self._remove_uploaded_files(removed_materials)
            self._forget_removed_texts()
        return len(removed_materials)

    def rename_folder(
        self, subject: str, folder_name: str, new_name: str
    ) -> str:
        """Rename a folder; its documents move with it."""
        cleaned_name = self._clean_required_text(
            new_name,
            "folder name",
            MAX_FOLDER_NAME_LENGTH,
        )
        with self._lock:
            updated_catalog = self._catalog.with_renamed_folder(
                subject,
                folder_name,
                cleaned_name,
            )
            self._persist_catalog(updated_catalog)
            self._catalog = updated_catalog
        return cleaned_name

    def update_material(
        self,
        material_id: str,
        *,
        title: str,
        folder: str,
        description: str,
        subject: str | None = None,
    ) -> Material:
        """Update a document's title, folder, and description.

        Passing a subject moves the document to a folder of that subject.
        """
        cleaned_title = self._clean_title(title)
        cleaned_description = self._clean_description(description)
        with self._lock:
            current = self._find_material(material_id)
            updated_material = replace(
                current,
                title=cleaned_title,
                subject=current.subject if subject is None else subject,
                folder=folder,
                description=cleaned_description,
            )
            updated_catalog = self._catalog.with_updated_material(
                updated_material
            )
            self._persist_catalog(updated_catalog)
            self._catalog = updated_catalog
        return updated_material

    def delete_material(self, material_id: str) -> Material:
        """Remove a document record and its local PDF, if locally stored."""
        with self._lock:
            material = self._find_material(material_id)
            updated_catalog = self._catalog.without_material(material_id)
            self._persist_catalog(updated_catalog)
            self._catalog = updated_catalog
            self._remove_uploaded_files((material,))
            self._forget_removed_texts()
        return material

    def replace_pdf(
        self,
        material_id: str,
        *,
        file_name: str,
        content: bytes,
        page_count: int = 0,
        cover: bytes | None = None,
        text_pages: tuple[str, ...] = (),
    ) -> Material:
        """Replace a document PDF while retaining its catalog identity.

        The page count, cover picture and page texts describe the file, so
        they are replaced with it: what is not given is cleared.
        """
        cleaned_file_name = self._validate_pdf(file_name, content)
        with self._lock:
            current = self._find_material(material_id)
            updated_material = replace(
                current,
                file_name=cleaned_file_name,
                file_size=len(content),
                pdf_url=f"/api/files/{material_id}",
                page_count=self._clean_page_count(page_count),
                cover_url="",
            )
            updated_catalog = self._catalog.with_updated_material(
                updated_material
            )
            self._upload_dir.mkdir(parents=True, exist_ok=True)
            file_path = self._upload_dir / f"{material_id}.pdf"
            old_content = file_path.read_bytes() if file_path.is_file() else None
            if old_content is None and self._store is not None:
                # After a restart the previous PDF may exist only in the
                # bucket; it is needed to undo the swap if a step fails.
                old_content = self._store.get(document_key(material_id))
            self._put_remote_pdf(material_id, content)
            cover_url = ""
            try:
                self._atomic_write(file_path, content)
                cover_url = self._store_cover(material_id, cover)
                if cover_url:
                    updated_material = replace(
                        updated_material, cover_url=cover_url
                    )
                    updated_catalog = self._catalog.with_updated_material(
                        updated_material
                    )
                self._persist_catalog(updated_catalog)
            except OSError:
                self._undo_remote_pdf(material_id, old_content)
                if old_content is None:
                    file_path.unlink(missing_ok=True)
                else:
                    self._atomic_write(file_path, old_content)
                # The same picture as before is still the document's cover.
                if cover_url != current.cover_url:
                    self._discard_cover(cover_url)
                raise
            self._catalog = updated_catalog
            if current.cover_url != cover_url:
                self._discard_cover(current.cover_url)
            self._store_text(material_id, text_pages)
        return updated_material

    @staticmethod
    def _clean_required_text(value: str, label: str, limit: int) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"Enter a {label}.")
        if len(cleaned) > limit:
            raise ValueError(
                f"{label.capitalize()}s must be {limit} characters or fewer."
            )
        return cleaned

    @staticmethod
    def _clean_title(title: str) -> str:
        cleaned = title.strip()
        if not cleaned:
            raise ValueError("Enter a document title.")
        if len(cleaned) > MAX_TITLE_LENGTH:
            raise ValueError(
                f"Document titles must be {MAX_TITLE_LENGTH} characters "
                "or fewer."
            )
        return cleaned

    @staticmethod
    def _clean_description(description: str) -> str:
        cleaned = description.strip()
        if len(cleaned) > MAX_DESCRIPTION_LENGTH:
            raise ValueError(
                f"Descriptions must be {MAX_DESCRIPTION_LENGTH:,} "
                "characters or fewer."
            )
        return cleaned

    @staticmethod
    def _validate_pdf(file_name: str, content: bytes) -> str:
        cleaned_name = Path(file_name.replace("\\", "/")).name
        if not cleaned_name or len(cleaned_name) > MAX_FILE_NAME_LENGTH:
            raise ValueError("Choose a PDF with a valid file name.")
        if not cleaned_name.lower().endswith(".pdf"):
            raise ValueError("Only PDF files can be uploaded.")
        if not content:
            raise ValueError("The selected PDF is empty.")
        if len(content) > MAX_UPLOAD_BYTES:
            limit_mib = MAX_UPLOAD_BYTES // (1024 * 1024)
            raise ValueError(
                f"The PDF exceeds the {limit_mib} MiB upload limit."
            )
        if not content.startswith(b"%PDF-"):
            raise ValueError("The selected file is not a valid PDF.")
        # PDF readers look for the end-of-file marker near the end; its
        # absence means a truncated upload or a file that is not a PDF.
        if b"%%EOF" not in content[-PDF_TRAILER_SEARCH_BYTES:]:
            raise ValueError(
                "The selected PDF is incomplete or damaged. Export it "
                "again and retry."
            )
        return cleaned_name

    def _find_material(self, material_id: str) -> Material:
        try:
            normalized_id = str(UUID(material_id))
        except ValueError as error:
            raise ValueError("Invalid document ID.") from error
        if normalized_id != material_id:
            raise ValueError("Invalid document ID.")
        material = next(
            (item for item in self._catalog.materials if item.id == material_id),
            None,
        )
        if material is None:
            raise ValueError(f"Unknown document: {material_id}")
        return material

    def _put_remote_pdf(self, material_id: str, content: bytes) -> None:
        if self._store is not None:
            self._store.put(
                document_key(material_id), content, PDF_CONTENT_TYPE
            )

    def _undo_remote_pdf(
        self, material_id: str, previous: bytes | None
    ) -> None:
        if self._store is not None:
            self._store.undo_put(
                document_key(material_id), previous, PDF_CONTENT_TYPE
            )

    @staticmethod
    def _clean_page_count(page_count: object) -> int:
        if (
            isinstance(page_count, int)
            and not isinstance(page_count, bool)
            and 0 < page_count <= MAX_PAGE_COUNT
        ):
            return page_count
        return 0

    def _cover_path(self, material_id: str, version: str) -> Path:
        return self._upload_dir / f"{material_id}.{version}.cover"

    def _store_cover(self, material_id: str, cover: bytes | None) -> str:
        """Keep a cover picture and return its address, or "" without one.

        A cover is decoration: one that is missing, too large, not a
        picture, or that cannot be stored never stops the upload it came
        with.
        """
        if (
            not cover
            or len(cover) > MAX_COVER_BYTES
            or cover_content_type(cover) is None
        ):
            return ""
        version = hashlib.sha256(cover).hexdigest()[:12]
        cover_url = f"/api/covers/{material_id}/{version}"
        try:
            if self._store is not None:
                self._store.put(
                    cover_key(material_id, version), cover, COVER_CONTENT_TYPE
                )
            self._upload_dir.mkdir(parents=True, exist_ok=True)
            self._atomic_write(self._cover_path(material_id, version), cover)
        except OSError as error:
            LOGGER.warning(
                "Could not keep the cover picture of %s: %s",
                material_id,
                error,
            )
            self._discard_cover(cover_url)
            return ""
        return cover_url

    def _discard_cover(self, cover_url: str) -> None:
        """Forget a stored cover picture that no document shows any more."""
        named = COVER_URL_PATTERN.fullmatch(cover_url)
        if named is None:
            return
        key = cover_key(named["id"], named["version"])
        try:
            self._cover_path(named["id"], named["version"]).unlink(
                missing_ok=True
            )
            if self._store is not None:
                self._store.delete(key)
        except OSError as error:
            LOGGER.warning("Could not remove the cover picture %s: %s", key, error)

    def cover_file(
        self, material_id: str, version: str
    ) -> tuple[Path, str] | None:
        """Return a cover picture a document shows now, and its type.

        Raises OSError when the picture is only in the bucket and the
        bucket cannot be reached.
        """
        cover_url = f"/api/covers/{material_id}/{version}"
        if COVER_URL_PATTERN.fullmatch(cover_url) is None or not any(
            material.cover_url == cover_url
            for material in self.catalog.materials
        ):
            return None
        file_path = self._cover_path(material_id, version)
        if not file_path.is_file() and (
            self._store is None
            or not self._store.download(
                cover_key(material_id, version), file_path
            )
        ):
            return None
        with file_path.open("rb") as picture:
            content_type = cover_content_type(picture.read(12))
        if content_type is None:
            return None
        return file_path, content_type

    def _store_text(self, material_id: str, pages: tuple[str, ...]) -> None:
        """Keep a document's page texts for searching, replacing old ones."""
        texts = self._listed_texts()
        texts.pop(material_id, None)
        cleaned = clean_pages(list(pages))
        if cleaned:
            text = DocumentText.from_pages(cleaned)
            used = sum(kept.size for kept in texts.values())
            if used + text.size > MAX_INDEX_CHARACTERS:
                LOGGER.warning(
                    "The page texts used for searching are full, so the "
                    "words inside document %s cannot be searched.",
                    material_id,
                )
            else:
                texts[material_id] = text
        self._save_texts(texts)

    def _forget_removed_texts(self) -> None:
        """Drop the page texts of documents that were just deleted."""
        self._save_texts(self._listed_texts())

    def _listed_texts(self) -> dict[str, DocumentText]:
        listed = {material.id for material in self._catalog.materials}
        return {
            document_id: text
            for document_id, text in self._texts.items()
            if document_id in listed
        }

    def _save_texts(self, texts: dict[str, DocumentText]) -> None:
        """Persist the page texts, bucket first.

        Like a cover this is an extra: if it cannot be saved, the change is
        logged and the documents are simply not found by their words.
        """
        if texts == self._texts:
            return
        serialized = dump_texts(texts)
        try:
            if self._store is not None:
                self._store.put(TEXT_INDEX_KEY, serialized, JSON_CONTENT_TYPE)
            self._upload_dir.mkdir(parents=True, exist_ok=True)
            self._atomic_write(self._text_path, serialized)
        except OSError as error:
            LOGGER.warning(
                "Could not save the page texts used for searching: %s", error
            )
            return
        self._texts = texts

    def search(self, query: str) -> list[dict[str, object]]:
        """Find pages whose text has every word of the query, best first."""
        texts = self._texts
        documents = []
        # Newest first, so equally good matches list recent documents first.
        for material in reversed(self.catalog.materials):
            source = (
                texts
                if self._local_file_path(material) is not None
                else self._starter_texts
            )
            text = source.get(material.id)
            if text is not None:
                documents.append((material.id, text))
        return search_documents(query, documents)

    def _remove_uploaded_files(self, materials: tuple[Material, ...]) -> None:
        keys = []
        for material in materials:
            file_path = self._local_file_path(material)
            if file_path is not None:
                file_path.unlink(missing_ok=True)
                keys.append(document_key(material.id))
            named = COVER_URL_PATTERN.fullmatch(material.cover_url)
            if named is not None:
                self._cover_path(named["id"], named["version"]).unlink(
                    missing_ok=True
                )
                keys.append(cover_key(named["id"], named["version"]))
        if self._store is None:
            return
        for key in keys:
            try:
                self._store.delete(key)
            except OSError as error:
                # The catalog no longer lists these documents, so objects
                # left behind only take up space. Stop at the first
                # failure rather than wait on a bucket that is not there.
                LOGGER.warning(
                    "Could not delete %s from the bucket; it and any "
                    "document removed with it may still be stored "
                    "there: %s",
                    key,
                    error,
                )
                return

    def _local_file_path(self, material: Material) -> Path | None:
        expected_url = f"/api/files/{material.id}"
        if material.pdf_url != expected_url:
            return None
        try:
            normalized_id = str(UUID(material.id))
        except ValueError:
            return None
        if normalized_id != material.id:
            return None
        return self._upload_dir / f"{normalized_id}.pdf"

    def uploaded_file(
        self, material_id: str
    ) -> tuple[Material, Path] | None:
        """Resolve an uploaded material to its stored file, if present."""
        try:
            normalized_id = str(UUID(material_id))
        except ValueError:
            return None
        if normalized_id != material_id:
            return None

        material = self._uploaded_material(normalized_id)
        if material is None:
            return None
        file_path = self._upload_dir / f"{normalized_id}.pdf"
        if file_path.is_file():
            return material, file_path
        if self._store is None:
            return None
        return self._restore_uploaded_file(normalized_id, file_path)

    def _uploaded_material(self, material_id: str) -> Material | None:
        material = next(
            (
                item
                for item in self.catalog.materials
                if item.id == material_id
            ),
            None,
        )
        if material is None or material.pdf_url != (
            f"/api/files/{material_id}"
        ):
            return None
        return material

    def _restore_uploaded_file(
        self, material_id: str, file_path: Path
    ) -> tuple[Material, Path] | None:
        """Fetch a PDF that only the bucket still has into the local cache.

        The download runs without the lock, so a slow bucket holds up
        nobody else. Each request downloads to a name of its own; whoever
        finishes first puts the file in place and the others use it.
        """
        temporary = file_path.with_name(
            f".{file_path.name}.{uuid.uuid4().hex}.restore"
        )
        try:
            if not self._store.download(document_key(material_id), temporary):
                if self._uploaded_material(material_id) is not None:
                    LOGGER.warning(
                        "Document %s is in the catalog but its PDF is not "
                        "in the bucket.",
                        material_id,
                    )
                return None
            with self._lock:
                # The document may have been deleted while the download
                # ran. Its PDF may also have been replaced, and then the
                # file already on disk is newer than the one just fetched.
                material = self._uploaded_material(material_id)
                if material is None:
                    return None
                if not file_path.is_file():
                    os.replace(temporary, file_path)
                return material, file_path
        finally:
            temporary.unlink(missing_ok=True)

    def _persist_catalog(self, catalog: Catalog) -> None:
        self._catalog_path.parent.mkdir(parents=True, exist_ok=True)
        serialized = self._serialize(catalog)
        if self._store is not None:
            # The bucket goes first: if it refuses, nothing here changed.
            self._store.put(CATALOG_KEY, serialized, JSON_CONTENT_TYPE)
        try:
            self._atomic_write(self._catalog_path, serialized)
        except OSError:
            if self._store is not None:
                # The change is being abandoned, so the bucket must not
                # keep it: put back the catalog this process still serves.
                self._store.undo_put(
                    CATALOG_KEY,
                    self._serialize(self._catalog),
                    JSON_CONTENT_TYPE,
                )
            raise

    @staticmethod
    def _serialize(catalog: Catalog) -> bytes:
        serialized = json.dumps(
            catalog.public_payload(),
            ensure_ascii=False,
            indent=2,
        ) + "\n"
        return serialized.encode("utf-8")

    @staticmethod
    def _atomic_write(destination: Path, content: bytes) -> None:
        temporary = destination.with_name(
            f".{destination.name}.{uuid.uuid4().hex}.tmp"
        )
        try:
            with temporary.open("xb") as file_obj:
                file_obj.write(content)
                file_obj.flush()
                os.fsync(file_obj.fileno())
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
