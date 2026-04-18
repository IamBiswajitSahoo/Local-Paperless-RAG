"""Shared fixtures for agent tool tests."""

import os
import pytest
from pathlib import Path


@pytest.fixture
def vault_dir(tmp_path):
    """Create a temporary vault directory and set VAULT_ROOT."""
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "raw").mkdir()
    (vault / "wiki").mkdir()
    (vault / "wiki" / "documents").mkdir()
    os.environ["VAULT_ROOT"] = str(vault)
    yield vault
    os.environ.pop("VAULT_ROOT", None)


@pytest.fixture
def sample_file(vault_dir):
    """Create a sample markdown file in the vault."""
    f = vault_dir / "wiki" / "documents" / "test-doc.md"
    f.write_text(
        "---\ntitle: Test Doc\ntags: [test]\n---\n\nLine 1\nLine 2\nLine 3\nLine 4\nLine 5\n",
        encoding="utf-8",
    )
    return f
