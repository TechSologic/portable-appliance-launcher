"""Report launcher progress to the journal and the local operator console."""
import os
from pathlib import Path
import sys


def report(message, *, error=False):
    print(message, file=sys.stderr if error else sys.stdout, flush=True)
    if not os.environ.get("APPLIANCE_LOCAL_SCREEN"):
        return
    if "appliance.maintenance" in Path("/proc/cmdline").read_text().split():
        return
    try:
        with open("/dev/tty1", "w") as screen:
            print("".join(c if c.isprintable() else " " for c in message), file=screen)
    except OSError:
        pass  # The journal still receives progress on a headless host.
