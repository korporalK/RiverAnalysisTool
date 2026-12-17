# -*- coding: utf-8 -*-
"""
river_analysis._orchestrator
============================

Two-stage pipelined orchestrator (Stage 1 I/O Fetch Producers + Stage 2 CPU
Extraction Consumers) driven by closed-loop AIMD provider congestion control
and empirical-RSS memory budgeting (zero ArcPy).
"""

from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, Future, wait
from dataclasses import dataclass, field
import os
import shutil
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from river_analysis._resources import (
    AdaptiveMemoryBudget,
    AdaptiveProviderController,
    HardwareProfile,
    can_spawn_worker_processes,
    detect_hardware_profile,
    make_process_pool,
)


def _free_disk_gb_at(work_dir: Optional[str]) -> float:
    cur = os.path.abspath(work_dir) if work_dir else os.getcwd()
    while cur and not os.path.exists(cur):
        nxt = os.path.dirname(cur)
        if nxt == cur:
            break
        cur = nxt
    probe = cur if (cur and os.path.exists(cur)) else os.getcwd()
    try:
        return float(shutil.disk_usage(probe).free) / float(1024 ** 3)
    except Exception:
        return 0.0


@dataclass(frozen=True)
class PipelineTask:
    """Single unit of annual extraction work flowing through Stage 1 -> Stage 2."""

    year: int
    provider: str
    resolution_m: float
    est_chunks: int
    payload: Dict[str, Any]


@dataclass(frozen=True)
class Stage1Result:
    """Outcome of Stage 1 remote imagery fetch + per-tile telemetry."""

    year: int
    provider: str
    status: str
    tiles_dir: str
    wall_s: float
    peak_rss_gb: float
    tile_events: List[Tuple[str, float, bool, bool]] = field(default_factory=list)
    error: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Stage2Result:
    """Outcome of Stage 2 CPU geometry extraction."""

    year: int
    provider: str
    status: str
    wall_s: float
    peak_rss_gb: float
    result: Any = None
    error: Optional[str] = None


class PipelinedCorridorOrchestrator:
    """
    Overlaps remote STAC tile downloads (Stage 1) with CPU-bound 9-Step geometry
    extraction (Stage 2) while adapting stream counts, chunk parallelism, thread
    pinning, and RAM admission dynamically from live telemetry.
    """

    def __init__(
        self,
        *,
        fetch_fn: Optional[Callable[[Dict[str, Any]], Stage1Result]] = None,
        extract_fn: Callable[[Dict[str, Any]], Stage2Result],
        work_dir: Optional[str] = None,
        min_free_gb: float = 15.0,
        requested_parallel_years: Optional[int] = None,
        requested_pc_downloads: Optional[int] = None,
        requested_s2_downloads: Optional[int] = None,
        requested_tile_workers: Optional[int] = None,
        requested_band_workers: Optional[int] = None,
        requested_chunk_workers: Optional[int] = None,
        skip_stage1: bool = False,
        hw_provider: Optional[Callable[[], HardwareProfile]] = None,
        disk_provider: Optional[Callable[[], float]] = None,
        clock: Optional[Callable[[], float]] = None,
        on_stage1_dispatch: Optional[Callable[[PipelineTask, Dict[str, Any]], None]] = None,
        on_stage1_done: Optional[Callable[[Stage1Result], None]] = None,
        on_stage2_dispatch: Optional[Callable[[PipelineTask, Dict[str, Any]], None]] = None,
        on_stage2_done: Optional[Callable[[Stage2Result], None]] = None,
    ) -> None:
        self.fetch_fn = fetch_fn
        self.extract_fn = extract_fn
        self.work_dir = work_dir
        self.min_free_gb = float(min_free_gb)
        self.requested_parallel_years = requested_parallel_years
        self.requested_pc_downloads = requested_pc_downloads
        self.requested_s2_downloads = requested_s2_downloads
        self.requested_tile_workers = requested_tile_workers
        self.requested_band_workers = requested_band_workers
        self.requested_chunk_workers = requested_chunk_workers
        self.skip_stage1 = bool(skip_stage1 or fetch_fn is None)
        self._custom_hw = hw_provider is not None
        self._hw_provider = hw_provider or (lambda: detect_hardware_profile(self.work_dir))
        self._disk_provider = disk_provider or (lambda: _free_disk_gb_at(self.work_dir))
        self._clock = clock
        self.on_stage1_dispatch = on_stage1_dispatch
        self.on_stage1_done = on_stage1_done
        self.on_stage2_dispatch = on_stage2_dispatch
        self.on_stage2_done = on_stage2_done

        self.memory = AdaptiveMemoryBudget(clock=self._clock)
        self.provider_ctrl = AdaptiveProviderController(
            requested_pc_streams=requested_pc_downloads,
            requested_s2_streams=requested_s2_downloads,
            clock=self._clock,
        )

    def _next_stage1_candidate(
        self,
        s2_q: List[PipelineTask],
        pc_q: List[PipelineTask],
        s1_futs: Dict[Future[Stage1Result], PipelineTask],
        s2_futs: Dict[Future[Stage2Result], Tuple[PipelineTask, int]],
        hw: HardwareProfile,
    ) -> Optional[Tuple[PipelineTask, int, int, float]]:
        active_s2_dl = sum(1 for t in s1_futs.values() if t.provider == "s2")
        active_pc_dl = sum(1 for t in s1_futs.values() if t.provider == "pc")
        active_total = len(s1_futs) + len(s2_futs)

        s2_target = self.provider_ctrl.target_concurrent_years(
            "s2", len(s2_q), active_pc_dl, hw, max_years_cap=self.requested_s2_downloads
        )
        pc_target = self.provider_ctrl.target_concurrent_years(
            "pc", len(pc_q), active_s2_dl, hw, max_years_cap=self.requested_pc_downloads
        )

        ordered: List[Tuple[PipelineTask, int]] = []
        if s2_q and active_s2_dl < s2_target and not self.provider_ctrl.in_cooldown("s2"):
            ordered.append((s2_q[0], active_s2_dl))
        if pc_q and active_pc_dl < pc_target and not self.provider_ctrl.in_cooldown("pc"):
            ordered.append((pc_q[0], active_pc_dl))

        # Avoid stalling indefinitely if both providers are cooling down and zero jobs are running
        if not ordered and active_total == 0:
            if s2_q and active_s2_dl < s2_target:
                ordered.append((s2_q[0], active_s2_dl))
            elif pc_q and active_pc_dl < pc_target:
                ordered.append((pc_q[0], active_pc_dl))

        for cand, active_prov_dl in ordered:
            admit, est_ram = self.memory.can_admit(
                hw, "fetch", cand.provider, active_total, cand.resolution_m
            )
            if not admit:
                continue
            tile_w = (
                max(1, int(self.requested_tile_workers))
                if self.requested_tile_workers is not None
                else self.provider_ctrl.tile_workers_for_year(cand.provider, active_prov_dl + 1, hw)
            )
            band_w = (
                max(1, int(self.requested_band_workers))
                if self.requested_band_workers is not None
                else max(2, int(hw.logical_cores) // max(1, active_total + 1))
            )
            return (cand, tile_w, band_w, est_ram)
        return None

    def run(self, tasks: Sequence[PipelineTask]) -> Tuple[List[Stage2Result], bool]:
        """Execute all tasks through the two-stage pipeline, returning ``(results, low_disk_abort)``."""
        if not tasks:
            return ([], False)

        hw0 = self._hw_provider()
        self.memory.record_baseline(hw0)
        spawn_ok = True if self._custom_hw else can_spawn_worker_processes()
        s2_q: List[PipelineTask] = []
        pc_q: List[PipelineTask] = []
        ready_for_cpu: List[Tuple[PipelineTask, Optional[Stage1Result]]] = []

        if self.skip_stage1:
            for t in tasks:
                ready_for_cpu.append((t, None))
        else:
            s2_q = sorted([t for t in tasks if t.provider == "s2"], key=lambda t: t.year, reverse=True)
            pc_q = sorted([t for t in tasks if t.provider != "s2"], key=lambda t: t.year, reverse=True)

        if self.requested_parallel_years is not None:
            pool_cap = max(1, int(self.requested_parallel_years))
        else:
            pool_cap = max(2, len(tasks), int(hw0.logical_cores) * 2)
        s1_workers = 0 if self.skip_stage1 else max(1, min(len(tasks), pool_cap))
        s2_workers = max(1, min(len(tasks), pool_cap))

        results: List[Stage2Result] = []
        low_disk_abort = False

        s1_pool = make_process_pool(s1_workers, max_tasks_per_child=1) if s1_workers > 0 else None
        s2_pool = make_process_pool(s2_workers, max_tasks_per_child=1)
        try:
            s1_futs: Dict[Future[Stage1Result], PipelineTask] = {}
            s2_futs: Dict[Future[Stage2Result], Tuple[PipelineTask, int]] = {}

            while s2_q or pc_q or s1_futs or ready_for_cpu or s2_futs:
                # 1. Stage 2 admission first: frees RAM & temp disk immediately
                while ready_for_cpu:
                    if self.requested_parallel_years is not None and (len(s1_futs) + len(s2_futs)) >= int(self.requested_parallel_years):
                        break
                    task, s1_res = ready_for_cpu[0]
                    hw = self._hw_provider()
                    active_total = len(s1_futs) + len(s2_futs)
                    admit, est_ram = self.memory.can_admit(
                        hw, "extract", task.provider, active_total, task.resolution_m
                    )
                    if not admit:
                        break

                    s2_cores_used = sum(c for _, c in s2_futs.values())
                    raw_free_cpu = int(hw.physical_cores) - int(round(0.4 * len(s1_futs))) - s2_cores_used
                    if len(s2_futs) > 0 and raw_free_cpu < 1:
                        break
                    free_cpu = max(1, raw_free_cpu)

                    remaining_extract = len(ready_for_cpu) + len(s2_q) + len(pc_q) + len(s1_futs) + len(s2_futs)
                    if self.requested_chunk_workers is not None:
                        cw = max(1, int(self.requested_chunk_workers)) if spawn_ok else 1
                    else:
                        cw_cpu = max(1, min(max(1, int(task.est_chunks)), free_cpu // max(1, remaining_extract)))
                        eff_avail = self.memory.effective_available_gb(hw)
                        extra_ram = max(0.0, (eff_avail - est_ram) - self.memory.headroom_gb(hw))
                        ram_cw = 1 + int(extra_ram // 1.5)
                        cw = max(1, min(cw_cpu, ram_cw)) if spawn_ok else 1

                    inner_threads = max(1, int(hw.logical_cores) // max(1, (len(s2_futs) + 1) * cw))
                    gdal_mb = self.memory.gdal_cache_mb(hw, active_total + 1)

                    ready_for_cpu.pop(0)
                    job_payload = dict(task.payload)
                    job_payload["max_chunk_workers"] = int(cw)
                    job_payload["inner_threads"] = int(inner_threads)
                    job_payload["gdal_cache_mb"] = int(gdal_mb)
                    if s1_res is not None:
                        job_payload["tiles_dir"] = s1_res.tiles_dir
                        job_payload["stage1_extra"] = dict(s1_res.extra)

                    fut2 = s2_pool.submit(self.extract_fn, job_payload)
                    s2_futs[fut2] = (task, cw)
                    self.memory.record_launch(("extract", task.year), est_ram)
                    if self.on_stage2_dispatch is not None:
                        self.on_stage2_dispatch(task, job_payload)

                # 2. Stage 1 admission: AIMD stream pacing + disk & RAM backpressure
                while not low_disk_abort and s1_pool is not None and (s2_q or pc_q):
                    if self.requested_parallel_years is not None and (len(s1_futs) + len(s2_futs)) >= int(self.requested_parallel_years):
                        break
                    free_disk = float(self._disk_provider())
                    if free_disk < self.min_free_gb:
                        if s2_futs or ready_for_cpu:
                            break
                        low_disk_abort = True
                        break

                    hw = self._hw_provider()
                    cand_pick = self._next_stage1_candidate(s2_q, pc_q, s1_futs, s2_futs, hw)
                    if cand_pick is None:
                        break
                    cand, tile_w, band_w, est_ram = cand_pick
                    if cand in s2_q:
                        s2_q.remove(cand)
                    elif cand in pc_q:
                        pc_q.remove(cand)

                    active_total = len(s1_futs) + len(s2_futs)
                    inner_io_threads = max(1, int(hw.logical_cores) // max(1, (active_total + 1) * 2))
                    gdal_mb = self.memory.gdal_cache_mb(hw, active_total + 1)

                    fetch_payload = dict(cand.payload)
                    fetch_payload["max_tile_workers"] = int(tile_w)
                    fetch_payload["max_workers"] = int(band_w)
                    fetch_payload["inner_threads"] = int(inner_io_threads)
                    fetch_payload["gdal_cache_mb"] = int(gdal_mb)

                    fut1 = s1_pool.submit(self.fetch_fn, fetch_payload)  # type: ignore[arg-type]
                    s1_futs[fut1] = cand
                    self.memory.record_launch(("fetch", cand.year), est_ram)
                    if self.on_stage1_dispatch is not None:
                        self.on_stage1_dispatch(cand, fetch_payload)

                if low_disk_abort and not s1_futs and not s2_futs and not ready_for_cpu:
                    break

                pending_futs: List[Future[Any]] = list(s1_futs.keys()) + list(s2_futs.keys())
                if not pending_futs:
                    if ready_for_cpu:
                        continue
                    if (s2_q or pc_q) and not low_disk_abort:
                        continue
                    break

                done_set, _ = wait(pending_futs, timeout=2.0, return_when=FIRST_COMPLETED)
                hw_after = self._hw_provider()
                for fut in done_set:
                    if fut in s1_futs:
                        task = s1_futs.pop(fut)  # type: ignore[arg-type]
                        self.memory.release(("fetch", task.year))
                        try:
                            s1_res = fut.result()
                        except Exception as exc:
                            s1_res = Stage1Result(
                                year=task.year,
                                provider=task.provider,
                                status="error",
                                tiles_dir=str(task.payload.get("tiles_dir") or ""),
                                wall_s=0.0,
                                peak_rss_gb=0.0,
                                error=f"{type(exc).__name__}: {exc}",
                            )
                        if s1_res.tile_events:
                            self.memory.observe_rss("fetch", task.provider, s1_res.peak_rss_gb)
                        for ev_prov, ev_elapsed, ev_ok, ev_bp in s1_res.tile_events:
                            self.provider_ctrl.record_tile_result(
                                ev_prov, ev_elapsed, ev_ok, backpressure=ev_bp, hw=hw_after
                            )
                        if self.on_stage1_done is not None:
                            self.on_stage1_done(s1_res)
                        if s1_res.status == "ok":
                            ready_for_cpu.append((task, s1_res))
                        else:
                            fail_s2 = Stage2Result(
                                year=task.year,
                                provider=task.provider,
                                status=s1_res.status,
                                wall_s=s1_res.wall_s,
                                peak_rss_gb=s1_res.peak_rss_gb,
                                error=s1_res.error,
                            )
                            results.append(fail_s2)
                            if self.on_stage2_done is not None:
                                self.on_stage2_done(fail_s2)
                    elif fut in s2_futs:
                        task, _ = s2_futs.pop(fut)  # type: ignore[arg-type]
                        self.memory.release(("extract", task.year))
                        try:
                            s2_res = fut.result()
                        except Exception as exc:
                            s2_res = Stage2Result(
                                year=task.year,
                                provider=task.provider,
                                status="error",
                                wall_s=0.0,
                                peak_rss_gb=0.0,
                                error=f"{type(exc).__name__}: {exc}",
                            )
                        self.memory.observe_rss("extract", task.provider, s2_res.peak_rss_gb)
                        results.append(s2_res)
                        if self.on_stage2_done is not None:
                            self.on_stage2_done(s2_res)
        finally:
            if s1_pool is not None:
                s1_pool.shutdown(wait=True)
            s2_pool.shutdown(wait=True)

        return (results, low_disk_abort)
