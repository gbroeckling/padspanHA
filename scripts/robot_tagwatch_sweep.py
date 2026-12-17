#!/usr/bin/env python
"""The robot runs' tag watch (custom_components/padspan_ha/vacuum_use.py TagWatch), swept.

    python scripts/robot_tagwatch_sweep.py [runs a setting, default 500]

Runs tests/test_vacuum_run.py's seeded simulation (tagwatch_sim) for 3, 4, 5 and 8
receivers: per-advert noise of 3 to 7 dB, 6 to 30 adverts a receiver at each stop,
a fallen tag shadowed 2.5 to 4 dB on one or two receivers at the first stop heard
from it. It prints, per receiver count, how many falls the readings showed and still
let a stop heard from the fallen tag into calibration (it must be none; a fall never
shown lets its stops in, the tag counting as on), the share of stops before the fall
kept, how many falls ended the run "come off", and for runs with the tag riding the
whole way, the share kept and how many ended "come off" anyway. The suite runs the
same simulation small (test_a_seeded_monte_carlo_of_noisy_adverts_keeps_every_stop_of_a_tag_riding_along).
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 500
    env = {**os.environ, "TAGWATCH_SWEEP": str(runs)}
    return subprocess.call([sys.executable, "-m", "pytest", "-q", "-s", "-p", "no:cacheprovider",
                            "tests/test_vacuum_run.py", "-k", "test_the_tagwatch_sweep"], cwd=ROOT, env=env)


if __name__ == "__main__":
    sys.exit(main())
