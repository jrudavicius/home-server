"""Use production recovery with a short local poll and deterministic race barriers."""

from pathlib import Path
import sys
import time

sys.path.insert(0, "/app")
import coordinator


sync = Path("/sync")


def barrier(name, key):
    gate = sync / name
    if gate.exists() and gate.read_text().strip() == key:
        (sync / (name + "-arrived")).touch()
        until = time.monotonic() + 40
        while gate.exists() and time.monotonic() < until:
            time.sleep(0.05)


class InstrumentedRPC(coordinator.RPC):
    def call(self, method, params):
        if method == "torrent_reannounce":
            key, = params["ids"]
            barrier("guarded", key)
            evidence = sync / "requests"
            with evidence.open("a") as out:
                print(key, file=out)
            evidence.chmod(0o644)  # The host CI runner may have a different UID.
        return super().call(method, params)


class InstrumentedRecovery(coordinator.Recovery):
    def dispatch(self, key, expected, event):
        barrier("selected", key)
        return super().dispatch(key, expected, event)


coordinator.RPC, coordinator.Recovery = InstrumentedRPC, InstrumentedRecovery
coordinator.main(interval=0.5)
