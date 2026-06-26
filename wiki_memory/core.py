from __future__ import annotations

"""
wiki-memory — Writable procedural memory for AI agents with human-in-the-loop approval.

Core module: WikiMemory class with 2-phase commit write mechanism.
Zero external dependencies — stdlib only.
"""

import hashlib
import glob
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Union

logger = logging.getLogger(__name__)


# ── Result dataclasses ─────────────────────────────────────────────────────────


@dataclass
class PrepareResult:
    """Result of a prepare_update() call."""

    token: str
    preview: str
    topic: str
    filename: str
    expires_in: int  # seconds remaining

    def __str__(self) -> str:
        return self.preview


@dataclass
class ConfirmResult:
    """Result of a confirm_update() call."""

    success: bool
    message: str
    filepath: Optional[str] = None

    def __str__(self) -> str:
        return self.message


@dataclass
class _PendingUpdate:
    """Internal: a pending update awaiting confirmation."""

    filepath: str
    filename: str
    topic: str
    content: str  # formatted content to write
    raw_content: str  # original user content
    reason: str
    created_at: float = field(default_factory=time.time)


# ── WikiMemory ─────────────────────────────────────────────────────────────────


class WikiMemory:
    """
    File-based procedural memory for AI agents.

    Provides read, search, and **2-phase commit write** operations
    on a directory of Markdown files. Write operations require explicit
    human approval via a prepare → confirm workflow.

    Args:
        wiki_dir: Root directory containing knowledge files.
        ttl_seconds: Time-to-live for pending update tokens (default: 600s / 10 min).
        subdirs: Additional subdirectories to scan for files (e.g. ["guidelines", "sop"]).
        file_extension: File extension filter (default: ".md").
        content_template: Template for written content. Supports {reason} and {content} placeholders.
    """

    DEFAULT_TEMPLATE = "\n\n---\n## Added by Agent\n**Reason:** {reason}\n\n{content}\n"

    def __init__(
        self,
        wiki_dir: str | Path,
        ttl_seconds: int = 600,
        subdirs: list[str] | None = None,
        file_extension: str = ".md",
        content_template: str | None = None,
    ):
        self.wiki_dir = Path(wiki_dir).resolve()
        self.ttl_seconds = ttl_seconds
        self.subdirs = subdirs or []
        self.file_extension = file_extension
        self.content_template = content_template or self.DEFAULT_TEMPLATE

        self._pending: dict[str, _PendingUpdate] = {}
        self._lock = threading.Lock()

        # Ensure wiki directory exists
        self.wiki_dir.mkdir(parents=True, exist_ok=True)
        for subdir in self.subdirs:
            (self.wiki_dir / subdir).mkdir(parents=True, exist_ok=True)

    # ── File discovery ─────────────────────────────────────────────────────

    def _get_files(self) -> list[str]:
        """Get all wiki files from the root dir and configured subdirs."""
        pattern = f"*{self.file_extension}"
        files: list[str] = []

        # Root directory
        files.extend(glob.glob(str(self.wiki_dir / pattern)))

        # Subdirectories
        for subdir in self.subdirs:
            subdir_path = self.wiki_dir / subdir
            if subdir_path.exists():
                files.extend(glob.glob(str(subdir_path / pattern)))

        return sorted(files)

    def _resolve_filepath(self, topic: str) -> str:
        """Resolve a topic name to a filepath. Creates file if it doesn't exist."""
        # Strip extension if provided
        topic_clean = topic.replace(self.file_extension, "").strip()

        # Check subdirectories first (e.g. "guidelines/ClickHouse" or "sop/analytics")
        if "/" in topic_clean:
            parts = topic_clean.split("/", 1)
            subdir, name = parts[0], parts[1]
            filepath = self.wiki_dir / subdir / f"{name}{self.file_extension}"
            if filepath.exists():
                return str(filepath)
            # Create it
            filepath.parent.mkdir(parents=True, exist_ok=True)
            filepath.write_text(f"# {name}\n\n", encoding="utf-8")
            return str(filepath)

        # Check if it matches a file in any known subdirectory
        for subdir in self.subdirs:
            subdir_path = self.wiki_dir / subdir
            # Try with common suffixes
            for suffix in [
                f"{topic_clean}{self.file_extension}",
                f"{topic_clean}_Guidelines{self.file_extension}",
            ]:
                candidate = subdir_path / suffix
                if candidate.exists():
                    return str(candidate)

        # Fall back to root directory
        filename = f"{topic_clean}{self.file_extension}"
        filepath = self.wiki_dir / filename
        if not filepath.exists():
            filepath.write_text(f"# {topic_clean}\n\n", encoding="utf-8")
        return str(filepath)

    def _page_name(self, filepath: str) -> str:
        """Extract a human-readable page name from a filepath."""
        rel = os.path.relpath(filepath, self.wiki_dir)
        return rel.replace(self.file_extension, "")

    # ── Read operations ────────────────────────────────────────────────────

    def list_pages(self) -> list[str]:
        """
        List all available wiki page names.

        Returns:
            List of page names (relative to wiki_dir, without extension).
        """
        return [self._page_name(f) for f in self._get_files()]

    def read_page(self, topic: str, max_chars: int = 80_000) -> str:
        """
        Read the full content of a wiki page.

        Args:
            topic: Page name or path (e.g. "MySQL_Schema" or "sop/analytics").
            max_chars: Maximum characters to return (default: 80K).

        Returns:
            File content as string, or error message if not found.
        """
        # Try direct match first
        topic_clean = topic.replace(self.file_extension, "").strip()

        for filepath in self._get_files():
            page_name = self._page_name(filepath)
            if page_name.lower() == topic_clean.lower():
                content = Path(filepath).read_text(encoding="utf-8")
                if len(content) > max_chars:
                    content = content[:max_chars] + f"\n\n... (truncated at {max_chars} chars)"
                return content

        # Try partial match
        matches = []
        for filepath in self._get_files():
            page_name = self._page_name(filepath)
            if topic_clean.lower() in page_name.lower():
                matches.append(page_name)

        if matches:
            return f"Page '{topic}' not found. Did you mean: {', '.join(matches)}?"

        return f"Page '{topic}' not found. Available pages: {', '.join(self.list_pages())}"

    def search(self, query: str, context_lines: int = 5, max_results: int = 10) -> str:
        """
        Search across all wiki files for a keyword or phrase.

        Args:
            query: Search term (case-insensitive).
            context_lines: Number of lines to show around each match.
            max_results: Maximum number of matches to return.

        Returns:
            Formatted search results with context.
        """
        if not query or not query.strip():
            return "Please provide a search query."

        query_lower = query.lower().strip()
        results: list[str] = []

        for filepath in self._get_files():
            try:
                content = Path(filepath).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue

            if query_lower not in content.lower():
                continue

            page_name = self._page_name(filepath)
            lines = content.split("\n")
            matches_in_file: list[str] = []

            for i, line in enumerate(lines):
                if query_lower in line.lower():
                    start = max(0, i - context_lines)
                    end = min(len(lines), i + context_lines + 1)
                    snippet = "\n".join(lines[start:end])
                    matches_in_file.append(snippet)

                    if len(results) + len(matches_in_file) >= max_results:
                        break

            if matches_in_file:
                for snippet in matches_in_file:
                    results.append(f"📄 **{page_name}**:\n```\n{snippet}\n```")

            if len(results) >= max_results:
                break

        if not results:
            return f"No results found for '{query}'."

        header = f"Found {len(results)} result(s) for '{query}':\n\n"
        return header + "\n\n---\n\n".join(results)

    # ── Write operations (2-phase commit) ──────────────────────────────────

    def _cleanup_expired(self) -> int:
        """Remove expired pending updates. Returns count removed."""
        now = time.time()
        with self._lock:
            expired = [
                k
                for k, v in self._pending.items()
                if now - v.created_at > self.ttl_seconds
            ]
            for k in expired:
                del self._pending[k]
        return len(expired)

    def prepare_update(self, topic: str, content: str, reason: str) -> PrepareResult:
        """
        Phase 1 of 2-phase commit: prepare an update with preview.

        Generates a preview of the proposed change and a one-time token.
        Does NOT write anything to disk. The token must be passed to
        confirm_update() after explicit human approval.

        Args:
            topic: Target page name (e.g. "ClickHouse_Rules").
            content: The content to add.
            reason: Why this update is being made.

        Returns:
            PrepareResult with token, preview, and metadata.
        """
        self._cleanup_expired()

        filepath = self._resolve_filepath(topic)
        filename = os.path.basename(filepath)

        # Generate one-time token
        raw = f"{topic}:{reason}:{time.time()}"
        token = hashlib.sha256(raw.encode()).hexdigest()[:8]

        # Format the content that will be written
        formatted = self.content_template.format(reason=reason, content=content)

        # Store pending update
        pending = _PendingUpdate(
            filepath=filepath,
            filename=filename,
            topic=topic,
            content=formatted,
            raw_content=content,
            reason=reason,
        )

        with self._lock:
            self._pending[token] = pending

        # Build human-readable preview
        preview = (
            f"📋 **Preview for `{filename}`:**\n\n"
            f"---\n"
            f"## Added by Agent\n"
            f"**Reason:** {reason}\n\n"
            f"{content}\n"
            f"---\n\n"
            f"🔑 Confirmation token: `{token}`\n"
            f"⏳ Expires in {self.ttl_seconds // 60} minutes.\n\n"
            f"👉 Show this preview to the user and ask for confirmation.\n"
            f"After approval, call `confirm_update(token='{token}')`."
        )

        logger.info(f"[WikiMemory] prepare: token='{token}' file='{filename}'")

        return PrepareResult(
            token=token,
            preview=preview,
            topic=topic,
            filename=filename,
            expires_in=self.ttl_seconds,
        )

    def confirm_update(self, token: str) -> ConfirmResult:
        """
        Phase 2 of 2-phase commit: confirm and write the update.

        Must be called ONLY after the user has explicitly approved
        the preview generated by prepare_update().

        Args:
            token: The one-time token from PrepareResult.

        Returns:
            ConfirmResult with success status and message.
        """
        self._cleanup_expired()

        with self._lock:
            pending = self._pending.pop(token, None)

        if pending is None:
            logger.warning(f"[WikiMemory] confirm: token '{token}' not found or expired")
            return ConfirmResult(
                success=False,
                message=(
                    "❌ Token not found or expired. "
                    "Call prepare_update() first to generate a new preview."
                ),
            )

        try:
            with open(pending.filepath, "a", encoding="utf-8") as f:
                f.write(pending.content)

            logger.info(f"[WikiMemory] confirm: written to '{pending.filename}'")
            return ConfirmResult(
                success=True,
                message=f"✅ Successfully saved to `{pending.filename}`!",
                filepath=pending.filepath,
            )
        except Exception as e:
            logger.error(f"[WikiMemory] confirm: write error: {e}")
            return ConfirmResult(
                success=False,
                message=f"❌ Write error: {e}",
            )

    # ── Info ────────────────────────────────────────────────────────────────

    def pending_count(self) -> int:
        """Number of pending (unconfirmed) updates."""
        self._cleanup_expired()
        with self._lock:
            return len(self._pending)

    def __repr__(self) -> str:
        return (
            f"WikiMemory(wiki_dir='{self.wiki_dir}', "
            f"pages={len(self.list_pages())}, "
            f"pending={self.pending_count()})"
        )
