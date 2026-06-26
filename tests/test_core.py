"""Tests for wiki_memory.core — WikiMemory class."""

import os
import time
import threading
import pytest

from wiki_memory.core import WikiMemory, PrepareResult, ConfirmResult


@pytest.fixture
def wiki_dir(tmp_path):
    """Create a temporary wiki directory with sample files."""
    wiki = tmp_path / "knowledge"
    wiki.mkdir()

    # Create sample pages
    (wiki / "MySQL_Schema.md").write_text(
        "# MySQL Schema\n\n"
        "## users table\n"
        "- user_id INT PRIMARY KEY\n"
        "- name VARCHAR(255)\n"
        "- email VARCHAR(255)\n"
        "- created_at DATETIME\n",
        encoding="utf-8",
    )

    (wiki / "ClickHouse_Rules.md").write_text(
        "# ClickHouse Rules\n\n"
        "## Rule 1: Always use EventDate\n"
        "Every query must include a filter on EventDate.\n\n"
        "## Rule 2: No SELECT *\n"
        "Always specify columns explicitly.\n",
        encoding="utf-8",
    )

    # Create subdirectory with files
    sop = wiki / "sop"
    sop.mkdir()
    (sop / "analytics.md").write_text(
        "# Analytics SOP\n\n"
        "## Step 1: Check data freshness\n"
        "Verify EventDate range before analysis.\n",
        encoding="utf-8",
    )

    guidelines = wiki / "guidelines"
    guidelines.mkdir()
    (guidelines / "General.md").write_text(
        "# General Guidelines\n\n"
        "Be concise. Use LIMIT where appropriate.\n",
        encoding="utf-8",
    )

    return wiki


@pytest.fixture
def memory(wiki_dir):
    """Create a WikiMemory instance with the temporary wiki directory."""
    return WikiMemory(
        wiki_dir=wiki_dir,
        subdirs=["sop", "guidelines"],
        ttl_seconds=60,
    )


# ── List Pages ────────────────────────────────────────────────────────────


class TestListPages:
    def test_lists_all_pages(self, memory):
        pages = memory.list_pages()
        assert len(pages) == 4
        assert "MySQL_Schema" in pages
        assert "ClickHouse_Rules" in pages

    def test_includes_subdirectory_pages(self, memory):
        pages = memory.list_pages()
        # Subdirectory pages include the relative path
        assert any("sop" in p for p in pages)
        assert any("guidelines" in p for p in pages)

    def test_empty_directory(self, tmp_path):
        mem = WikiMemory(wiki_dir=tmp_path / "empty_wiki")
        pages = mem.list_pages()
        assert pages == []


# ── Read Page ─────────────────────────────────────────────────────────────


class TestReadPage:
    def test_read_existing_page(self, memory):
        content = memory.read_page("MySQL_Schema")
        assert "# MySQL Schema" in content
        assert "user_id" in content

    def test_read_case_insensitive(self, memory):
        content = memory.read_page("mysql_schema")
        assert "# MySQL Schema" in content

    def test_read_nonexistent_suggests(self, memory):
        result = memory.read_page("MySQL")
        assert "Did you mean" in result or "not found" in result.lower()

    def test_read_fully_nonexistent(self, memory):
        result = memory.read_page("totally_fake_page_xyz")
        assert "not found" in result.lower()

    def test_read_subdirectory_page(self, memory):
        content = memory.read_page("sop/analytics")
        assert "Analytics SOP" in content

    def test_read_truncation(self, memory):
        content = memory.read_page("MySQL_Schema", max_chars=50)
        assert "truncated" in content


# ── Search ────────────────────────────────────────────────────────────────


class TestSearch:
    def test_search_finds_match(self, memory):
        result = memory.search("EventDate")
        assert "EventDate" in result
        assert "result(s)" in result

    def test_search_case_insensitive(self, memory):
        result = memory.search("eventdate")
        assert "EventDate" in result

    def test_search_no_results(self, memory):
        result = memory.search("xyznonexistent123")
        assert "No results" in result

    def test_search_empty_query(self, memory):
        result = memory.search("")
        assert "provide" in result.lower()

    def test_search_multiple_files(self, memory):
        # "EventDate" appears in ClickHouse_Rules and sop/analytics
        result = memory.search("EventDate")
        assert result.count("📄") >= 2

    def test_search_context_lines(self, memory):
        result = memory.search("user_id", context_lines=2)
        # Should include surrounding lines
        assert "name" in result  # line after user_id


# ── Prepare Update ────────────────────────────────────────────────────────


class TestPrepareUpdate:
    def test_returns_prepare_result(self, memory):
        result = memory.prepare_update(
            topic="ClickHouse_Rules",
            content="Always use LIMIT 1000",
            reason="Safety measure",
        )
        assert isinstance(result, PrepareResult)
        assert len(result.token) == 8
        assert "LIMIT 1000" in result.preview
        assert "Safety measure" in result.preview
        assert result.topic == "ClickHouse_Rules"

    def test_does_not_write_to_disk(self, memory, wiki_dir):
        original = (wiki_dir / "ClickHouse_Rules.md").read_text()
        memory.prepare_update("ClickHouse_Rules", "New rule", "Test")
        after = (wiki_dir / "ClickHouse_Rules.md").read_text()
        assert original == after

    def test_pending_count_increases(self, memory):
        assert memory.pending_count() == 0
        memory.prepare_update("ClickHouse_Rules", "Rule 1", "Test 1")
        assert memory.pending_count() == 1
        memory.prepare_update("MySQL_Schema", "Rule 2", "Test 2")
        assert memory.pending_count() == 2

    def test_creates_new_file_if_not_exists(self, memory, wiki_dir):
        result = memory.prepare_update("Brand_New_Page", "Content", "New page")
        assert result.filename == "Brand_New_Page.md"
        assert (wiki_dir / "Brand_New_Page.md").exists()
        # But the content should NOT be written yet
        content = (wiki_dir / "Brand_New_Page.md").read_text()
        assert "Content" not in content  # Only the header


# ── Confirm Update ────────────────────────────────────────────────────────


class TestConfirmUpdate:
    def test_happy_path(self, memory, wiki_dir):
        prep = memory.prepare_update("ClickHouse_Rules", "New rule text", "Test")
        result = memory.confirm_update(prep.token)

        assert isinstance(result, ConfirmResult)
        assert result.success is True
        assert "Successfully saved" in result.message

        # Verify file was actually written
        content = (wiki_dir / "ClickHouse_Rules.md").read_text()
        assert "New rule text" in content
        assert "Test" in content  # reason

    def test_token_consumed_after_use(self, memory):
        prep = memory.prepare_update("ClickHouse_Rules", "Rule", "Test")
        memory.confirm_update(prep.token)

        # Second use should fail
        result = memory.confirm_update(prep.token)
        assert result.success is False
        assert "not found" in result.message.lower()

    def test_invalid_token(self, memory):
        result = memory.confirm_update("fakefake")
        assert result.success is False
        assert "not found" in result.message.lower()

    def test_pending_count_decreases(self, memory):
        prep = memory.prepare_update("ClickHouse_Rules", "Rule", "Test")
        assert memory.pending_count() == 1
        memory.confirm_update(prep.token)
        assert memory.pending_count() == 0


# ── Token Expiry ──────────────────────────────────────────────────────────


class TestTokenExpiry:
    def test_expired_token_rejected(self, wiki_dir):
        # Very short TTL
        mem = WikiMemory(wiki_dir=wiki_dir, ttl_seconds=1)
        prep = mem.prepare_update("ClickHouse_Rules", "Rule", "Test")

        time.sleep(1.5)  # Wait for expiry

        result = mem.confirm_update(prep.token)
        assert result.success is False
        assert "not found" in result.message.lower() or "expired" in result.message.lower()

    def test_cleanup_removes_expired(self, wiki_dir):
        mem = WikiMemory(wiki_dir=wiki_dir, ttl_seconds=1)
        mem.prepare_update("ClickHouse_Rules", "Rule 1", "Test 1")
        mem.prepare_update("MySQL_Schema", "Rule 2", "Test 2")
        assert mem.pending_count() == 2

        time.sleep(1.5)

        # pending_count triggers cleanup
        assert mem.pending_count() == 0


# ── Thread Safety ─────────────────────────────────────────────────────────


class TestThreadSafety:
    def test_concurrent_prepare_confirm(self, memory):
        """Multiple threads preparing and confirming simultaneously."""
        results = []
        errors = []

        def worker(i):
            try:
                prep = memory.prepare_update(
                    "ClickHouse_Rules", f"Rule {i}", f"Thread {i}"
                )
                result = memory.confirm_update(prep.token)
                results.append(result.success)
            except Exception as e:
                errors.append(str(e))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        assert all(results)
        assert len(results) == 10


# ── Repr ──────────────────────────────────────────────────────────────────


class TestRepr:
    def test_repr_contains_info(self, memory):
        r = repr(memory)
        assert "WikiMemory" in r
        assert "pages=" in r
        assert "pending=" in r


# ── Custom Template ───────────────────────────────────────────────────────


class TestCustomTemplate:
    def test_custom_content_template(self, wiki_dir):
        mem = WikiMemory(
            wiki_dir=wiki_dir,
            content_template="\n<!-- AGENT UPDATE: {reason} -->\n{content}\n",
        )
        prep = mem.prepare_update("ClickHouse_Rules", "Custom content", "Custom reason")
        mem.confirm_update(prep.token)

        content = (wiki_dir / "ClickHouse_Rules.md").read_text()
        assert "<!-- AGENT UPDATE: Custom reason -->" in content
        assert "Custom content" in content
