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
            comm = (entry / "comm").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        searchable = (command + " " + comm).casefold()
        if not any(marker in searchable for marker in markers):
            continue
        process_path = _read_unified_cgroup_path(entry / "cgroup")
        if process_path is not None:
            paths.add(process_path)
            found_model = True
    if not found_model:
        return None

    # Keep the highest discovered ancestors; a parent memory.current already
    # includes its child cgroups, so count that subtree only once.
    roots: list[str] = []
    for candidate in sorted(paths, key=lambda item: (len(item), item)):
        if any(
            parent == "/"
            or candidate == parent
            or candidate.startswith(parent.rstrip("/") + "/")
            for parent in roots
        ):
            continue
        roots.append(candidate)

    try:
        resolved_root = cgroup_root.resolve()
        total_current = 0
        cpu_total_usec = 0
        cpu_complete = True
        group_free: list[int] = []
        for relative in roots:
            group = (resolved_root / relative.lstrip("/")).resolve()
            if group != resolved_root and resolved_root not in group.parents:
                return None
            current = int((group / "memory.current").read_text(encoding="ascii").strip())
            if current < 0:
                return None
            total_current += current

            max_path = group / "memory.max"
            if not max_path.is_file():
                return None
            limit_text = max_path.read_text(encoding="ascii").strip()
            if limit_text == "max":
                # The application budget alone is not proof of the cgroup's real limit.
                return None
            limit = int(limit_text)
            if limit <= 0 or current > limit:
                return None
            group_free.append(limit - current)

            cpu_path = group / "cpu.stat"
            if not cpu_path.is_file():
                cpu_complete = False
            else:
                usage = None
                for line in cpu_path.read_text(encoding="ascii").splitlines():
                    parts = line.split()
                    if len(parts) == 2 and parts[0] == "usage_usec":
                        usage = int(parts[1])
                        break
                if usage is None or usage < 0:
                    cpu_complete = False
                else:
                    cpu_total_usec += usage
    except (OSError, ValueError):
        return None

    global_free = app_memory_budget_bytes - total_current
    effective_free = min(global_free, sum(group_free)) if group_free else global_free
    effective_limit = total_current + max(0, effective_free)
    result = {
        "memory_bytes": float(total_current),
        "memory_limit_bytes": float(effective_limit),
        "cgroup_count": float(len(roots)),
    }
    if cpu_complete:
        result["cpu_seconds"] = float(cpu_total_usec) / 1_000_000
    return result


def read_luma_memory_stats(
    proc_root: Path = Path("/proc"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
    *,
    app_memory_budget_bytes: int = 4 * 1024 * 1024 * 1024,
) -> tuple[int, int] | None:
    """Return aggregate current bytes/effective limit for the evaluator plus model groups."""
    stats = read_luma_cgroup_stats(
        proc_root, cgroup_root, app_memory_budget_bytes=app_memory_budget_bytes
    )
    if stats is None:
        return None
    return int(stats["memory_bytes"]), int(stats["memory_limit_bytes"])
