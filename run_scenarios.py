"""Run every scenario script and store the output as test evidence.

Usage:  python run_scenarios.py [--out results]
"""

from __future__ import annotations

import argparse
#import contextlib
import os  ##benim bilgisayarımda hatayı giderdiği için koydum siz commente alıp üstteki line'ı commentten çıkarırsınız
import io
from pathlib import Path

from routing_sim.cli import RoutingShell, run_script
from routing_sim.topology_io import load_network

ROOT = Path(__file__).resolve().parent
SCENARIOS = {
    "01_standard_topology.txt": "standard.json",
    "02_link_failure.txt": "standard.json",
    "03_cost_change.txt": "standard.json",
    "04_partition.txt": "standard.json",
    "05_error_conditions.txt": "standard.json",
    "06_dv_count_to_infinity.txt": "count_to_infinity.json",
    "07_dv_partition.txt": "standard.json",
    "08_scale.txt": "campus8.json",
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="results")
    out_dir = ROOT / parser.parse_args().out
    out_dir.mkdir(parents=True, exist_ok=True)

    for script, topology in SCENARIOS.items():
        buffer = io.StringIO()
        shell = RoutingShell(load_network(ROOT / "topologies" / topology), stdout=buffer)
        shell._print(f"# topology: topologies/{topology}  |  script: scenarios/{script}")
        ##ekleme
        previous_dir = Path.cwd()

        try:
            os.chdir(ROOT)
            errors = run_script(shell, str(ROOT / "scenarios" / script))
        finally:
            os.chdir(previous_dir)
        ##ekleme bitti
        log = out_dir / script.replace(".txt", ".log")
        log.write_text(buffer.getvalue(), encoding="utf-8")
        ##print(f"{script:32} -> {log.relative_to(ROOT)}  ({errors} rejected command(s))")
        ##üstteki line yerine bunu ekledim:
        print(f"{script:32} -> {log}  ({errors} rejected command(s))")

if __name__ == "__main__":
    main()
