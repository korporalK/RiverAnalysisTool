# -*- coding: utf-8 -*-
"""
river_analysis._resources
=========================

Hardware-aware dynamic worker sizing and thread pinning (zero ArcPy).
Inspects physical/logical CPU cores, live available RAM, and free disk space so
the extraction engine automatically saturates available compute safely without
exceeding memory budgets or remote STAC provider rate limits.
"""

from __future__ import annotations

import ctypes
import multiprocessing
import os
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Sequence, Tuple, Union


@dataclass(frozen=True)
class HardwareProfile:
    """Snapshot of host compute, memory, and storage capacity."""

    physical_cores: int
    logical_cores: int
    total_ram_gb: float
    available_ram_gb: float
    free_disk_gb: float


@dataclass(frozen=True)
class WorkerPlan:
    """Resolved concurrency and thread-pinning budget for a run."""

    parallel_years: int
    chunk_workers: int
    max_pc_downloads: int
    max_s2_downloads: int
    tile_workers: int
    band_workers: int
    inner_threads: int
    effective_cpu_workers: int
    ram_cap_workers: int
    cpu_budget: int
    hw: HardwareProfile


def _existing_path_for_disk(work_dir: Optional[str]) -> str:
    cur = os.path.abspath(work_dir) if work_dir else os.getcwd()
    while cur and not os.path.exists(cur):
        nxt = os.path.dirname(cur)
        if nxt == cur:
            break
        cur = nxt
    return cur if (cur and os.path.exists(cur)) else os.getcwd()


def _detect_ram_gb() -> tuple[float, float]:
    """Return (total_ram_gb, available_ram_gb) using OS APIs with safe fallback."""
    if sys.platform.startswith("win"):
        try:
            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                gb = float(1024 ** 3)
                return (round(stat.ullTotalPhys / gb, 2), round(stat.ullAvailPhys / gb, 2))
        except Exception:
            pass
    elif os.path.isfile("/proc/meminfo"):
        try:
            mem_kb: dict[str, int] = {}
            with open("/proc/meminfo", "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    parts = line.split()
                    if len(parts) >= 2:
                        key = parts[0].rstrip(":")
                        if key in ("MemTotal", "MemAvailable", "MemFree"):
                            mem_kb[key] = int(parts[1])
            if "MemTotal" in mem_kb:
                tot = mem_kb["MemTotal"] / (1024.0 * 1024.0)
                avail_kb = mem_kb.get("MemAvailable", mem_kb.get("MemFree", int(mem_kb["MemTotal"] * 0.5)))
                return (round(tot, 2), round(avail_kb / (1024.0 * 1024.0), 2))
        except Exception:
            pass

    try:
        import psutil  # type: ignore

        vm = psutil.virtual_memory()
        gb = float(1024 ** 3)
        return (round(vm.total / gb, 2), round(vm.available / gb, 2))
    except Exception:
        return (8.0, 4.0)


def _detect_physical_cores(logical_cores: int) -> int:
    try:
        import psutil  # type: ignore

        phys = psutil.cpu_count(logical=False)
        if phys and int(phys) >= 1:
            return int(phys)
    except Exception:
        pass

    if os.path.isfile("/proc/cpuinfo"):
        try:
            pairs = set()
            phys_id = None
            core_id = None
            with open("/proc/cpuinfo", "r", encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    line = raw.strip()
                    if not line:
                        if phys_id is not None and core_id is not None:
                            pairs.add((phys_id, core_id))
                        phys_id = None
                        core_id = None
                    elif line.startswith("physical id"):
                        phys_id = line.split(":", 1)[1].strip()
                    elif line.startswith("core id"):
                        core_id = line.split(":", 1)[1].strip()
                if phys_id is not None and core_id is not None:
                    pairs.add((phys_id, core_id))
            if pairs:
                return max(1, len(pairs))
        except Exception:
            pass

    return max(1, logical_cores // 2) if logical_cores >= 4 else max(1, logical_cores)


def detect_hardware_profile(work_dir: Optional[str] = None) -> HardwareProfile:
    """Detect physical/logical cores, RAM, and free disk space on the current host."""
    logical_cores = max(1, int(os.cpu_count() or 1))
    physical_cores = max(1, min(logical_cores, _detect_physical_cores(logical_cores)))
    total_ram_gb, avail_ram_gb = _detect_ram_gb()
    try:
        free_disk_gb = round(shutil.disk_usage(_existing_path_for_disk(work_dir)).free / float(1024 ** 3), 2)
    except Exception:
        free_disk_gb = 0.0
    return HardwareProfile(
        physical_cores=physical_cores,
        logical_cores=logical_cores,
        total_ram_gb=float(total_ram_gb),
        available_ram_gb=float(avail_ram_gb),
        free_disk_gb=float(free_disk_gb),
    )


def resolve_worker_python_executable() -> Optional[str]:
    """
    Return a Python executable suitable for spawning worker subprocesses, or ``None``.

    Returns ``None`` when subprocess pools are disabled via environment variable or
    inside daemon processes. When invoked from an embedded GUI host such as
    ``ArcGISPro.exe``, resolves the paired ``python.exe`` under ``sys.exec_prefix``.
    """
    if os.environ.get("RIVER_ANALYSIS_DISABLE_SUBPROCESS_POOL", "").strip().lower() in ("1", "true", "yes"):
        return None
    try:
        if multiprocessing.current_process().daemon:
            return None
    except Exception:
        return None

    exe_path = sys.executable or ""
    exe_name = os.path.basename(exe_path).lower()
    if exe_path and "python" in exe_name and os.path.isfile(exe_path):
        return exe_path

    exec_prefix = getattr(sys, "exec_prefix", "") or ""
    if exec_prefix:
        candidates = (
            [os.path.join(exec_prefix, "python.exe"), os.path.join(exec_prefix, "Scripts", "python.exe")]
            if sys.platform.startswith("win")
            else [os.path.join(exec_prefix, "bin", "python3"), os.path.join(exec_prefix, "bin", "python")]
        )
        for cand in candidates:
            if os.path.isfile(cand):
                return cand
    return None


def can_spawn_worker_processes() -> bool:
    """
    Return True when spawning Python worker subprocesses is safe.

    Works both from standard ``python`` CLI/library sessions and embedded GUI hosts
    such as ``ArcGISPro.exe`` when a paired Python interpreter exists in ``sys.exec_prefix``.
    """
    return resolve_worker_python_executable() is not None


def get_worker_mp_context() -> Optional[multiprocessing.context.BaseContext]:
    """
    Return a ``spawn`` multiprocessing context configured for safe worker spawning.

    Ensures the package parent directory is on ``PYTHONPATH`` so spawned workers from
    embedded hosts like ``ArcGISPro.exe`` can always import ``river_analysis``.
    """
    py_exe = resolve_worker_python_executable()
    if py_exe is None:
        return None

    pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if os.path.isdir(pkg_parent):
        existing_pp = os.environ.get("PYTHONPATH", "")
        parts = [p for p in existing_pp.split(os.pathsep) if p]
        norm_parent = os.path.normcase(os.path.abspath(pkg_parent))
        if not any(os.path.normcase(os.path.abspath(p)) == norm_parent for p in parts):
            os.environ["PYTHONPATH"] = os.pathsep.join([pkg_parent, *parts]) if parts else pkg_parent

    ctx = multiprocessing.get_context("spawn")
    if hasattr(ctx, "set_executable"):
        try:
            ctx.set_executable(py_exe)
        except Exception:
            pass
    return ctx


def make_process_pool(
    max_workers: int,
    *,
    max_tasks_per_child: Optional[int] = None,
) -> ProcessPoolExecutor:
    """Create a ``ProcessPoolExecutor`` using ``get_worker_mp_context()`` and clean worker recycling."""
    ctx = get_worker_mp_context()
    kwargs: dict[str, Any] = {"max_workers": max(1, int(max_workers))}
    if ctx is not None:
        kwargs["mp_context"] = ctx
    if max_tasks_per_child is not None and sys.version_info >= (3, 11):
        kwargs["max_tasks_per_child"] = max(1, int(max_tasks_per_child))
    return ProcessPoolExecutor(**kwargs)


def apply_worker_thread_limits(inner_threads: int) -> int:
    """Pin BLAS/NumExpr/OpenMP/GDAL inner threads to avoid multi-process oversubscription."""
    t = max(1, int(inner_threads))
    val = str(t)
    for var in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "GDAL_NUM_THREADS",
    ):
        os.environ[var] = val
    ne = sys.modules.get("numexpr")
    if ne is not None and hasattr(ne, "set_num_threads"):
        try:
            ne.set_num_threads(t)
        except Exception:
            pass
    return t


def parse_auto_int(value: Any) -> Optional[int]:
    """Parse ``auto``/``0``/``None`` as ``None``, otherwise a positive integer."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"Expected positive integer or 'auto', got boolean {value!r}")
    if isinstance(value, (int, float)):
        iv = int(value)
        if iv == 0:
            return None
        if iv < 0:
            raise ValueError(f"Expected positive integer or 'auto', got {value!r}")
        return iv
    raw = str(value).strip().lower()
    if raw in ("", "auto", "none", "0"):
        return None
    iv = int(raw)
    if iv < 0:
        raise ValueError(f"Expected positive integer or 'auto', got {value!r}")
    return None if iv == 0 else iv


def _estimate_gb_per_worker(target_resolution_m: Union[float, str]) -> float:
    if isinstance(target_resolution_m, str):
        tok = target_resolution_m.strip().lower()
        if tok == "adaptive":
            return 2.5
        try:
            res_m = float(tok)
        except ValueError:
            return 2.8
    else:
        res_m = float(target_resolution_m)
    if res_m <= 12.0:
        return 3.5
    if res_m <= 22.0:
        return 2.8
    return 2.2


def compute_worker_plan(
    *,
    n_years: int = 1,
    n_chunks: int = 1,
    source_mode: str = "nogee_stac",
    target_resolution_m: Union[float, str] = 20.0,
    work_dir: Optional[str] = None,
    requested_parallel_years: Optional[int] = None,
    requested_chunk_workers: Optional[int] = None,
    requested_pc_downloads: Optional[int] = None,
    requested_s2_downloads: Optional[int] = None,
    requested_tile_workers: Optional[int] = None,
    requested_band_workers: Optional[int] = None,
    hw: Optional[HardwareProfile] = None,
    allow_subprocess: Optional[bool] = None,
) -> WorkerPlan:
    """Compute hardware-aware worker, download semaphore, and inner-thread limits."""
    hw_prof = hw or detect_hardware_profile(work_dir)
    logical = max(1, int(hw_prof.logical_cores))
    physical = max(1, int(hw_prof.physical_cores))

    if logical <= 2:
        cpu_budget = 1
    elif logical <= 4:
        cpu_budget = logical - 1
    else:
        cpu_budget = max(physical, min(logical - 2, int(round(physical * 1.25))))

    reserve_gb = max(2.5, min(6.0, 0.12 * float(hw_prof.total_ram_gb)))
    if hw_prof.available_ram_gb > 3.5:
        usable_ram_gb = max(
            1.5,
            min(float(hw_prof.available_ram_gb) - 2.0, float(hw_prof.total_ram_gb) - reserve_gb),
        )
    else:
        usable_ram_gb = max(1.5, float(hw_prof.available_ram_gb) * 0.85)

    gb_per_worker = _estimate_gb_per_worker(target_resolution_m)
    ram_cap_workers = max(1, int(usable_ram_gb // gb_per_worker))
    effective_cpu_workers = max(1, min(cpu_budget, ram_cap_workers))

    spawn_ok = can_spawn_worker_processes() if allow_subprocess is None else bool(allow_subprocess)
    years_count = max(1, int(n_years))
    chunks_count = max(1, int(n_chunks))

    if requested_parallel_years is not None:
        parallel_years = max(1, min(int(requested_parallel_years), years_count))
    elif spawn_ok:
        parallel_years = max(1, min(effective_cpu_workers, years_count))
    else:
        parallel_years = 1

    if requested_chunk_workers is not None:
        chunk_workers = max(1, int(requested_chunk_workers)) if spawn_ok else 1
    elif spawn_ok and chunks_count > 1:
        chunk_workers = max(1, min(chunks_count, effective_cpu_workers // max(1, parallel_years)))
    else:
        chunk_workers = 1

    max_pc_downloads = (
        max(1, int(requested_pc_downloads))
        if requested_pc_downloads is not None
        else min(3, max(1, parallel_years))
    )
    max_s2_downloads = (
        max(1, int(requested_s2_downloads))
        if requested_s2_downloads is not None
        else min(3, max(1, parallel_years))
    )
    active_dl = max(1, min(parallel_years, max_pc_downloads + max_s2_downloads))

    if str(source_mode or "").strip().lower() == "local_tiles":
        max_pc_downloads = min(parallel_years, max_pc_downloads)
        max_s2_downloads = min(parallel_years, max_s2_downloads)

    tile_workers = (
        max(1, int(requested_tile_workers))
        if requested_tile_workers is not None
        else max(2, min(6, max(2, (12 // active_dl) + 1)))
    )
    band_workers = (
        max(1, int(requested_band_workers))
        if requested_band_workers is not None
        else max(2, min(8, logical // max(1, parallel_years * chunk_workers)))
    )
    inner_threads = max(1, min(4, logical // max(1, parallel_years * chunk_workers)))

    return WorkerPlan(
        parallel_years=parallel_years,
        chunk_workers=chunk_workers,
        max_pc_downloads=max_pc_downloads,
        max_s2_downloads=max_s2_downloads,
        tile_workers=tile_workers,
        band_workers=band_workers,
        inner_threads=inner_threads,
        effective_cpu_workers=effective_cpu_workers,
        ram_cap_workers=ram_cap_workers,
        cpu_budget=cpu_budget,
        hw=hw_prof,
    )


def compute_tail_chunk_workers(remaining_years: int, total_cpu_slots: int, max_chunks: int = 4) -> int:
    """Dynamically allocate idle CPU slots across chunks for tail / single-year runs."""
    if not can_spawn_worker_processes():
        return 1
    rem = max(1, int(remaining_years))
    slots = max(1, int(total_cpu_slots))
    return max(1, min(int(max_chunks), slots // rem))


@dataclass(frozen=True)
class DispatchDecision:
    """Live per-job concurrency decision produced by :class:`DynamicDispatchGovernor`."""

    provider: str
    chunk_workers: int
    tile_workers: int
    band_workers: int
    inner_threads: int
    est_ram_gb: float
    avail_ram_gb: float
    effective_avail_ram_gb: float
    active_s2_dl: int
    active_pc_dl: int
    s2_dl_cap: int
    pc_dl_cap: int


class DynamicDispatchGovernor:
    """
    Live hardware- and phase-aware dispatcher for multi-year extraction pools.

    Separately tracks per-provider active downloads (never blocking pool worker slots
    with sleeping semaphore waiters), monitors live available RAM with anti-burst
    startup reservations, and boosts unused-provider concurrency or tail chunking
    as queues drain.
    """

    def __init__(
        self,
        *,
        work_dir: Optional[str] = None,
        source_mode: str = "nogee_stac",
        requested_parallel_years: Optional[int] = None,
        requested_pc_downloads: Optional[int] = None,
        requested_s2_downloads: Optional[int] = None,
        requested_tile_workers: Optional[int] = None,
        requested_band_workers: Optional[int] = None,
        requested_chunk_workers: Optional[int] = None,
        startup_reserve_ttl_s: float = 25.0,
        hw_provider: Optional[Callable[[], HardwareProfile]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.work_dir = work_dir
        self.source_mode = str(source_mode or "nogee_stac").strip().lower()
        self.requested_parallel_years = requested_parallel_years
        self.requested_pc_downloads = requested_pc_downloads
        self.requested_s2_downloads = requested_s2_downloads
        self.requested_tile_workers = requested_tile_workers
        self.requested_band_workers = requested_band_workers
        self.requested_chunk_workers = requested_chunk_workers
        self.startup_reserve_ttl_s = max(0.0, float(startup_reserve_ttl_s))
        self._hw_provider = hw_provider or (lambda: detect_hardware_profile(self.work_dir))
        self._clock = clock or time.monotonic
        self._reservations: Dict[int, Tuple[float, float]] = {}

        hw0 = self._hw_provider()
        logical = max(1, int(hw0.logical_cores))
        physical = max(1, int(hw0.physical_cores))
        if logical <= 2:
            cpu_budget = 1
        elif logical <= 4:
            cpu_budget = logical - 1
        else:
            cpu_budget = max(physical, min(logical - 2, int(round(physical * 1.25))))
        total_ram_slots = max(1, int(float(hw0.total_ram_gb) // 2.2))

        spawn_ok = can_spawn_worker_processes() if hw_provider is None else True
        if requested_parallel_years is not None:
            self.max_pool_workers = max(1, int(requested_parallel_years)) if spawn_ok else 1
        elif spawn_ok:
            self.max_pool_workers = max(1, min(cpu_budget, total_ram_slots))
        else:
            self.max_pool_workers = 1

    def _pending_reserve_gb(self, now: float) -> float:
        expired = [yr for yr, (ts, _) in self._reservations.items() if (now - ts) >= self.startup_reserve_ttl_s]
        for yr in expired:
            self._reservations.pop(yr, None)
        return sum(est for _, est in self._reservations.values())

    def record_dispatch(self, year: int, est_ram_gb: float) -> None:
        self._reservations[int(year)] = (float(self._clock()), float(est_ram_gb))

    def clear_reservation(self, year: int) -> None:
        self._reservations.pop(int(year), None)

    def download_caps(self, hw: HardwareProfile, pc_queued: int, s2_queued: int) -> Tuple[int, int]:
        phys = max(1, int(hw.physical_cores))
        pc_dl = (
            max(1, int(self.requested_pc_downloads))
            if self.requested_pc_downloads is not None
            else max(1, min(4, phys // 2))
        )
        s2_dl = (
            max(1, int(self.requested_s2_downloads))
            if self.requested_s2_downloads is not None
            else max(1, min(3, max(1, phys // 3)))
        )
        if (
            self.requested_s2_downloads is None
            and pc_queued == 0
            and s2_queued > s2_dl
            and phys >= 8
            and float(hw.available_ram_gb) >= 12.0
        ):
            s2_dl = min(4, s2_dl + 1)
        if (
            self.requested_pc_downloads is None
            and s2_queued == 0
            and pc_queued > pc_dl
            and phys >= 8
            and float(hw.available_ram_gb) >= 10.0
        ):
            pc_dl = min(5, pc_dl + 1)
        return (min(self.max_pool_workers, pc_dl), min(self.max_pool_workers, s2_dl))

    def estimate_job_ram_gb(self, provider: str, target_resolution_m: Union[float, str]) -> float:
        if self.source_mode == "local_tiles" or provider == "local":
            return 2.4
        if isinstance(target_resolution_m, str):
            tok = target_resolution_m.strip().lower()
            res_m = 20.0 if tok == "adaptive" else float(tok)
        else:
            res_m = float(target_resolution_m)
        if provider == "s2":
            if res_m <= 12.0:
                return 4.2
            if res_m <= 22.0:
                return 3.6
            return 2.8
        if res_m <= 12.0:
            return 3.5
        if res_m <= 22.0:
            return 2.8
        return 2.0

    @staticmethod
    def min_headroom_gb(hw: HardwareProfile) -> float:
        return max(3.5, min(5.5, 0.12 * float(hw.total_ram_gb)))

    def pick_next_dispatch(
        self,
        s2_queue: Sequence[int],
        pc_queue: Sequence[int],
        active_jobs: Dict[int, Tuple[str, str]],
        *,
        max_chunks: int = 4,
        s2_res_m: Union[float, str] = 20.0,
        pc_res_m: Union[float, str] = 30.0,
    ) -> Optional[DispatchDecision]:
        if len(active_jobs) >= self.max_pool_workers or (not s2_queue and not pc_queue):
            return None

        hw = self._hw_provider()
        now = float(self._clock())
        effective_avail = max(0.0, float(hw.available_ram_gb) - self._pending_reserve_gb(now))
        headroom = self.min_headroom_gb(hw)
        pc_cap, s2_cap = self.download_caps(hw, len(pc_queue), len(s2_queue))
        active_s2_dl = sum(1 for prov, phase in active_jobs.values() if prov == "s2" and phase == "downloading")
        active_pc_dl = sum(1 for prov, phase in active_jobs.values() if prov == "pc" and phase == "downloading")

        candidates: list[Tuple[str, float, int]] = []
        if self.source_mode == "local_tiles":
            if s2_queue:
                candidates.append(("local", self.estimate_job_ram_gb("local", s2_res_m), 0))
            elif pc_queue:
                candidates.append(("local", self.estimate_job_ram_gb("local", pc_res_m), 0))
        else:
            if s2_queue and active_s2_dl < s2_cap:
                candidates.append(("s2", self.estimate_job_ram_gb("s2", s2_res_m), active_s2_dl))
            if pc_queue and active_pc_dl < pc_cap:
                candidates.append(("pc", self.estimate_job_ram_gb("pc", pc_res_m), active_pc_dl))

        for prov, est_ram, active_prov_dl in candidates:
            if len(active_jobs) > 0 and (effective_avail - est_ram) < headroom:
                continue

            remaining_total = len(s2_queue) + len(pc_queue) + len(active_jobs)
            if self.requested_chunk_workers is not None:
                cw = max(1, int(self.requested_chunk_workers)) if can_spawn_worker_processes() else 1
            else:
                cw_tail = compute_tail_chunk_workers(remaining_total, self.max_pool_workers, max_chunks=max_chunks)
                extra_ram = max(0.0, (effective_avail - est_ram) - headroom)
                ram_cw = 1 + int(extra_ram // 1.5)
                cw = max(1, min(cw_tail, ram_cw))

            tile_workers = (
                max(1, int(self.requested_tile_workers))
                if self.requested_tile_workers is not None
                else max(3, min(6, 12 // (active_prov_dl + 1)))
            )
            active_total = len(active_jobs)
            band_workers = (
                max(1, int(self.requested_band_workers))
                if self.requested_band_workers is not None
                else max(2, min(4, int(hw.logical_cores) // max(1, active_total + 1)))
            )
            inner_threads = max(1, min(4, int(hw.logical_cores) // max(1, (active_total + 1) * cw)))
            return DispatchDecision(
                provider=prov,
                chunk_workers=cw,
                tile_workers=tile_workers,
                band_workers=band_workers,
                inner_threads=inner_threads,
                est_ram_gb=round(est_ram, 2),
                avail_ram_gb=round(float(hw.available_ram_gb), 2),
                effective_avail_ram_gb=round(effective_avail, 2),
                active_s2_dl=active_s2_dl,
                active_pc_dl=active_pc_dl,
                s2_dl_cap=s2_cap,
                pc_dl_cap=pc_cap,
            )

        return None
