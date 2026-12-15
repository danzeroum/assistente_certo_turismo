"""Textos públicos de ajuda, privacidade e termos falam de agência de turismo (D109)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

CONTENT = Path(__file__).resolve().parents[2] / "app" / "web" / "content"
PAGES = sorted(CONTENT.rglob("*.md"))
REAL_ESTATE = re.compile(r"im[oó]ve(?:l|is)|h[oó]spede|corretor|imobili[aá]ria|\bcasas?\b", re.I)


def test_all_pages_are_checked() -> None:
    assert len(PAGES) >= 7


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_page_has_no_real_estate_vocabulary(page: Path) -> None:
    found = REAL_ESTATE.findall(page.read_text("utf-8"))
    assert not found, f"{page.name}: {found}"
