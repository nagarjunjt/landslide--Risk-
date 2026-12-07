"""Background weather refresh, multi-point accumulation, dynamic risk & alert pipeline."""

import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .alert_engine import AlertEngine
from .config import DATA_DIR
from .data_providers import ProviderRegistry
from .dynamic_risk_engine import compute_dynamic_risk_for_study_area, select_weather_sample_points
from .rainfall_engine import compute_rainfall_accumulations

logger = logging.getLogger("georisk.scheduler")


class DynamicPipelineRunner:
    """Executes the end-to-end multi-point dynamic risk pipeline for a study area."""

    def __init__(
        self,
        db,
        registry: Optional[ProviderRegistry] = None,
        allow_external_network: bool = True,
    ):
        self.db = db
        self.registry = registry or ProviderRegistry()
        self.alert_engine = AlertEngine(db)
        self.allow_external_network = allow_external_network

    def refresh_study_area(self, area: dict[str, Any], fetch_remote: bool = True) -> dict[str, Any]:
        """Fetch live weather across representative sample points, compute accumulations, dynamic risk & alerts."""
        area_id = area["id"]
        sample_points = select_weather_sample_points(area)

        if fetch_remote and self.allow_external_network:
            for sp in sample_points:
                sid = sp["sample_id"]
                best, attempts = self.registry.fetch_best(
                    sp["lat"], sp["lng"], past_days=15, forecast_days=3
                )
                for att in attempts:
                    self.db.update_data_source_status(
                        att.provider_name,
                        att.status,
                        success=att.ok,
                        latency_ms=att.latency_ms,
                        last_error=att.error,
                        metadata=att.metadata,
                    )
                if best and best.ok:
                    self.db.upsert_weather_observations(
                        area_id, [o.to_dict() for o in best.observations], sample_id=sid
                    )
                    self.db.upsert_weather_forecasts(
                        area_id, [f.to_dict() for f in best.forecasts], sample_id=sid
                    )
                if any(a.status == "rate_limited" for a in attempts):
                    # Respect provider rate limits by stopping additional sample fetches this cycle
                    break

        observations = self.db.list_weather_observations(area_id, limit=360 * len(sample_points))
        forecasts = self.db.get_latest_forecasts(area_id)
        model_cfg = self.db.get_active_dynamic_model_config()

        # Compute centroid/representative accumulation for /api/rainfall/accumulations
        centroid_obs = [o for o in observations if (o.get("sample_id") or "centroid") == "centroid"] or observations
        acc = compute_rainfall_accumulations(
            centroid_obs,
            windows_hours=model_cfg.get("rainfall_windows_hours"),
        )
        if centroid_obs:
            self.db.save_rainfall_accumulation(area_id, acc, sample_id="centroid")

        snapshots = compute_dynamic_risk_for_study_area(
            study_area=area,
            observations=observations,
            forecasts=forecasts,
            accumulations=acc,
            model_config=model_cfg,
            now_utc=datetime.now(timezone.utc),
        )

        alerts_triggered = []
        for snap in snapshots:
            self.db.save_dynamic_risk_snapshot(snap)
            if snap["horizon_hours"] in (0, 24):
                ev = self.alert_engine.evaluate_snapshot(snap, model_cfg)
                if ev:
                    alerts_triggered.append(ev)

        return {
            "studyAreaId": area_id,
            "samplePoints": len(sample_points),
            "observationsCount": len(observations),
            "forecastsCount": len(forecasts),
            "accumulations": acc,
            "snapshotsCount": len(snapshots),
            "alertsTriggered": len(alerts_triggered),
        }

    def recalculate_only(self, area: dict[str, Any]) -> dict[str, Any]:
        """Recompute dynamic risk from already-persisted observations/forecasts without remote calls."""
        return self.refresh_study_area(area, fetch_remote=False)


class BackgroundRefreshManager:
    """Single-worker periodic scheduler with overlap prevention, lockfile guard, and exponential backoff."""

    def __init__(self, db, pipeline: DynamicPipelineRunner, interval_sec: int = 900, lock_path: Optional[Path] = None):
        self.db = db
        self.pipeline = pipeline
        self.interval_sec = max(60, int(interval_sec))
        self._stop_event = threading.Event()
        self._job_lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._lock_path = lock_path or (DATA_DIR / ".scheduler.lock")
        self._lock_fh = None

    def _acquire_process_lock(self) -> bool:
        try:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(self._lock_path, "a+")
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._lock_fh = fh
            return True
        except Exception:
            try:
                fh.close()
            except Exception:
                pass
            return False

    def _release_process_lock(self):
        if self._lock_fh:
            try:
                if os.name == "nt":
                    import msvcrt
                    self._lock_fh.seek(0)
                    msvcrt.locking(self._lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._lock_fh.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                self._lock_fh.close()
            except Exception:
                pass
            self._lock_fh = None

    def start(self) -> bool:
        if self._thread and self._thread.is_alive():
            return True
        if not self._acquire_process_lock():
            logger.info("Scheduler lock held by another worker; skipping duplicate scheduler.")
            return False
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="georisk-refresh", daemon=True)
        self._thread.start()
        logger.info("BackgroundRefreshManager started (interval=%ss)", self.interval_sec)
        return True

    def stop(self):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._release_process_lock()
        logger.info("BackgroundRefreshManager stopped")

    def trigger_once(self) -> bool:
        """Run one refresh cycle if not already running."""
        if not self._job_lock.acquire(blocking=False):
            return False
        try:
            cfg = self.db.get_config()
            active_id = cfg.get("activeStudyAreaId") or "kodagu"
            area = self.db.get_study_area(active_id)
            if area:
                self.pipeline.refresh_study_area(area, fetch_remote=True)
            return True
        except Exception as exc:
            logger.warning("Background refresh error: %s", exc)
            return False
        finally:
            self._job_lock.release()

    def _run_loop(self):
        backoff_attempt = 0
        if self._stop_event.wait(2.0):
            return

        while not self._stop_event.is_set():
            ok = self.trigger_once()
            if ok:
                backoff_attempt = 0
                wait_sec = self.interval_sec
            else:
                backoff_attempt = min(5, backoff_attempt + 1)
                wait_sec = min(self.interval_sec, 15 * (2 ** backoff_attempt))

            if self._stop_event.wait(wait_sec):
                break
