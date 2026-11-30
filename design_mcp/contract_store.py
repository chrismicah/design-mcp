"""Workspace-confined contract transactions. Review and confirmation are separate calls."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
import errno
from datetime import datetime, timezone
import difflib
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, StringConstraints

from .contract import ContractUpdate, DesignContract, Digest, MAX_DOCUMENT, Short, StrictModel, append_contract, digest, markdown, parse, replace

Filename = Literal["DESIGN.md", ".design"]
AuditID = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-f0-9]{32}$")]
_AUDIT_DIR = ".design-audit"
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_MAX_RECEIPT = 8 * MAX_DOCUMENT


class ReadContract(StrictModel):
    action: Literal["read"] = "read"
    file: Filename = "DESIGN.md"


class ContractChange(StrictModel):
    file: Filename = "DESIGN.md"
    reason: Short
    rule: Short
    create: DesignContract | None = None
    adopt: DesignContract | None = None
    update: ContractUpdate | None = None
    undo: AuditID | None = None


class PreviewContract(ContractChange):
    action: Literal["preview"]


class ConfirmContract(ContractChange):
    action: Literal["confirm"]
    confirmation: Digest


ContractRequest = Annotated[ReadContract | PreviewContract | ConfirmContract, Field(discriminator="action")]


def _read(directory: int, name: str, limit: int = MAX_DOCUMENT) -> str | None:
    try:
        descriptor = os.open(name, _FILE_FLAGS, dir_fd=directory)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"{name} must be a regular, unlinked-to file.")
        content = stream.read(limit + 1)
    if len(content) > limit:
        raise ValueError(f"{name} exceeds the supported size.")
    return content.decode("utf-8")


def _atomic(directory: int, name: str, content: str) -> None:
    temporary = f".write-{uuid4().hex}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass


def _rename(source_dir: int, source: str, target_dir: int, target: str, *, exchange: bool = False) -> None:
    """Rename without clobbering a destination, or retain both files via an atomic exchange."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename, flag = libc.renameatx_np, (2 if exchange else 4)  # RENAME_SWAP / RENAME_EXCL
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        rename, flag = libc.renameat2, (2 if exchange else 1)  # RENAME_EXCHANGE / RENAME_NOREPLACE
    else:
        raise ValueError("Guarded writes require macOS or Linux with atomic exchange support.")
    if rename(source_dir, os.fsencode(source), target_dir, os.fsencode(target), flag):
        error = ctypes.get_errno()
        if error in {errno.ENOSYS, errno.ENOTSUP, errno.EINVAL, errno.EXDEV}:
            raise ValueError("The workspace filesystem does not support guarded contract writes.")
        raise OSError(error, os.strerror(error))
    os.fsync(source_dir)
    if source_dir != target_dir:
        os.fsync(target_dir)


def _discard_stage(audit: int, name: str) -> None:
    try:
        os.unlink(name, dir_fd=audit)
    except FileNotFoundError:
        return
    os.fsync(audit)


def _staged(record: dict) -> str:
    return record["id"] + ".staged"


class Workspace:
    def __init__(self):
        configured = os.environ.get("DESIGN_MCP_WORKSPACE")
        if not configured or not Path(configured).is_absolute():
            raise ValueError("Set DESIGN_MCP_WORKSPACE to the absolute path of the intended project.")
        self.root = Path(configured)
        if self.root != self.root.resolve(strict=True) or self.root == Path(self.root.anchor):
            raise ValueError("Use a canonical project directory without symlinks.")

    @contextmanager
    def open(self, *, write: bool = False):
        # Walk all components relative to open directory descriptors.
        directory = os.open(self.root.anchor, _DIR_FLAGS)
        try:
            for name in self.root.parts[1:]:
                child = os.open(name, _DIR_FLAGS, dir_fd=directory)
                os.close(directory)
                directory = child
            if write:
                fcntl.flock(directory, fcntl.LOCK_EX)
            yield directory
        finally:
            os.close(directory)

    @staticmethod
    @contextmanager
    def audit_dir(directory: int, *, create: bool = False):
        if create:
            try:
                os.mkdir(_AUDIT_DIR, mode=0o700, dir_fd=directory)
                os.fsync(directory)
            except FileExistsError:
                pass
        try:
            audit = os.open(_AUDIT_DIR, _DIR_FLAGS, dir_fd=directory)
        except FileNotFoundError:
            yield None
            return
        try:
            yield audit
        finally:
            os.close(audit)

    def read(self, file: Filename) -> dict:
        with self.open() as directory:
            content = _read(directory, file)
        return {"file": file, "exists": content is not None, "sha256": _hash(content), "markdown": content}

    def reports(self) -> list[dict]:
        with self.open() as directory, self.audit_dir(directory) as audit:
            if audit is None:
                return []
            ids = sorted(self._ids(audit), key=lambda i: os.stat(i + ".json", dir_fd=audit, follow_symlinks=False).st_mtime_ns)
            return [public_receipt(self._receipt(audit, audit_id)) for audit_id in reversed(ids[-50:])]

    @staticmethod
    def _ids(audit: int) -> list[str]:
        return [name[:-5] for name in os.listdir(audit) if re.fullmatch(r"[a-f0-9]{32}\.json", name)]

    @staticmethod
    def _receipt(audit: int, audit_id: str) -> dict:
        stored = _read(audit, audit_id + ".json", _MAX_RECEIPT)
        if stored is None:
            raise ValueError("Unknown transaction. Select a receipt from the audit resource.")
        record = json.loads(stored)
        if (record["id"] != audit_id or _hash(record["before"]) != record["before_sha256"]
                or _hash(record["after"]) != record["after_sha256"]):
            raise ValueError("The transaction receipt does not match its recorded hashes.")
        return record

    @staticmethod
    def _save(audit: int, record: dict) -> None:
        _atomic(audit, record["id"] + ".json", json.dumps(record, ensure_ascii=False, indent=2) + "\n")

    def _recover(self, directory: int, audit: int) -> None:
        for audit_id in self._ids(audit):
            record = self._receipt(audit, audit_id)
            stage = _staged(record)
            if record["status"] in {"applied", "aborted"}:
                _discard_stage(audit, stage)
                continue
            if record["status"] != "pending":
                continue
            if record["file"] not in {"DESIGN.md", ".design"}:
                raise ValueError("The pending receipt names an unsupported contract file.")
            current = _hash(_read(directory, record["file"]))
            saved = _hash(_read(audit, stage))
            before, after = record["before_sha256"], record["after_sha256"]
            if current == after and saved == before:
                record["status"] = "applied"
            elif current == before and saved in {after, None}:
                record["status"] = "aborted"
            else:
                raise ValueError(f"Inspect interrupted transaction {audit_id} and its staged file before confirming another change.")
            self._save(audit, record)
            _discard_stage(audit, stage)

    def _commit(self, directory: int, audit: int, record: dict) -> None:
        file, before, after = (record[key] for key in ("file", "before", "after"))
        stage = _staged(record)
        self._save(audit, record)
        if after is not None:
            _atomic(audit, stage, after)
        if _read(directory, file) != before:
            record["status"] = "aborted"
        else:
            try:
                if before is None:
                    _rename(audit, stage, directory, file)
                elif after is None:
                    _rename(directory, file, audit, stage)
                else:
                    _rename(audit, stage, directory, file, exchange=True)
            except (FileExistsError, FileNotFoundError):
                record["status"] = "aborted"
            else:
                # The inode actually moved out of the live path is retained, including a last-moment edit.
                if before is None or _read(audit, stage) == before:
                    record["status"] = "applied"
                else:
                    record["status"] = "conflict"
                    record["recovery_file"] = f"{_AUDIT_DIR}/{stage}"
                    if _read(directory, file) == after:
                        try:
                            _rename(audit, stage, directory, file, exchange=after is not None)
                        except (FileExistsError, FileNotFoundError):
                            pass
                        else:
                            if _read(audit, stage) == after:
                                record["status"] = "aborted"
                                del record["recovery_file"]
        self._save(audit, record)
        if record["status"] in {"applied", "aborted"}:
            _discard_stage(audit, stage)
        if record["status"] != "applied":
            if record["status"] == "conflict":
                raise ValueError(f"The contract changed during confirmation. Inspect {record['recovery_file']} before retrying.")
            raise ValueError("The contract changed during confirmation. Run a new preview.")

    def _preview(self, directory: int, request: ContractChange) -> dict:
        before = _read(directory, request.file)
        if sum(value is not None for value in (request.create, request.adopt, request.update, request.undo)) != 1:
            raise ValueError("Choose exactly one of create, adopt, update, or undo.")
        if request.create is not None:
            if before is not None:
                raise ValueError("A contract already exists. Preview a targeted update.")
            after = markdown(request.create)
        elif request.adopt is not None:
            if before is None:
                raise ValueError("There is no existing document to adopt. Preview a create first.")
            after = append_contract(before, request.adopt)
        elif request.update is not None:
            if before is None:
                raise ValueError("This contract does not exist. Preview a create first.")
            original = parse(before)
            updated = request.update.apply(original)
            after = before if original == updated else replace(before, updated)
        else:
            with self.audit_dir(directory) as audit:
                if audit is None:
                    raise ValueError("No transaction receipts exist in this workspace.")
                previous = self._receipt(audit, request.undo)
            if previous["file"] != request.file or previous["status"] != "applied":
                raise ValueError("Choose an applied transaction for the requested file.")
            if before != previous["after"]:
                raise ValueError("The contract changed since that transaction. Undo the latest change first.")
            after = previous["before"]
        if after is not None and request.undo is None:
            parse(after)
        identity = os.fstat(directory)
        record = {
            "file": request.file, "reason": request.reason, "rule": request.rule, "undo_of": request.undo,
            "before": before, "after": after, "before_sha256": _hash(before), "after_sha256": _hash(after),
            "diff": "".join(difflib.unified_diff(
                (before or "").splitlines(keepends=True), (after or "").splitlines(keepends=True),
                fromfile=request.file if before is not None else "/dev/null",
                tofile=request.file if after is not None else "/dev/null",
            )),
        }
        bound = [str(self.root), identity.st_dev, identity.st_ino, record]
        record["confirmation"] = digest(json.dumps(bound, sort_keys=True, ensure_ascii=False)) if before != after else None
        return record

    def change(self, request: PreviewContract | ConfirmContract) -> dict:
        confirmed = isinstance(request, ConfirmContract)
        if confirmed and os.environ.get("DESIGN_MCP_ALLOW_WRITES") != "1":
            raise ValueError("Writes are disabled. Enable DESIGN_MCP_ALLOW_WRITES=1 for this workspace explicitly.")
        with self.open(write=confirmed) as directory:
            record = self._preview(directory, request)
            if not confirmed:
                return public_receipt(record | {"status": "preview" if record["confirmation"] else "unchanged"})
            if record["confirmation"] != request.confirmation:
                raise ValueError("Confirmation is stale or does not match this change. Run a new preview.")
            record.update(id=uuid4().hex, timestamp=datetime.now(timezone.utc).isoformat(), status="pending")
            with self.audit_dir(directory, create=True) as audit:
                self._recover(directory, audit)
                self._commit(directory, audit, record)
        return public_receipt(record)


def _hash(value: str | None) -> str | None:
    return digest(value) if value is not None else None


def public_receipt(record: dict) -> dict:
    return {key: value for key, value in record.items() if key not in {"before", "after"}}
