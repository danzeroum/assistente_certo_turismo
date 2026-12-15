"""Dinheiro em texto (centavos → "R$ 1.234,56"). Puro, sem I/O."""

from __future__ import annotations


def brl(cents: int) -> str:
    """12345678 → "R$ 123.456,78"."""
    reais, centavos = divmod(cents, 100)
    return f"R$ {reais:,}".replace(",", ".") + f",{centavos:02d}"
