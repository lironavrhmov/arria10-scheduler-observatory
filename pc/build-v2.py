#!/usr/bin/env python3
"""Embed the maintained pure/renderer helpers into the unified UI; no dependencies."""
from pathlib import Path
base=Path(__file__).resolve().parent
path=base/'index-v2.html'
s=path.read_text()
a=s.index('/* BEGIN V2 FUNCTIONS */')
b=s.index('/* END V2 FUNCTIONS */',a)+len('/* END V2 FUNCTIONS */')
s=s[:a]+'/* BEGIN V2 FUNCTIONS */\n'+(base/'v2-functions.js').read_text()+'/* END V2 FUNCTIONS */'+s[b:]
path.write_text(s)
