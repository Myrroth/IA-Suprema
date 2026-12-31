from __future__ import annotations

from pathlib import Path


def read_memory_stats(
    proc_cgroup: Path = Path("/proc/self/cgroup"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
) -> tuple[int, int] | None:
    """Return (current bytes, hard limit bytes) for this process's cgroup v2."""
    try:
        entries = proc_cgroup.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None

    relative_path = None
    for entry in entries:
        hierarchy, controllers, path, *_ = entry.split(":", 2) if entry.count(":") >= 2 else ("", "", "")
        if hierarchy == "0" and not controllers:
            relative_path = path.lstrip("/")
            break
    if relative_path is None:
        return None

    try:
        root = cgroup_root.resolve()
        group = (root / relative_path).resolve()
        if group != root and root not in group.parents:
            return None
        current = int((group / "memory.current").read_text(encoding="ascii").strip())
        limit_text = (group / "memory.max").read_text(encoding="ascii").strip()
        if limit_text == "max":
            return None
        limit = int(limit_text)
    except (OSError, ValueError):
        return None

    if current < 0 or limit <= 0:
        return None
    return current, limit


def read_memory_peak_bytes(
    proc_cgroup: Path = Path("/proc/self/cgroup"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
) -> int | None:
    """Return the peak charged memory of this cgroup since it was created."""
    try:
        entries = proc_cgroup.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None

    relative_path = None
    for entry in entries:
        parts = entry.split(":", 2)
        if len(parts) == 3 and parts[0] == "0" and parts[1] == "":
            relative_path = parts[2].lstrip("/")
            break
    if relative_path is None:
        return None

    try:
        root = cgroup_root.resolve()
        group = (root / relative_path).resolve()
        if group != root and root not in group.parents:
            return None
        peak = int((group / "memory.peak").read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None
    return peak if peak >= 0 else None


def _read_unified_cgroup_path(proc_file: Path) -> str | None:
    try:
        for line in proc_file.read_text(encoding="utf-8").splitlines():
            parts = line.split(":", 2)
            if len(parts) == 3 and parts[0] == "0" and parts[1] == "":
                return "/" + parts[2].strip("/")
    except OSError:
        return None
    return None


def read_luma_cgroup_stats(
    proc_root: Path = Path("/proc"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
    *,
    app_memory_budget_bytes: int = 4 * 1024 * 1024 * 1024,
) -> dict[str, float] | None:
    """Measure disjoint cgroups containing this evaluator and local inference processes.

    Parent/child cgroups are deduplicated because an ancestor's memory.current already
    includes its descendants. The returned effective limit is bounded by the Luma-wide
    memory budget and by the tightest individual cgroup headroom.
    """
    if (
        isinstance(app_memory_budget_bytes, bool)
        or not isinstance(app_memory_budget_bytes, int)
        or app_memory_budget_bytes <= 0
    ):
        return None
    own_path = _read_unified_cgroup_path(proc_root / "self" / "cgroup")
    if own_path is None:
        return None
    paths = {own_path}
    found_model = False
    markers = ("llama-server", "llama_server", "ollama runner", "ollama_llama_server")
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return None
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            command = (entry / "cmdline").read_bytes().replace(bytes((0,)), b" ").decode(
                "utf-8", errors="replace"
            )