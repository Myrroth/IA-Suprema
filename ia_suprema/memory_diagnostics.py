from __future__ import annotations

from pathlib import Path
from typing import Any


def _read_meminfo(path: Path) -> dict[str, int]:
    values: dict[str, int] = {}
    for line in path.read_text(encoding="ascii").splitlines():
        key, separator, remainder = line.partition(":")
        if not separator:
            continue
        parts = remainder.split()
        if not parts:
            continue
        try:
            value = int(parts[0])
        except ValueError:
            continue
        unit = parts[1].lower() if len(parts) > 1 else ""
        values[key] = value * (1024 if unit == "kb" else 1)
    return values


def _process_memory(entry: Path) -> dict[str, Any] | None:
    try:
        pid = int(entry.name)
        fields: dict[str, str] = {}
        for line in (entry / "status").read_text(encoding="ascii").splitlines():
            key, separator, value = line.partition(":")
            if separator:
                fields[key] = value.strip()

        rss_kib = int(fields.get("VmRSS", "0 kB").split()[0])
        swap_kib = int(fields.get("VmSwap", "0 kB").split()[0])
        if rss_kib <= 0:
            return None

        name = fields.get("Name", "processo desconhecido")
        label = name
        try:
            raw_args = (entry / "cmdline").read_bytes().split(b"\0")
            executable = Path(raw_args[0].decode("utf-8", errors="replace")).name if raw_args and raw_args[0] else ""
            # Show only the script's basename for Python processes; never expose
            # arbitrary command-line arguments that could contain credentials.
            script = ""
            if executable.startswith("python") and len(raw_args) > 1 and raw_args[1]:
                candidate = raw_args[1].decode("utf-8", errors="replace")
                if not candidate.startswith("-"):
                    script = Path(candidate).name
            if executable and executable != name:
                label = executable
            if script:
                label = f"{label} ({script})"
        except (OSError, ValueError):
            pass

        return {
            "pid": pid,
            "name": label[:80],
            "rss": rss_kib * 1024,
            "swap": swap_kib * 1024,
        }
    except (OSError, ValueError, IndexError, PermissionError):
        # Processes can exit or become inaccessible while /proc is being read.
        return None


def format_bytes(value: int) -> str:
    amount = float(max(0, value))
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TiB"


def analyze_memory_usage(proc_root: Path = Path("/proc"), top_n: int = 10) -> str:
    """Read Linux memory counters and top resident processes without modifying anything."""
    proc_root = Path(proc_root)
    try:
        memory = _read_meminfo(proc_root / "meminfo")
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Não foi possível ler {proc_root / 'meminfo'}: {exc}") from exc

    total = memory.get("MemTotal")
    available = memory.get("MemAvailable")
    if not total or available is None:
        raise RuntimeError("O kernel não forneceu MemTotal e MemAvailable em /proc/meminfo.")

    used = max(0, total - available)
    cache = max(
        0,
        memory.get("Cached", 0) + memory.get("SReclaimable", 0) - memory.get("Shmem", 0),
    )
    swap_total = memory.get("SwapTotal", 0)
    swap_free = memory.get("SwapFree", 0)
    swap_used = max(0, swap_total - swap_free)

    processes: list[dict[str, Any]] = []
    scanned = 0
    try:
        entries = proc_root.iterdir()
        for entry in entries:
            if not entry.name.isdecimal():
                continue
            scanned += 1
            if scanned > 20000:
                break
            item = _process_memory(entry)
            if item is not None:
                processes.append(item)
    except OSError as exc:
        raise RuntimeError(f"Não foi possível listar processos em {proc_root}: {exc}") from exc

    processes.sort(key=lambda item: item["rss"], reverse=True)
    top = processes[: max(1, min(int(top_n), 20))]

    lines = [
        "DIAGNÓSTICO DE MEMÓRIA (somente leitura)",
        f"RAM física total: {format_bytes(total)}",
        f"Em uso estimado: {format_bytes(used)} ({used / total * 100:.1f}%)",
        f"Disponível para novos programas: {format_bytes(available)}",
        f"RAM livre imediatamente: {format_bytes(memory.get('MemFree', 0))}",
        f"Cache recuperável: {format_bytes(cache)}",
        f"Swap: {format_bytes(swap_used)} usados de {format_bytes(swap_total)}",
        "",
        f"MAIORES PROCESSOS POR RAM RESIDENTE (RSS; {len(processes)} processos lidos):",
    ]
    if top:
        for index, process in enumerate(top, 1):
            lines.append(
                f"{index}. {format_bytes(process['rss'])} — {process['name']} (PID {process['pid']})"
                + (f"; swap {format_bytes(process['swap'])}" if process["swap"] else "")
            )
    else:
        lines.append("Nenhum processo com RSS disponível foi encontrado.")

    lines.extend([
        "",
        "Observação: RSS é uma estimativa por processo; bibliotecas e páginas compartilhadas "
        "podem aparecer em mais de um processo. Por isso, a soma da lista não equivale ao uso "
        "total de RAM. A memória disponível já considera cache que o Linux pode recuperar.",
    ])
    if scanned > 20000:
        lines.append("AVISO: a leitura foi limitada a 20.000 entradas de /proc.")
    return "\n".join(lines)
