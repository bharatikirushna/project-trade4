#!/usr/bin/env python3
"""Copy core/nsecore.py into every nse-* skill folder (and the shipped F&O
universe into the skills that scan). Run after editing core/nsecore.py."""
import os, shutil, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "core", "nsecore.py")
UNI = os.path.join(ROOT, "nse-data", "fno_universe.json")
NEEDS_UNIVERSE = {"nse-scanner", "nse-news"}

def skills():
    return sorted(d for d in os.listdir(ROOT) if d.startswith("nse-") and os.path.isdir(os.path.join(ROOT, d)))

def main():
    for d in skills():
        shutil.copyfile(SRC, os.path.join(ROOT, d, "nsecore.py"))
        if d in NEEDS_UNIVERSE:
            shutil.copyfile(UNI, os.path.join(ROOT, d, "fno_universe.json"))
        print("synced", d)

if __name__ == "__main__":
    main()
