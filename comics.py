#!/usr/bin/env python3
"""Compatibility entry point for running the complete skill from a checkout."""
from pathlib import Path
import runpy

if __name__ == '__main__':
    runpy.run_path(str(Path(__file__).resolve().parent/'skills'/'novel-to-comics'/'comics.py'), run_name='__main__')
