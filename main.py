#!/usr/bin/env python3
"""Canonical, location-independent Qrawlina application entry point."""
from __future__ import annotations


def main() -> int:
    from qrawlina.crash_diagnostics import launch
    return launch()


if __name__ == "__main__":
    raise SystemExit(main())
