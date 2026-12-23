"""Unit tests for pure helper/math functions in calibration_store.py."""

from __future__ import annotations

import math
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha.calibration_store import (
    CalibrationStore,
    GRID_N,
    KNN_K,
    SIGMA_CELLS,
    _gaussian,
    _mean,
    _std,
    _summarize_room_confusion,
)
from custom_components.padspan_ha.random_forest import RandomForestLocator


# ---------------------------------------------------------------------------
# Inline helpers — self-contained, no conftest dependency
# ---------------------------------------------------------------------------


def _make_store(points: list[dict] | None = None) -> CalibrationStore:
    """Create a CalibrationStore backed by mocks with optional seed data."""
    hass = MagicMock()
    store = CalibrationStore.__new__(CalibrationStore)
    store.hass = hass
    store.store = AsyncMock()
    store.store.async_load = AsyncMock(return_value=None)
    store.store.async_save = AsyncMock()
    store.data = {"points": list(points or []), "model": {}}
    store._rf = RandomForestLocator()
    store._model = None
    return store


def _make_point(
    *,
    map_id: str = "map1",
    x_frac: float = 0.5,
    y_frac: float = 0.5,
    x_m: float | None = None,
    y_m: float | None = None,
    room: str = "living",
    readings: dict[str, float] | None = None,
) -> dict:
    """Build a calibration point dict with scanner_readings from a {source: rssi} map."""
    scanner_readings = []
    for src, rssi in (readings or {}).items():
        scanner_readings.append({
            "source": src,
            "name": src,
            "rssi_samples": [rssi],
            "mean_rssi": rssi,
            "std_rssi": 0.0,
            "sample_count": 1,
        })
    out = {
        "id": f"cp_{x_frac}_{y_frac}",
        "map_id": map_id,
        "x_frac": x_frac,
        "y_frac": y_frac,
        "floor_id": "floor1",
        "room": room,
        "label": "",
        "device_id": "dev1",
        "collected_at": "2026-01-15T12:00:00+00:00",
        "duration_s": 15,
        "scanner_readings": scanner_readings,
    }
    # Points are metre-native now. Synthetic fixtures derive metres from the
    # fraction they were written with (10 m map) unless told otherwise, so a
    # test that only cares about RSSI still gets a locatable point.
    out["x_m"] = x_m if x_m is not None else round(x_frac * 10.0, 3)
    out["y_m"] = y_m if y_m is not None else round(y_frac * 10.0, 3)
    return out


# ---------------------------------------------------------------------------
# Tests: _gaussian
# ---------------------------------------------------------------------------


class TestGaussian:
    """Tests for the _gaussian() helper."""

    def test_peak_at_zero(self) -> None:
        """_gaussian(0, sigma) should always equal 1.0 (peak of Gaussian)."""
        assert _gaussian(0.0, SIGMA_CELLS) == 1.0
        assert _gaussian(0.0, 1.0) == 1.0
        assert _gaussian(0.0, 100.0) == 1.0

    def test_symmetry(self) -> None:
        """_gaussian(d) == _gaussian(-d) for any d."""
        for d in [0.5, 1.0, 2.0, 5.0]:
            assert _gaussian(d, SIGMA_CELLS) == pytest.approx(_gaussian(-d, SIGMA_CELLS))

    def test_decays_with_distance(self) -> None:
        """Values should decrease monotonically as distance grows."""
        vals = [_gaussian(d, SIGMA_CELLS) for d in [0, 1, 2, 3, 4, 5]]
        for i in range(len(vals) - 1):
            assert vals[i] > vals[i + 1]

    def test_known_value_at_one_sigma(self) -> None:
        """At distance == sigma, value should be exp(-0.5) ~= 0.6065."""
        expected = math.exp(-0.5)
        assert _gaussian(SIGMA_CELLS, SIGMA_CELLS) == pytest.approx(expected, rel=1e-9)

    def test_large_distance_approaches_zero(self) -> None:
        """At very large distances the Gaussian should be essentially zero."""
        assert _gaussian(100.0, 1.0) == pytest.approx(0.0, abs=1e-100)


# ---------------------------------------------------------------------------
# Tests: _mean
# ---------------------------------------------------------------------------


class TestMean:
    """Tests for the _mean() helper."""

    def test_empty_returns_zero(self) -> None:
        """Mean of an empty list is defined as 0.0."""
        assert _mean([]) == 0.0

    def test_single_element(self) -> None:
        """Mean of a single-element list is that element."""
        assert _mean([42.0]) == 42.0

    def test_typical_case(self) -> None:
        """Mean of [1, 2, 3, 4, 5] is 3.0."""
        assert _mean([1.0, 2.0, 3.0, 4.0, 5.0]) == pytest.approx(3.0)

    def test_negative_values(self) -> None:
        """Mean works correctly with negative values (typical for RSSI)."""
        assert _mean([-60.0, -70.0, -80.0]) == pytest.approx(-70.0)


# ---------------------------------------------------------------------------
# Tests: _std
# ---------------------------------------------------------------------------


class TestStd:
    """Tests for the _std() (sample std-dev, N-1) helper."""

    def test_empty_returns_zero(self) -> None:
        """Std of empty list is 0.0."""
        assert _std([]) == 0.0

    def test_single_element_returns_zero(self) -> None:
        """Std of a single-element list is 0.0 (not enough data)."""
        assert _std([99.0]) == 0.0

    def test_identical_values(self) -> None:
        """Std of identical values is 0.0."""
        assert _std([5.0, 5.0, 5.0, 5.0]) == pytest.approx(0.0)

    def test_known_std(self) -> None:
        """Sample std (N-1) of [2, 4, 4, 4, 5, 5, 7, 9] is sqrt(32/7)."""
        vals = [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]
        assert _std(vals) == pytest.approx(math.sqrt(32.0 / 7.0))


# ---------------------------------------------------------------------------
# Tests: compute_coverage
# ---------------------------------------------------------------------------


class TestComputeCoverage:
    """Tests for CalibrationStore.compute_coverage()."""

    def test_empty_map_all_zeros(self) -> None:
        """Coverage grid with no points should be all zeros."""
        store = _make_store()
        result = store.compute_coverage("map1")

        assert result["point_count"] == 0
        assert result["covered_cells"] == 0
        assert result["coverage_pct"] == 0.0
        assert len(result["grid"]) == GRID_N * GRID_N
        assert all(v == 0.0 for v in result["grid"])

    def test_center_point_creates_nonzero_coverage(self) -> None:
        """A single point at the center should produce a non-zero coverage grid."""
        store = _make_store(points=[_make_point(x_frac=0.5, y_frac=0.5)])
        result = store.compute_coverage("map1")

        assert result["point_count"] == 1
        assert result["covered_cells"] > 0
        assert result["coverage_pct"] > 0.0
        assert any(v > 0.0 for v in result["grid"])

    def test_next_target_always_present(self) -> None:
        """Result always includes a next_target with valid fractional coordinates."""
        store = _make_store()
        result = store.compute_coverage("map1")

        nt = result["next_target"]
        assert 0.0 <= nt["x_frac"] <= 1.0
        assert 0.0 <= nt["y_frac"] <= 1.0
        assert "score" in nt

    def test_filters_by_map_id(self) -> None:
        """Points on a different map are not included in coverage."""
        store = _make_store(points=[
            _make_point(map_id="mapA", x_frac=0.5, y_frac=0.5),
            _make_point(map_id="mapB", x_frac=0.1, y_frac=0.1),
        ])
        result = store.compute_coverage("mapA")
        assert result["point_count"] == 1

    def test_grid_values_capped_at_one(self) -> None:
        """Even with many overlapping points, grid values should not exceed 1.0."""
        pts = [_make_point(x_frac=0.5, y_frac=0.5) for _ in range(20)]
        store = _make_store(points=pts)
        result = store.compute_coverage("map1")
        assert all(v <= 1.0 for v in result["grid"])


# ---------------------------------------------------------------------------
# Tests: fit_path_loss
# ---------------------------------------------------------------------------


class TestFitPathLoss:
    """fit_path_loss reads the scanner's position from the fabric, in metres.

    It used to take the scanner as (x_frac, y_frac, map_id) and, failing that,
    measure distance in fractions of a photo — a number with no physical
    meaning that was nonetheless fed into a path-loss exponent.
    """

    @staticmethod
    def _store_with_scanner_at(x_m: float, y_m: float, points: list[dict]):
        store = _make_store(points=points)
        model = MagicMock()
        model.scanner_positions_m.return_value = {
            "scannerA": {"x_m": x_m, "y_m": y_m, "z_m": 2.4, "floor_id": "floor1"}}
        model.scanner_absolute_z_m.return_value = {}
        model.floor_base_elevations_m.return_value = {}
        store._model = model
        return store

    def test_fewer_than_three_points_returns_none(self) -> None:
        pts = [
            _make_point(x_m=1.0, y_m=5.0, readings={"scannerA": -50.0}),
            _make_point(x_m=3.0, y_m=5.0, readings={"scannerA": -60.0}),
        ]
        assert self._store_with_scanner_at(0.0, 5.0, pts).fit_path_loss("scannerA") is None

    def test_three_points_returns_a_model_in_metres(self) -> None:
        pts = [
            _make_point(x_m=1.0, y_m=5.0, readings={"scannerA": -45.0}),
            _make_point(x_m=3.0, y_m=5.0, readings={"scannerA": -55.0}),
            _make_point(x_m=6.0, y_m=5.0, readings={"scannerA": -65.0}),
        ]
        result = self._store_with_scanner_at(0.0, 5.0, pts).fit_path_loss("scannerA")
        assert result is not None
        assert result["units"] == "m"          # a real dBm@1m reference
        assert result["point_count"] == 3
        assert 0.5 <= result["n"] <= 8.0

    def test_ignores_points_on_top_of_the_scanner(self) -> None:
        pts = [
            _make_point(x_m=0.1, y_m=5.0, readings={"scannerA": -30.0}),   # < 0.3 m
            _make_point(x_m=1.0, y_m=5.0, readings={"scannerA": -50.0}),
            _make_point(x_m=3.0, y_m=5.0, readings={"scannerA": -60.0}),
            _make_point(x_m=6.0, y_m=5.0, readings={"scannerA": -70.0}),
        ]
        result = self._store_with_scanner_at(0.0, 5.0, pts).fit_path_loss("scannerA")
        assert result is not None
        assert result["point_count"] == 3

    def test_a_scanner_with_no_placed_position_cannot_be_fitted(self) -> None:
        """No position, no distances, no fit — rather than a fake one."""
        pts = [
            _make_point(x_m=float(i), y_m=5.0, readings={"scannerA": -45.0 - i})
            for i in range(1, 5)
        ]
        store = _make_store(points=pts)
        model = MagicMock()
        model.scanner_positions_m.return_value = {}
        store._model = model
        assert store.fit_path_loss("scannerA") is None


# ---------------------------------------------------------------------------
# Tests: knn_locate
# ---------------------------------------------------------------------------


class TestKnnLocate:
    """Tests for CalibrationStore.knn_locate()."""

    def test_empty_store_returns_none(self) -> None:
        """No points means no location estimate."""
        store = _make_store()
        result = store.knn_locate({"scannerA": -60.0})
        assert result is None

    def test_empty_query_returns_none(self) -> None:
        """An empty query RSSI dict returns None."""
        store = _make_store(points=[
            _make_point(readings={"scannerA": -50.0}),
        ])
        result = store.knn_locate({})
        assert result is None

    def test_no_shared_scanners_returns_none(self) -> None:
        """When query and fingerprints share no scanners, return None."""
        store = _make_store(points=[
            _make_point(readings={"scannerA": -50.0}),
        ])
        result = store.knn_locate({"scannerB": -60.0})
        assert result is None

    def test_exact_match_returns_that_point(self) -> None:
        """When query exactly matches one fingerprint, result is near that point."""
        pts = [
            _make_point(x_frac=0.2, y_frac=0.3, room="kitchen",
                        readings={"s1": -50.0, "s2": -60.0}),
            _make_point(x_frac=0.8, y_frac=0.7, room="bedroom",
                        readings={"s1": -70.0, "s2": -40.0}),
        ]
        store = _make_store(points=pts)
        result = store.knn_locate({"s1": -50.0, "s2": -60.0})

        assert result is not None
        assert result["x_m"] == pytest.approx(2, abs=0.5)
        assert result["y_m"] == pytest.approx(3, abs=0.5)
        assert result["nearest_room"] == "kitchen"

    def test_k_used_capped(self) -> None:
        """k_used should not exceed the number of scoreable points."""
        pts = [
            _make_point(x_frac=0.1, y_frac=0.1, readings={"s1": -40.0}),
            _make_point(x_frac=0.9, y_frac=0.9, readings={"s1": -80.0}),
        ]
        store = _make_store(points=pts)
        result = store.knn_locate({"s1": -60.0}, k=5)
        assert result is not None
        assert result["k_used"] == 2  # only 2 points available

    def test_filters_by_map_id(self) -> None:
        """Only points matching the given map_id are considered."""
        pts = [
            _make_point(map_id="mapA", x_frac=0.1, y_frac=0.1, readings={"s1": -40.0}),
            _make_point(map_id="mapB", x_frac=0.9, y_frac=0.9, readings={"s1": -80.0}),
        ]
        store = _make_store(points=pts)
        # map_id is ignored: metres are one coordinate space, so a point's
        # photo of origin is not a filter any more.
        result = store.knn_locate({"s1": -40.0}, map_id="mapA")
        assert result is not None
        assert result["k_used"] == 2

    def test_confidence_between_zero_and_one(self) -> None:
        """Confidence should be in range (0, 1]."""
        pts = [
            _make_point(x_frac=0.5, y_frac=0.5, readings={"s1": -55.0}),
        ]
        store = _make_store(points=pts)
        result = store.knn_locate({"s1": -55.0})
        assert result is not None
        assert 0.0 < result["confidence"] <= 1.0


# ---------------------------------------------------------------------------
# Tests: knn_locate TX-invariance (per-point mean-centering)
# ---------------------------------------------------------------------------


class TestKnnTxInvariance:
    """The k-NN metric must be invariant to a constant per-device TX offset."""

    def test_constant_offset_query_matches_point(self) -> None:
        """A query identical to a stored point but offset -12 dB on every
        scanner (different tag TX power) must match that point with high
        confidence."""
        pts = [
            _make_point(x_frac=0.2, y_frac=0.3, room="kitchen",
                        readings={"s1": -50.0, "s2": -60.0, "s3": -70.0, "s4": -55.0}),
            _make_point(x_frac=0.8, y_frac=0.7, room="bedroom",
                        readings={"s1": -75.0, "s2": -45.0, "s3": -58.0, "s4": -68.0}),
        ]
        store = _make_store(points=pts)
        # Kitchen fingerprint shifted by a constant -12 dB everywhere
        query = {"s1": -62.0, "s2": -72.0, "s3": -82.0, "s4": -67.0}
        result = store.knn_locate(query)

        assert result is not None
        assert result["nearest_room"] == "kitchen"
        assert result["x_m"] == pytest.approx(2, abs=0.5)
        assert result["y_m"] == pytest.approx(3, abs=0.5)
        assert result["confidence"] >= 0.9

    def test_shape_still_distinguishes_points(self) -> None:
        """Two points with the same mean RSSI but different SHAPE (which
        scanner is strong vs weak) must still be distinguished after
        mean-centering."""
        pts = [
            _make_point(x_frac=0.2, y_frac=0.2, room="kitchen",
                        readings={"s1": -50.0, "s2": -70.0}),
            _make_point(x_frac=0.8, y_frac=0.8, room="bedroom",
                        readings={"s1": -70.0, "s2": -50.0}),
        ]
        store = _make_store(points=pts)
        # Both fingerprints have mean -60; only shape differs. Query has
        # kitchen's shape (strong s1, weak s2), offset -8 dB.
        result = store.knn_locate({"s1": -58.0, "s2": -78.0})

        assert result is not None
        assert result["nearest_room"] == "kitchen"
        assert result["x_m"] == pytest.approx(2, abs=0.5)

    def test_missing_scanner_penalty_stays_absolute(self) -> None:
        """A 1-shared-scanner point always has centered distance 0 — the
        absolute missing-scanner penalty must keep it from beating a
        full-coverage match."""
        pts = [
            _make_point(x_frac=0.1, y_frac=0.1, room="garage",
                        readings={"s1": -50.0}),
            _make_point(x_frac=0.7, y_frac=0.7, room="office",
                        readings={"s1": -52.0, "s2": -63.0, "s3": -71.0}),
        ]
        store = _make_store(points=pts)
        result = store.knn_locate({"s1": -52.0, "s2": -63.0, "s3": -71.0})

        assert result is not None
        assert result["nearest_room"] == "office"


# ---------------------------------------------------------------------------
# Tests: async_clear_map dirty-check (detached points must persist)
# ---------------------------------------------------------------------------


class TestClearMap:
    """Tests for CalibrationStore.async_clear_map()."""

    async def test_detached_points_are_persisted(self) -> None:
        """When every point on the map has metres (detach, not delete), the
        map_id='' mutation must still be saved and coverage invalidated."""
        pt = _make_point(map_id="mapA", readings={"s1": -50.0})
        pt["x_m"] = 3.0
        pt["y_m"] = 4.0
        store = _make_store(points=[pt])
        store.data["model"] = {"coverage_by_map": {"mapA": {"grid": []}}}

        removed = await store.async_clear_map("mapA")

        assert removed == 0  # detached, not deleted
        assert store.data["points"][0]["map_id"] == ""
        store.store.async_save.assert_awaited_once()
        assert "mapA" not in store.data["model"]["coverage_by_map"]

    async def test_untouched_map_does_not_save(self) -> None:
        """Clearing a map with no points must not persist or retrain."""
        pt = _make_point(map_id="mapA", readings={"s1": -50.0})
        store = _make_store(points=[pt])

        removed = await store.async_clear_map("mapZ")

        assert removed == 0
        store.store.async_save.assert_not_awaited()

    async def test_clear_button_deletes_metre_points(self) -> None:
        """Settings' per-map Clear asks to delete the points; detaching kept
        them in k-NN while hiding them from the map, and reported 0."""
        pt = _make_point(map_id="mapA", readings={"s1": -50.0})
        pt["x_m"] = 3.0
        other = _make_point(map_id="mapB", readings={"s1": -60.0})
        other["x_m"] = 1.0
        store = _make_store(points=[pt, other])

        removed = await store.async_clear_map("mapA", delete=True)

        assert removed == 1
        assert [p["map_id"] for p in store.data["points"]] == ["mapB"]

    async def test_ws_clear_map_deletes(self) -> None:
        from unittest.mock import AsyncMock, MagicMock, patch
        from custom_components.padspan_ha import ws_calibration
        cal = MagicMock()
        cal.async_clear_map = AsyncMock(return_value=2)
        conn = MagicMock()
        with patch.object(ws_calibration, "_get_cal_store", AsyncMock(return_value=cal)):
            await ws_calibration.ws_calibration_clear_map(
                MagicMock(), conn, {"id": 1, "map_id": "mapA"})
        cal.async_clear_map.assert_awaited_once_with("mapA", delete=True)


# ---------------------------------------------------------------------------
# Tests: loo_accuracy
# ---------------------------------------------------------------------------


class TestLooAccuracy:
    """Tests for CalibrationStore.loo_accuracy()."""

    def test_too_few_points_returns_none(self) -> None:
        """Need at least KNN_K + 1 points for LOO to work."""
        pts = [
            _make_point(x_frac=0.1, y_frac=0.1, readings={"s1": -40.0}),
            _make_point(x_frac=0.5, y_frac=0.5, readings={"s1": -60.0}),
        ]
        store = _make_store(points=pts)
        result = store.loo_accuracy()
        assert result is None

    def test_returns_error_metrics_with_enough_points(self) -> None:
        """With KNN_K+1 placed points, LOO reports error in metres."""
        pts = [
            _make_point(x_m=1.0, y_m=1.0, readings={"s1": -40.0, "s2": -70.0}),
            _make_point(x_m=3.0, y_m=3.0, readings={"s1": -50.0, "s2": -60.0}),
            _make_point(x_m=6.0, y_m=6.0, readings={"s1": -60.0, "s2": -50.0}),
            _make_point(x_m=9.0, y_m=9.0, readings={"s1": -75.0, "s2": -35.0}),
        ]
        store = _make_store(points=pts)
        result = store.loo_accuracy()

        assert result is not None
        assert result["point_count"] >= 1
        assert result["mean_error_m"] >= 0.0
        assert result["median_error_m"] >= 0.0
        assert result["max_error_m"] >= result["median_error_m"]

    def test_photo_fraction_metrics_are_gone(self) -> None:
        """Accuracy is a distance. A fraction of an image is not a distance.

        An error of 0.05 across a plan is not the same distance as 0.05 down
        it unless the plan is square, and it is not comparable between two
        maps at different scales at all.
        """
        pts = [
            _make_point(x_m=float(i), y_m=float(i), readings={"s1": -40.0 - i, "s2": -70.0 + i})
            for i in range(4)
        ]
        result = _make_store(points=pts).loo_accuracy()
        assert result is not None
        for key in ("mean_error_frac", "median_error_frac", "max_error_frac",
                    "mean_error_m_est"):
            assert key not in result, f"{key} is a photo-derived number and must not be reported"

    def test_unplaced_points_yield_no_metric_rather_than_a_guess(self) -> None:
        """Points the fabric cannot place have no measurable error.

        The old code fell back to fractions and then multiplied by an assumed
        15 m map width to produce a metre figure out of nothing.
        """
        pts = []
        for i in range(4):
            p = _make_point(x_frac=0.1 * i, y_frac=0.1 * i,
                            readings={"s1": -40.0 - i, "s2": -70.0 + i})
            p.pop("x_m"); p.pop("y_m")     # never placed in the fabric
            pts.append(p)
        assert _make_store(points=pts).loo_accuracy() is None

    def test_filters_by_map_id(self) -> None:
        """LOO only considers points on the specified map."""
        pts_a = [
            _make_point(map_id="mapA", x_frac=i * 0.2, y_frac=i * 0.2,
                        readings={"s1": -40.0 - i * 10})
            for i in range(5)
        ]
        pts_b = [_make_point(map_id="mapB", x_frac=0.5, y_frac=0.5, readings={"s1": -55.0})]
        store = _make_store(points=pts_a + pts_b)

        result_a = store.loo_accuracy(map_id="mapA")
        result_b = store.loo_accuracy(map_id="mapB")

        assert result_a is not None
        assert result_b is None  # only 1 point on mapB, not enough


def _random_points(n: int, seed: int) -> list[dict]:
    """Walked points as a house has them: 2-8 of 10 scanners each, rooms, weights,
    some readings equal so distances tie."""
    import random  # noqa: PLC0415
    rng = random.Random(seed)
    out = []
    for i in range(n):
        srcs = rng.sample([f"s{k}" for k in range(10)], rng.randint(2, 8))
        p = _make_point(x_m=round(rng.uniform(0, 12), 2), y_m=round(rng.uniform(0, 9), 2),
                        room=rng.choice(["Kitchen", "Hall", "Office", ""]),
                        readings={s: float(rng.choice([-60, -65, -70, -72.5, -80])) for s in srcs})
        p["id"] = f"cp_{i}"
        if i % 7 == 0:
            p["weight"] = 2.0
        out.append(p)
    return out


def _loo_as_it_was(store: CalibrationStore) -> dict | None:
    """loo_accuracy's k-NN path before 0.38.272, word for word: the reference
    the faster one must equal exactly."""
    from custom_components.padspan_ha.calibration_store import MISSING_SCANNER_PENALTY_DB  # noqa: PLC0415
    pts = [p for p in store.data.get("points", []) if p.get("x_m") is not None and p.get("y_m") is not None]
    if len(pts) < KNN_K + 1:
        return None
    excl = store.excluded_sources()
    errors_m, room_pairs = [], []
    for i, pt in enumerate(pts):
        loo_pts = [p for j, p in enumerate(pts) if j != i]
        query = store._readings_to_map(pt, excl)
        if not query:
            continue
        scored = []
        for p2 in loo_pts:
            fp = store._readings_to_map(p2, excl)
            shared = set(query.keys()) & set(fp.keys())
            if not shared:
                continue
            q_mean = sum(query[s] for s in shared) / len(shared)
            p_mean = sum(fp[s] for s in shared) / len(shared)
            sq_sum = sum(((query[s] - q_mean) - (fp[s] - p_mean)) ** 2 for s in shared)
            missing = max(0, len(query) - len(shared))
            scored.append(((sq_sum + missing * MISSING_SCANNER_PENALTY_DB ** 2) / (len(shared) + missing), p2))
        if not scored:
            continue
        scored.sort(key=lambda t: t[0])
        top_k = scored[:KNN_K]
        tw = wx = wy = 0.0
        for d, p2 in top_k:
            w = 1.0 / (math.sqrt(d) + 1e-3)
            wx += w * float(p2["x_m"])
            wy += w * float(p2["y_m"])
            tw += w
        if tw < 1e-10:
            continue
        errors_m.append(math.sqrt((wx / tw - float(pt["x_m"])) ** 2 + (wy / tw - float(pt["y_m"])) ** 2))
        true_room = str(pt.get("room") or "")
        if true_room:
            room_w: dict[str, float] = {}
            for d, p2 in top_k:
                rm = str(p2.get("room") or "")
                if rm:
                    room_w[rm] = room_w.get(rm, 0.0) + float(p2.get("weight") or 1.0) / (math.sqrt(d) + 1.0)
            if room_w:
                room_pairs.append((true_room, max(room_w, key=lambda r: room_w[r])))
    if not errors_m:
        return None
    errors_m.sort()
    out = {"algorithm": "knn", "mean_error_m": round(_mean(errors_m), 3),
           "median_error_m": round(errors_m[len(errors_m) // 2], 3), "max_error_m": round(errors_m[-1], 3),
           "point_count": len(errors_m)}
    if room_pairs:
        out["room_confusion"] = _summarize_room_confusion(room_pairs)
    return out


class TestLooAccuracyWork:
    """The leave-one-out compares every point with every other, on the event
    loop, for each of the health pages (fabric_health, propagation_health,
    system_critics) every 30 s while one is open: over a second each at a few
    hundred points."""

    def test_same_answer_as_before(self) -> None:
        for seed in (1, 2, 3):
            store = _make_store(points=_random_points(60, seed))
            assert store.loo_accuracy() == _loo_as_it_was(store)

    def test_each_fingerprint_is_made_once_and_unchanged_points_are_not_worked_again(self) -> None:
        store = _make_store(points=_random_points(40, 7))
        made = [0]
        real = CalibrationStore._readings_to_map

        def _count(pt, excluded):
            made[0] += 1
            return real(pt, excluded)
        store._readings_to_map = _count
        first = store.loo_accuracy()
        assert made[0] <= 40, f"{made[0]} fingerprints made for 40 points"
        again = store.loo_accuracy()
        assert again == first
        assert made[0] <= 80

    def test_a_changed_point_is_worked_again(self) -> None:
        pts = _random_points(40, 9)
        store = _make_store(points=pts)
        before = store.loo_accuracy()
        pts[3]["x_m"] += 4.0                     # moved
        assert store.loo_accuracy() == _loo_as_it_was(store) != before
        pts[5]["scanner_readings"][0]["mean_rssi"] -= 9.0   # read again
        assert store.loo_accuracy() == _loo_as_it_was(store)

    def test_a_kept_answer_cannot_be_changed_by_its_reader(self) -> None:
        store = _make_store(points=_random_points(30, 11))
        first = store.loo_accuracy()
        first["mean_error_m"] = -1.0
        first.get("room_confusion", {}).clear()
        assert store.loo_accuracy() == _loo_as_it_was(store)

    def test_answers_kept_are_bounded(self) -> None:
        from custom_components.padspan_ha.calibration_store import _LOO_CACHE_MAX  # noqa: PLC0415
        pts = _random_points(12, 13)
        store = _make_store(points=pts)
        for k in range(3 * _LOO_CACHE_MAX):
            pts[0]["x_m"] = float(k)
            store.loo_accuracy()
        assert len(store._loo_cache) <= _LOO_CACHE_MAX


# ---------------------------------------------------------------------------
# Tests: loo_accuracy algorithm awareness (RF out-of-bag validation)
# ---------------------------------------------------------------------------


def _grid_points() -> list[dict]:
    """8 metre-space points on a 2-scanner gradient for RF training."""
    pts = []
    for i in range(8):
        f = i / 7.0
        pts.append(_make_point(
            x_frac=round(f, 3),
            y_frac=round(f, 3),
            x_m=round(f * 10.0, 3),
            y_m=round(f * 10.0, 3),
            room="kitchen" if f < 0.5 else "bedroom",
            readings={"s1": -40.0 - 40.0 * f, "s2": -80.0 + 40.0 * f},
        ))
    return pts


class TestLooAlgorithm:
    """Tests for loo_accuracy(algorithm=...)."""

    def test_rf_untrained_returns_none(self) -> None:
        """RF validation with no trained forest returns None."""
        store = _make_store(points=_grid_points())
        result = store.loo_accuracy(algorithm="rf")
        assert result is None

    def test_rf_oob_returns_metrics(self) -> None:
        """RF validation uses out-of-bag trees and reports the same shape."""
        pts = _grid_points()
        store = _make_store(points=pts)
        rf = RandomForestLocator()
        rf.train(pts)
        assert rf.is_trained
        store._rf = rf

        result = store.loo_accuracy(algorithm="rf")

        assert result is not None
        assert result["algorithm"] == "rf"
        assert result["validation"] == "oob"
        assert result["point_count"] >= 1
        assert result["mean_error_m"] >= 0.0
        assert result["max_error_m"] >= result["median_error_m"]
        assert "mean_error_frac" not in result

    def test_default_algorithm_is_knn(self) -> None:
        """Default call reports the k-NN metric (backward compatible)."""
        store = _make_store(points=_grid_points())
        result = store.loo_accuracy()
        assert result is not None
        assert result["algorithm"] == "knn"


# ---------------------------------------------------------------------------
# Tests: _summarize_room_confusion (gap #12 — per-room scoreboard)
# ---------------------------------------------------------------------------


class TestSummarizeRoomConfusion:
    """Tests for the pure _summarize_room_confusion() aggregator."""

    def test_all_correct_yields_no_confusion_pairs(self) -> None:
        pairs = [("kitchen", "kitchen"), ("kitchen", "kitchen"), ("bedroom", "bedroom")]
        result = _summarize_room_confusion(pairs)
        assert result["confusion_pairs"] == []
        assert result["overall_accuracy"] == 1.0
        assert result["rooms"]["kitchen"] == {"point_count": 2, "correct": 2, "accuracy": 1.0}
        assert result["rooms"]["bedroom"] == {"point_count": 1, "correct": 1, "accuracy": 1.0}

    def test_mismatches_become_confusion_pairs_sorted_by_count(self) -> None:
        pairs = [
            ("kitchen", "bedroom"),
            ("kitchen", "bedroom"),
            ("kitchen", "hallway"),
            ("bedroom", "kitchen"),
        ]
        result = _summarize_room_confusion(pairs)
        assert result["confusion_pairs"][0] == {"true_room": "kitchen", "pred_room": "bedroom", "count": 2}
        counts = [p["count"] for p in result["confusion_pairs"]]
        assert counts == sorted(counts, reverse=True)
        assert result["rooms"]["kitchen"]["correct"] == 0
        assert result["rooms"]["kitchen"]["accuracy"] == 0.0

    def test_overall_accuracy_is_correct_over_total(self) -> None:
        pairs = [("a", "a"), ("a", "b"), ("b", "b"), ("b", "b")]
        result = _summarize_room_confusion(pairs)
        assert result["overall_accuracy"] == 0.75

    def test_empty_pairs_yields_zero_accuracy_and_empty_rooms(self) -> None:
        result = _summarize_room_confusion([])
        assert result == {"rooms": {}, "confusion_pairs": [], "overall_accuracy": 0.0}


# ---------------------------------------------------------------------------
# Tests: loo_accuracy room_confusion (gap #12 — per-room scoreboard)
# ---------------------------------------------------------------------------


class TestLooRoomConfusion:
    """Tests for room_confusion surfaced on loo_accuracy() (both algorithms)."""

    def test_knn_reports_room_confusion_when_points_are_labeled(self) -> None:
        store = _make_store(points=_grid_points())
        result = store.loo_accuracy()
        assert result is not None
        assert "room_confusion" in result
        rc = result["room_confusion"]
        assert set(rc["rooms"]) <= {"kitchen", "bedroom"}
        assert 0.0 <= rc["overall_accuracy"] <= 1.0

    def test_knn_omits_room_confusion_when_points_unlabeled(self) -> None:
        pts = [
            _make_point(x_m=float(i), y_m=float(i), room="",
                        readings={"s1": -40.0 - i, "s2": -70.0 + i})
            for i in range(4)
        ]
        result = _make_store(points=pts).loo_accuracy()
        assert result is not None
        assert "room_confusion" not in result

    def test_rf_oob_reports_room_confusion_when_trained(self) -> None:
        pts = _grid_points()
        store = _make_store(points=pts)
        rf = RandomForestLocator()
        rf.train(pts)
        store._rf = rf

        result = store.loo_accuracy(algorithm="rf")
        assert result is not None
        if "room_confusion" in result:
            rc = result["room_confusion"]
            assert set(rc["rooms"]) <= {"kitchen", "bedroom"}


# ---------------------------------------------------------------------------
# Tests: async_remap_from_metres safety (issue #56 — corner pile-up)
# ---------------------------------------------------------------------------


class _FakeModel:
    """Model stub whose metres_to_map_frac returns preset fracs per (x_m, y_m)."""

    def __init__(self, mapping):
        self._mapping = mapping

    def metres_to_map_frac(self, x_m, y_m, map_id):
        return self._mapping.get((x_m, y_m))


def _remap_point(x_m: float, y_m: float, map_id: str = "map1", x_frac: float = 0.5, y_frac: float = 0.5) -> dict:
    p = _make_point(map_id=map_id, x_frac=x_frac, y_frac=y_frac)
    p["x_m"] = x_m
    p["y_m"] = y_m
    return p


async def test_remap_out_of_range_point_keeps_existing_fracs() -> None:
    """A point re-deriving outside the map keeps its fracs (no corner clamp)."""
    pts = [
        _remap_point(1.0, 1.0, x_frac=0.4, y_frac=0.4),   # re-derives in range
        _remap_point(2.0, 2.0, x_frac=0.7, y_frac=0.7),   # re-derives NEGATIVE
    ]
    store = _make_store(pts)
    store._model = _FakeModel({(1.0, 1.0): (0.3, 0.3), (2.0, 2.0): (-0.4, -0.6)})
    count = await store.async_remap_from_metres("map1")
    assert count == 1
    assert store.data["points"][0]["x_frac"] == 0.3
    # The bad point was NOT clamped to (0,0) — old behavior — nor moved at all
    assert store.data["points"][1]["x_frac"] == 0.7
    assert store.data["points"][1]["y_frac"] == 0.7


async def test_remap_aborts_when_majority_out_of_range() -> None:
    """If most owned points re-derive out of range, the whole remap is a no-op."""
    pts = [
        _remap_point(1.0, 1.0, x_frac=0.1, y_frac=0.1),
        _remap_point(2.0, 2.0, x_frac=0.2, y_frac=0.2),
        _remap_point(3.0, 3.0, x_frac=0.3, y_frac=0.3),
    ]
    store = _make_store(pts)
    store._model = _FakeModel({
        (1.0, 1.0): (0.5, 0.5),      # fine
        (2.0, 2.0): (-1.0, -1.0),    # out of range
        (3.0, 3.0): (-2.0, -2.0),    # out of range
    })
    count = await store.async_remap_from_metres("map1")
    assert count == 0
    for i, orig in enumerate([0.1, 0.2, 0.3]):
        assert store.data["points"][i]["x_frac"] == orig
    store.store.async_save.assert_not_awaited()


async def test_remap_never_reparents_a_point_to_a_photo() -> None:
    """A point belongs where the person stood, not to an image.

    Orphans used to be adopted by whichever map they happened to land inside
    — a one-way ratchet that quietly re-parented calibration data whenever a
    transform moved. Redrawing is drawing; it does not claim ownership.
    """
    orphan = _remap_point(1.0, 1.0, map_id="", x_frac=0.9, y_frac=0.9)
    store = _make_store([orphan])
    store._model = _FakeModel({(1.0, 1.0): (0.25, 0.75)})
    count = await store.async_remap_from_metres("map1")
    assert count == 0
    assert store.data["points"][0]["map_id"] == ""
    assert store.data["points"][0]["x_frac"] == 0.9


# ---------------------------------------------------------------------------
# End-to-end chain repro (issue #56): a 3D-alignment-style save demotes the
# master map, the transform recompute rebases the origin from stack offsets,
# and the calibration remap — driven by the REAL ModelStore math, not a stub —
# must refuse to destroy the points.
# ---------------------------------------------------------------------------

from custom_components.padspan_ha.model_store import ModelStore  # noqa: E402


def _real_model(transform: dict) -> ModelStore:
    m = ModelStore.__new__(ModelStore)
    m.hass = MagicMock()
    m.store = AsyncMock()
    m.store.async_save = AsyncMock()
    m.data = {"map_transforms": {"map1": dict(transform)}}
    return m


async def test_issue56_chain_origin_rebase_cannot_destroy_calibration() -> None:
    """Replays erkr's #56 damage steps against real transform math.

    Ground map measured as master: origin (0,0), 10m x 8m.  Points recorded
    in metres well inside the map.  The 3D alignment save flips is_master
    off and leaves stack offsets, after which the recompute path derives
    origin = offset * scale — here (6.0, 4.0) — so most points re-derive to
    negative fracs.  Pre-0.22.3 the remap clamped them all to (0,0); now it
    must abort and leave every frac untouched.
    """
    model = _real_model({
        "origin_x_m": 0.0, "origin_y_m": 0.0,
        "scale_x_m": 10.0, "scale_y_m": 8.0,
        "rotation_rad": 0.0, "floor_id": "main",
    })
    pts = [
        _remap_point(2.0, 2.0, x_frac=0.2, y_frac=0.25),
        _remap_point(3.0, 3.2, x_frac=0.3, y_frac=0.4),
        _remap_point(5.0, 4.0, x_frac=0.5, y_frac=0.5),
    ]
    cal = _make_store(pts)
    cal._model = model

    # Sanity: with the healthy transform the remap is a faithful no-op-ish
    # rewrite (fracs re-derive to their stored values).
    count = await cal.async_remap_from_metres("map1")
    assert count == 3
    assert cal.data["points"][0]["x_frac"] == pytest.approx(0.2)

    # The 3D-save consequence: origin rebased from stack offsets
    # (model_store.async_recompute_transform_for_map non-master branch:
    # origin = x_offset * scale) — is_master flipped off with offsets 0.6/0.5.
    model.data["map_transforms"]["map1"]["origin_x_m"] = 0.6 * 10.0
    model.data["map_transforms"]["map1"]["origin_y_m"] = 0.5 * 8.0

    # All three points now re-derive negative (e.g. (2-6)/10 = -0.4) —
    # exactly the condition that used to clamp the whole floor to (0,0).
    fx, fy = model.metres_to_map_frac(2.0, 2.0, "map1")
    assert fx < -0.05 and fy < -0.05

    count = await cal.async_remap_from_metres("map1")
    assert count == 0  # aborted as degenerate
    for p, (ox, oy) in zip(cal.data["points"], [(0.2, 0.25), (0.3, 0.4), (0.5, 0.5)]):
        assert p["x_frac"] == pytest.approx(ox)
        assert p["y_frac"] == pytest.approx(oy)
        assert (p["x_frac"], p["y_frac"]) != (0.0, 0.0)


# ---------------------------------------------------------------------------
# Re-anchor: the explicit, guarded way to change a map's world pose
# ---------------------------------------------------------------------------


async def test_reanchor_repairs_corrupted_origin() -> None:
    """The #56 recovery: metres are truth, an explicit re-anchor to the
    correct origin re-derives the pins back to consistency."""
    model = _real_model({
        "origin_x_m": 6.0, "origin_y_m": 4.0,        # corrupted by 3D-save flip
        "scale_x_m": 10.0, "scale_y_m": 8.0,
        "rotation_rad": 0.0, "floor_id": "main",
    })
    pts = [
        _remap_point(2.0, 2.0, x_frac=0.2, y_frac=0.25),
        _remap_point(3.0, 3.2, x_frac=0.3, y_frac=0.4),
        _remap_point(5.0, 4.0, x_frac=0.5, y_frac=0.5),
    ]
    cal = _make_store(pts)
    cal._model = model

    res = await model.async_reanchor_map(
        "map1", {"stack": {}}, cal,
        origin_x_m=0.0, origin_y_m=0.0, rotation_rad=0.0,
    )
    assert res["ok"] is True
    assert res["cal_points_remapped"] == 3
    t = model.data["map_transforms"]["map1"]
    assert t["origin_x_m"] == 0.0 and t["origin_y_m"] == 0.0
    assert t["origin_anchored"] is True
    # Pins re-derive to fracs consistent with their metres again.
    assert cal.data["points"][0]["x_frac"] == pytest.approx(0.2)
    assert cal.data["points"][0]["y_frac"] == pytest.approx(0.25)
    assert cal.data["points"][2]["x_frac"] == pytest.approx(0.5)
    # Metres untouched (write-once).
    assert cal.data["points"][0]["x_m"] == 2.0


async def test_reanchor_refuses_stranding_pose() -> None:
    """A pose that lands most pins off the map is refused with NO writes."""
    model = _real_model({
        "origin_x_m": 0.0, "origin_y_m": 0.0,
        "scale_x_m": 10.0, "scale_y_m": 8.0,
        "rotation_rad": 0.0, "floor_id": "main",
    })
    pts = [
        _remap_point(2.0, 2.0, x_frac=0.2, y_frac=0.25),
        _remap_point(5.0, 4.0, x_frac=0.5, y_frac=0.5),
    ]
    cal = _make_store(pts)
    cal._model = model

    res = await model.async_reanchor_map(
        "map1", {"stack": {}}, cal,
        origin_x_m=100.0, origin_y_m=100.0, rotation_rad=0.0,
    )
    assert res["ok"] is False
    assert res["error"] == "points_out_of_range"
    assert res["out_of_range"] == 2
    # Rolled back in memory, nothing persisted, fracs untouched.
    t = model.data["map_transforms"]["map1"]
    assert t["origin_x_m"] == 0.0 and t["origin_y_m"] == 0.0
    model.store.async_save.assert_not_awaited()
    cal.store.async_save.assert_not_awaited()
    assert cal.data["points"][0]["x_frac"] == pytest.approx(0.2)


async def test_reanchor_with_no_pose_moves_nothing_and_still_re_derives() -> None:
    """With NO field stated this is a no-op that still runs the guard.

    It used to derive the pose from the stack — "make the world match the
    display", with `(0,0)` for whichever map carried the master flag. There is
    no display-only copy to match: the stack is derived from this record, so
    reading it here would be the record being re-derived from itself. The pins
    still re-derive, which is what makes this the idempotence path.
    """
    model = _real_model({
        "origin_x_m": 0.0, "origin_y_m": 0.0,
        "scale_x_m": 10.0, "scale_y_m": 8.0,
        "rotation_rad": 0.0, "floor_id": "main",
    })
    pts = [_remap_point(2.0, 2.0, x_frac=0.9, y_frac=0.9)]  # frac stale
    cal = _make_store(pts)
    cal._model = model

    res = await model.async_reanchor_map("map1", {"stack": {}}, cal)
    assert res["ok"] is True
    t = model.data["map_transforms"]["map1"]
    assert t["origin_x_m"] == 0.0 and t["origin_y_m"] == 0.0
    assert cal.data["points"][0]["x_frac"] == pytest.approx(0.2)  # repaired
    assert cal.data["points"][0]["y_frac"] == pytest.approx(0.25)


async def test_reanchor_unmeasured_map_errors() -> None:
    """No transform (or no scale) → nothing to re-anchor."""
    model = _real_model({"floor_id": "main"})
    res = await model.async_reanchor_map("map1", {"stack": {}}, None)
    assert res == {"ok": False, "error": "not_measured"}


async def test_reanchor_with_rotation_repairs_pins() -> None:
    """The rotation half of the pose works through the repair path: pins
    re-derive through the rotated frame and round-trip back to their metres."""
    import math as _math
    model = _real_model({
        "origin_x_m": 6.0, "origin_y_m": 4.0,        # corrupt
        "scale_x_m": 10.0, "scale_y_m": 8.0,
        "rotation_rad": 0.0, "floor_id": "main",
    })
    rot = _math.pi / 6                                # re-anchor to 30°
    # Pins whose metres sit inside the ROTATED frame at origin (1, 1).
    def _world(fx, fy):
        dx, dy = fx * 10.0, fy * 8.0
        return (1.0 + dx * _math.cos(rot) - dy * _math.sin(rot),
                1.0 + dx * _math.sin(rot) + dy * _math.cos(rot))
    targets = [(0.2, 0.25), (0.5, 0.5), (0.8, 0.4)]
    pts = [_remap_point(*_world(fx, fy), x_frac=0.9, y_frac=0.9)
           for fx, fy in targets]
    cal = _make_store(pts)
    cal._model = model

    res = await model.async_reanchor_map(
        "map1", {"stack": {}}, cal,
        origin_x_m=1.0, origin_y_m=1.0, rotation_rad=rot,
    )
    assert res["ok"] is True
    assert res["cal_points_remapped"] == 3
    t = model.data["map_transforms"]["map1"]
    assert t["rotation_rad"] == pytest.approx(rot, abs=1e-6)
    for p, (fx, fy) in zip(cal.data["points"], targets):
        assert p["x_frac"] == pytest.approx(fx, abs=1e-3)
        assert p["y_frac"] == pytest.approx(fy, abs=1e-3)


async def test_reanchor_partial_explicit_pose_keeps_other_fields() -> None:
    """Giving only origin_x_m selects the explicit branch; the unspecified
    fields come from the stored transform, not the stack."""
    model = _real_model({
        "origin_x_m": 6.0, "origin_y_m": 4.0,
        "scale_x_m": 10.0, "scale_y_m": 8.0,
        "rotation_rad": 0.25, "floor_id": "main",
    })
    res = await model.async_reanchor_map(
        "map1", {"stack": {"is_master": True, "rotation": 90}}, None,
        origin_x_m=2.0,
    )
    assert res["ok"] is True
    t = model.data["map_transforms"]["map1"]
    assert t["origin_x_m"] == 2.0                    # explicit
    assert t["origin_y_m"] == 4.0                    # from stored, NOT stack
    assert t["rotation_rad"] == pytest.approx(0.25)  # from stored, NOT stack


async def test_reanchor_does_not_adopt_orphans() -> None:
    """Re-anchor must not adopt foreign orphan pins (map_id='') — a wrong
    pose would claim them and the guard would then refuse the corrective
    re-anchor: a one-way ratchet (lean-review finding)."""
    model = _real_model({
        "origin_x_m": 0.0, "origin_y_m": 0.0,
        "scale_x_m": 10.0, "scale_y_m": 8.0,
        "rotation_rad": 0.0, "floor_id": "main",
    })
    pts = [
        _remap_point(5.0, 4.0, x_frac=0.5, y_frac=0.5),                # owned
        _remap_point(12.0, 12.0, map_id="", x_frac=0.1, y_frac=0.1),   # orphan
    ]
    cal = _make_store(pts)
    cal._model = model

    # Wrong pose (4,4): owned pin still in range, orphan lands in range too.
    res = await model.async_reanchor_map(
        "map1", {"stack": {}}, cal,
        origin_x_m=4.0, origin_y_m=4.0, rotation_rad=0.0,
    )
    assert res["ok"] is True
    assert cal.data["points"][1]["map_id"] == ""      # NOT adopted
    # The corrective re-anchor back to (0,0) is therefore still possible.
    res2 = await model.async_reanchor_map(
        "map1", {"stack": {}}, cal,
        origin_x_m=0.0, origin_y_m=0.0, rotation_rad=0.0,
    )
    assert res2["ok"] is True
    assert cal.data["points"][0]["x_frac"] == pytest.approx(0.5)      # restored
    # Normal map-save remap still adopts (behavior unchanged elsewhere).
    n = await cal.async_remap_from_metres("map1")
    assert cal.data["points"][1]["map_id"] == ""       # 12,12 out of range anyway
    assert n >= 1


async def test_reanchor_rolls_back_on_remap_failure() -> None:
    """A downstream save failure must not leave the new pose persisted over
    old fracs — full rollback of transform + calibration (codex review)."""
    model = _real_model({
        "origin_x_m": 6.0, "origin_y_m": 4.0,
        "scale_x_m": 10.0, "scale_y_m": 8.0,
        "rotation_rad": 0.0, "floor_id": "main",
    })
    pts = [_remap_point(2.0, 2.0, x_frac=0.9, y_frac=0.9)]
    cal = _make_store(pts)
    cal._model = model
    cal.store.async_save = AsyncMock(side_effect=OSError("disk full"))

    res = await model.async_reanchor_map(
        "map1", {"stack": {}}, cal,
        origin_x_m=0.0, origin_y_m=0.0, rotation_rad=0.0,
    )
    assert res["ok"] is False
    assert res["error"] == "remap_failed"
    t = model.data["map_transforms"]["map1"]
    assert t["origin_x_m"] == 6.0 and t["origin_y_m"] == 4.0   # rolled back
    assert cal.data["points"][0]["x_frac"] == pytest.approx(0.9)  # restored


# ---------------------------------------------------------------------------
# Audit fixes: top-k room vote + symmetric missing-scanner penalty
# ---------------------------------------------------------------------------


def test_knn_room_is_topk_vote_not_single_nearest() -> None:
    """One noisy nearest sample must not decide the room when the rest of
    the top-k agree on another."""
    pts = [
        # Nearest by a hair, mislabeled
        _make_point(x_frac=0.1, y_frac=0.1, room="Mislabeled",
                    readings={"s1": -60.0, "s2": -70.0}),
        # Four barely-further points that agree
        _make_point(x_frac=0.2, y_frac=0.2, room="Kitchen",
                    readings={"s1": -61.0, "s2": -70.0}),
        _make_point(x_frac=0.21, y_frac=0.2, room="Kitchen",
                    readings={"s1": -61.0, "s2": -69.0}),
        _make_point(x_frac=0.2, y_frac=0.21, room="Kitchen",
                    readings={"s1": -59.0, "s2": -71.0}),
        _make_point(x_frac=0.22, y_frac=0.22, room="Kitchen",
                    readings={"s1": -61.5, "s2": -70.0}),
    ]
    store = _make_store(pts)
    res = store.knn_locate({"s1": -60.0, "s2": -70.0}, map_id="map1")
    assert res is not None
    assert res["nearest_room"] == "Kitchen"


def test_knn_room_scores_expose_the_runner_up_not_just_the_winner() -> None:
    """The best-in-class 'why this room' breakdown (gap #2): the weighted
    room vote behind nearest_room must be visible, not discarded the moment
    argmax picks a winner — a near-tie should show as two comparable
    fractions, not a single 100% answer with no runner-up."""
    pts = [
        _make_point(x_frac=0.1, y_frac=0.1, room="Kitchen",
                    readings={"s1": -60.0, "s2": -70.0}),
        _make_point(x_frac=0.11, y_frac=0.11, room="Kitchen",
                    readings={"s1": -60.5, "s2": -70.5}),
        _make_point(x_frac=0.5, y_frac=0.5, room="Hallway",
                    readings={"s1": -61.0, "s2": -71.0}),
    ]
    store = _make_store(pts)
    res = store.knn_locate({"s1": -60.0, "s2": -70.0}, map_id="map1", k=3)
    assert res is not None
    assert res["nearest_room"] == "Kitchen"
    scores = res["room_scores"]
    assert set(scores) == {"Kitchen", "Hallway"}
    assert scores["Kitchen"] > scores["Hallway"], \
        "the winning room's fraction must exceed the runner-up's"
    assert math.isclose(sum(scores.values()), 1.0, abs_tol=0.01), \
        "room_scores is a probability-like breakdown — it must sum to 1"


def test_knn_room_scores_is_empty_when_no_point_has_a_room_label() -> None:
    pts = [_make_point(x_frac=0.2, y_frac=0.2, room="", readings={"s1": -60.0})]
    store = _make_store(pts)
    res = store.knn_locate({"s1": -60.0}, map_id="map1")
    assert res is not None
    assert res["room_scores"] == {}


def test_knn_missing_penalty_is_symmetric() -> None:
    """A rich fingerprint matched by a sparse query must score worse than an
    equal-coverage fingerprint with identical shared readings."""
    rich = _make_point(x_frac=0.3, y_frac=0.3, room="Rich",
                       readings={"s1": -60.0, "s2": -70.0, "s3": -80.0,
                                 "s4": -85.0, "s5": -88.0, "s6": -90.0})
    lean = _make_point(x_frac=0.7, y_frac=0.7, room="Lean",
                       readings={"s1": -60.0, "s2": -70.0})
    store = _make_store([rich, lean])
    res = store.knn_locate({"s1": -60.0, "s2": -70.0}, map_id="map1", k=1)
    assert res is not None
    # Shared readings are identical for both; the rich point's 4 unmatched
    # scanners must penalize it, so the lean point wins.
    assert res["nearest_room"] == "Lean"


def test_knn_refuses_to_answer_from_photo_coordinates() -> None:
    """A point with no real-world position is a fingerprint, not a location.

    k-NN used to fall back to averaging x_frac across whichever photo won a
    weighted vote — a position in picture space, which then had to be mapped
    back through a transform to mean anything. Points without metres are now
    simply not locatable.
    """
    pts = [
        _make_point(x_frac=0.2, y_frac=0.2, room="kitchen",
                    readings={"s1": -50.0, "s2": -60.0})
        for _ in range(4)
    ]
    for p in pts:
        p.pop("x_m", None)
        p.pop("y_m", None)
    store = _make_store(points=pts)
    assert store.knn_locate({"s1": -50.0, "s2": -60.0}) is None


def test_knn_answers_in_metres_and_names_no_photo() -> None:
    pts = [
        _make_point(x_frac=0.2, y_frac=0.2, room="kitchen",
                    readings={"s1": -50.0, "s2": -60.0}),
        _make_point(x_frac=0.25, y_frac=0.25, room="kitchen",
                    readings={"s1": -52.0, "s2": -62.0}),
        _make_point(x_frac=0.8, y_frac=0.8, room="bedroom",
                    readings={"s1": -80.0, "s2": -40.0}),
        _make_point(x_frac=0.85, y_frac=0.85, room="bedroom",
                    readings={"s1": -82.0, "s2": -42.0}),
    ]
    store = _make_store(points=pts)
    result = store.knn_locate({"s1": -50.0, "s2": -60.0})
    assert result is not None
    assert result["x_m"] == pytest.approx(2.0, abs=1.0)
    assert "x_frac" not in result and "y_frac" not in result


# ── A point with no position is not a calibration point ──────────────────────

class TestPositionlessPointsAreRefused:
    """A calibration point IS a position with readings attached.

    When the map a point was placed on has never been measured,
    `map_frac_to_metres` has nothing to convert with and returns None. The
    store used to save the point anyway with no x_m/y_m: it counted toward the
    total, showed in every "N points" figure, and was ignored by every learner
    that needs a location. The user saw a saved point; positioning saw nothing.

    Refusing at save time is the only moment the user can still act on it.
    """

    @staticmethod
    def _readings():
        return [{"source": "AA:01", "mean_rssi": -60.0, "rssi_samples": [-60.0]}]

    async def test_a_point_on_an_unmeasured_map_is_refused_with_a_reason(self):
        store = _make_store()
        model = MagicMock()
        model.map_frac_to_metres.return_value = None       # unmeasured map
        store._model = model
        store._async_train_rf = AsyncMock()

        with pytest.raises(ValueError, match="no metre scale"):
            await store.async_add_point({
                "map_id": "unmeasured", "x_frac": 0.4, "y_frac": 0.5,
                "room": "Kitchen", "scanner_readings": self._readings(),
            })
        assert store.data["points"] == [], "a positionless point was stored"
        store.store.async_save.assert_not_awaited()

    async def test_a_point_on_a_measured_map_still_saves(self):
        """The ordinary path must be untouched."""
        store = _make_store()
        model = MagicMock()
        model.map_frac_to_metres.return_value = (4.2, -3.1)
        store._model = model
        store._async_train_rf = AsyncMock()

        saved = await store.async_add_point({
            "map_id": "ground", "x_frac": 0.4, "y_frac": 0.5,
            "room": "Kitchen", "scanner_readings": self._readings(),
        })
        assert saved["x_m"] == 4.2 and saved["y_m"] == -3.1
        assert len(store.data["points"]) == 1

    async def test_explicit_metres_need_no_map_at_all(self):
        """Mapless / beacon auto-calibration supplies metres directly and must
        keep working — this is the path the coordinator uses for pinned beacons."""
        store = _make_store()
        store._model = None
        store._async_train_rf = AsyncMock()

        saved = await store.async_add_point({
            "map_id": "", "x_m": 1.5, "y_m": 2.5, "room": "Kitchen",
            "scanner_readings": self._readings(),
        })
        assert saved["x_m"] == 1.5 and saved["y_m"] == 2.5

    async def test_a_point_no_plan_holds_is_kept_in_metres_alone(self):
        """Pin & Listen, Roam and the Radio verifier send no map_id and no fractions for a spot on no plan's picture
        (calibration.js _planFrac null): it is kept in metres with no plan, as the robovac's points are."""
        store = _make_store()
        store._model = None
        store._async_train_rf = AsyncMock()

        saved = await store.async_add_point({
            "x_m": 12.0, "y_m": -3.5, "floor_id": "main", "room": "Garage",
            "scanner_readings": self._readings(),
        })
        assert saved["map_id"] == "" and saved["x_m"] == 12.0 and saved["y_m"] == -3.5 and saved["floor_id"] == "main"
        assert store.data["points"] == [saved]


# ---------------------------------------------------------------------------
# A point is on a floor: the room's, else the plan's, never blank by default
# ---------------------------------------------------------------------------


class _FabricModel:
    """Just enough ModelStore for floor resolution."""

    def room_geometry_m(self):
        return {"South Suite": {"floor_id": "basement", "type": "poly", "points_m": []}}

    def room_meta(self):
        return {"Pantry": {"floor_id": "main"}}

    def floor_base_elevations_m(self):
        return {"basement": 0.0, "main": 3.0, "upper": 5.3}


def test_a_blank_floor_is_filled_from_the_rooms_fabric_floor() -> None:
    store = _make_store()
    store._model = _FabricModel()
    assert store._resolve_floor_id("", "South Suite") == "basement"
    assert store._resolve_floor_id("", "Pantry") == "main"          # room_meta fallback
    assert store._resolve_floor_id("upper", "South Suite") == "upper"  # caller wins
    assert store._resolve_floor_id("", "Nowhere") == ""            # multi-floor: stays honest


@pytest.mark.asyncio
async def test_backfill_gives_floorless_points_a_floor() -> None:
    """127 points on the reference house had no floor and counted for no
    storey — the basement had four points on its plan and drew no warp grid.
    Room's fabric floor first; else the floor of the plan they were placed on."""
    store = _make_store([
        {"id": "a", "map_id": "bplan", "room": "South Suite", "floor_id": ""},
        {"id": "b", "map_id": "bplan", "room": "", "floor_id": ""},
        {"id": "c", "map_id": "", "room": "", "floor_id": ""},
        {"id": "d", "map_id": "bplan", "room": "Kitchen", "floor_id": "main"},
    ])
    store._model = _FabricModel()
    n = await store.async_backfill_floors({"bplan": "basement"})
    assert n == 2
    by = {p["id"]: p["floor_id"] for p in store.data["points"]}
    assert by == {"a": "basement", "b": "basement", "c": "", "d": "main"}
    store.store.async_save.assert_awaited_once()


@pytest.mark.asyncio
async def test_one_scanner_auto_points_are_pruned_and_human_points_are_not() -> None:
    """The auto-injector wrote one Kalman value per scanner, so every auto
    point was stored as one scanner's single reading flagged undersampled —
    not a fingerprint; k-NN matched fifty of them on any faint reading."""
    store = _make_store([
        {"id": "a", "label": "[auto] beacon", "quality": "undersampled",
         "scanner_readings": [{"source": "s1", "mean_rssi": -95}]},
        {"id": "b", "label": "[auto] beacon",
         "scanner_readings": [{"source": "s1", "mean_rssi": -70}, {"source": "s2", "mean_rssi": -80}]},
        {"id": "c", "label": "Kitchen corner", "quality": "undersampled",
         "scanner_readings": [{"source": "s1", "mean_rssi": -90}]},   # a person saved this
    ])
    n = await store.async_prune_one_scanner_auto_points()
    assert n == 1
    assert [p["id"] for p in store.data["points"]] == ["b", "c"]


# ---------------------------------------------------------------------------
# Replace Scanner / Relearn Radio retrain the forest
# ---------------------------------------------------------------------------


class TestSwapAndRelearn:
    """The forest's scanner columns are fixed when it is trained; both tools
    changed the readings without retraining it. Now the forest is marked out
    of date, and trains again (in the background, never waited for) when the
    positioning setting uses it (test_rf_background.py)."""

    @staticmethod
    async def _call(handler, store, msg, algorithm="knn"):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, MagicMock, patch
        from custom_components.padspan_ha import ws_calibration
        from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
        conn = MagicMock()
        store.hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"positioning_algorithm": algorithm})}}
        store.hass.async_create_background_task = MagicMock(side_effect=lambda coro, *a, **kw: coro.close())
        store._async_train_rf = AsyncMock()
        store.async_backup_first = AsyncMock(return_value="bk_test")   # its backup: tests/test_calibration_changes.py
        store.compute_model = MagicMock(side_effect=lambda **kw: setattr(store, "_stale_at_compute", store.rf_stale))
        with patch.object(ws_calibration, "_get_cal_store", AsyncMock(return_value=store)):
            await getattr(ws_calibration, handler)(MagicMock(), conn, msg)
        return conn

    @pytest.mark.parametrize("algorithm", ["knn", "rf"])
    async def test_swap_marks_the_forest_and_keeps_new_scanners_own_reading(self, algorithm) -> None:
        both = _make_point(readings={"old": -60.0, "new": -70.0})
        only_old = _make_point(x_frac=0.2, readings={"old": -65.0})
        store = _make_store(points=[both, only_old])
        conn = await self._call("ws_calibration_swap_radio", store,
                                {"id": 1, "old_source": "old", "new_source": "new"}, algorithm)
        store._async_train_rf.assert_not_awaited()      # never waited for
        assert store.rf_stale
        assert store.hass.async_create_background_task.call_count == (algorithm == "rf")
        assert [r["source"] for r in both["scanner_readings"]] == ["new"]
        assert both["scanner_readings"][0]["mean_rssi"] == -70.0
        assert [r["source"] for r in only_old["scanner_readings"]] == ["new"]
        res = conn.send_result.call_args.args[1]
        assert res["updated_readings"] == 1 and res["dropped_readings"] == 1

    @pytest.mark.parametrize("algorithm", ["knn", "rf"])
    async def test_relearn_marks_the_forest_before_the_model_is_computed(self, algorithm) -> None:
        store = _make_store(points=[_make_point(readings={"s1": -60.0})])
        await self._call("ws_calibration_relearn_radio", store,
                         {"id": 1, "source": "s1", "gain_db": 3}, algorithm)
        store._async_train_rf.assert_not_awaited()
        assert store._stale_at_compute is True          # its accuracy is not reported as today's
        assert store.hass.async_create_background_task.call_count == (algorithm == "rf")



# ═══ 0.38.177: the refusal has a reason the report can count, and the tab
# says a floor needs measuring before anyone stands still for a capture ════

async def test_the_no_scale_refusal_is_its_own_error_and_counted_as_such(monkeypatch):
    from custom_components.padspan_ha import ws_calibration as W
    from custom_components.padspan_ha.calibration_store import NoScaleError
    assert issubclass(NoScaleError, ValueError)        # old callers catching ValueError still do
    counted = []
    monkeypatch.setattr(W, "_bump", lambda _h, name, n=1: counted.append(name))
    for exc, word in ((NoScaleError("This map has no metre scale yet"), "calibration_save_refused_no_scale"),
                      (RuntimeError("disk full"), "calibration_save_failed_other")):
        cal = MagicMock()
        cal.async_add_point = AsyncMock(side_effect=exc)
        monkeypatch.setattr(W, "_get_cal_store", AsyncMock(return_value=cal))
        conn = MagicMock()
        await _call_save(W, conn)
        conn.send_error.assert_called_once()
        assert counted[-1] == word


async def _call_save(W, conn):
    import inspect
    fn = W.ws_calibration_save_point
    while hasattr(fn, "__wrapped__"):
        fn = fn.__wrapped__
    res = fn(MagicMock(), conn, {"id": 1, "point": {}})
    if inspect.isawaitable(res):
        await res


def test_the_calibration_tab_checks_the_floor_has_rooms_before_a_capture(tmp_path):
    """The guide only moves past Setup with a floor that can take a point; Pin & Listen and Roam show the way to
    Mapping instead of collecting points that have nowhere to go (an install's first day, 2026-10-24: seven refused
    saves). A point is a spot on the floor drawn from its traced rooms in metres, never a plan's picture (the owner,
    2026-12-22); and wherever 0.38.370 let a point go (a plan with a scale) one still goes: rooms traced only on that
    plan, or none yet, never block, they are said."""
    from pathlib import Path
    www = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
    js = (www / "views" / "calibration.js").read_text(encoding="utf-8")
    assert "const ready = !!(cs.deviceId && fid && _floorDrawn(ctx, fid));" in js
    for fn in ("function _pinAndListen(", "function _roam("):
        body = js[js.index(fn):]
        body = body[:body.index("const pts = calData.points || [];")]
        assert "if (!_floorDrawn(ctx, floorId))" in body and "_noRoomsCard(ctx, el, cs)" in body, fn
    helper = js[js.index("function _floorDrawn("):js.index("function _noRoomsCard(")]
    assert "if (!ctx.state._modelLoaded) return true;" in helper, "no model loaded yet must not block"
    # Run for real, with the one floor drawing's rooms (robovac_link.js roomShapes) and the placement maths
    # (stack_transform.js): before model_get answers, nothing is blocked (the stable review, 2026-10-29).
    import json as _json, shutil as _sh, subprocess as _sp
    node = _sh.which("node")
    if not node:
        return
    code = js[js.index("function _floorDrawn("):js.index("// The steps' names in the panel's language")]
    den = {"Den": {"floor_id": "upper", "points_m": [[0, 0], [1, 0], [1, 1]]}}
    tf = {"origin_x_m": 0, "origin_y_m": 0, "scale_x_m": 10, "scale_y_m": 8}
    plan = lambda **kw: {"id": "p", "floor_id": "upper", **kw}  # noqa: E731
    cases = [({"_modelLoaded": False, "model": {"room_geometry_m": {}}}, "upper", True),
             ({"_modelLoaded": True, "model": {"room_geometry_m": {}}}, "upper", False),
             ({"_modelLoaded": True, "model": {"room_geometry_m": den}}, "upper", True),
             ({"_modelLoaded": True, "model": {"room_geometry_m": den}}, "main", False),
             ({"_modelLoaded": True}, "upper", True),
             # A plan of the floor with a scale, its rooms traced on it only or none yet: 0.38.370 took points there.
             ({"_modelLoaded": True, "model": {"room_geometry_m": {}, "map_transforms": {"p": tf}},
               "maps": {"list": [plan(room_bounds={"Den": {"type": "poly", "points": [[0, 0], [1, 0], [1, 1]]}})]}}, "upper", True),
             ({"_modelLoaded": True, "model": {"room_geometry_m": {}, "map_transforms": {"p": tf}}, "maps": {"list": [plan()]}}, "upper", True),
             # ...never a plan with no scale, a placement of no size, or another floor's plan.
             ({"_modelLoaded": True, "model": {"room_geometry_m": {}, "map_transforms": {}}, "maps": {"list": [plan(room_bounds={"Den": {}})]}}, "upper", False),
             ({"_modelLoaded": True, "model": {"room_geometry_m": {}, "map_transforms": {"p": {**tf, "scale_x_m": 0}}}, "maps": {"list": [plan()]}}, "upper", False),
             ({"_modelLoaded": True, "model": {"room_geometry_m": {}, "map_transforms": {"p": tf}}, "maps": {"list": [plan()]}}, "main", False)]
    views = www / "views"
    head = (f"const FD = await import({_json.dumps((views / 'robovac_link.js').as_uri())});\n"
            f"const PV = await import({_json.dumps((views / 'plan_viewer.js').as_uri())});\n"
            f"const {{ metresToMapFrac, mapFracToMetres }} = await import({_json.dumps((views / 'stack_transform.js').as_uri())});\n"
            "const t = (s) => s;\n")
    script = head + code + "\n" + "".join(
        f"console.log(JSON.stringify(_floorDrawn({{state: {_json.dumps(st)}}}, {_json.dumps(fid)})));\n" for st, fid, _ in cases)
    # What the floor's card says, where its button goes, and the report's word (only when no point can go on it).
    script += r"""
const el = (tag, attrs, kids) => ({ tag, attrs: attrs || {}, kids: [].concat(kids || []) });
const text = (n) => typeof n === 'string' ? n : (n.kids || []).map(text).join(' ');
const card = (st, cs, events) => {
  const ctx = { state: st, actions: { telemetryEvent: (w) => events.push(w), renderRooms() {}, renderNav() {} } };
  const c = _noRoomsCard(ctx, el, cs);
  if (!c) return null;
  const b = c.kids.find(k => k.tag === 'button');
  b.attrs.onclick();
  return { note: c.attrs['data-cal-floor-note'], text: text(c), button: text(b), wizard: st._mapsWizard, view: st.view };
};
const tf = { origin_x_m: 0, origin_y_m: 0, scale_x_m: 10, scale_y_m: 8 };
const traced = { Den: { type: 'poly', points: [[0, 0], [1, 0], [1, 1]] } };
const ev = [];
const res = {
  house: card({ _modelLoaded: true, model: { room_geometry_m: { Den: { floor_id: 'upper', points_m: [[0, 0], [1, 0], [1, 1]] } } } }, { _floorId: 'upper' }, ev),
  notLoaded: card({ _modelLoaded: false, model: {} }, { _floorId: 'upper' }, ev),
  traced: card({ _modelLoaded: true, model: { room_geometry_m: {}, map_transforms: { a: tf, b: tf } },
                 maps: { list: [{ id: 'a', floor_id: 'upper' }, { id: 'b', floor_id: 'upper', room_bounds: traced }] } }, { _floorId: 'upper', mapId: 'a' }, ev),
  outline: card({ _modelLoaded: true, model: { room_geometry_m: {}, map_transforms: { a: tf } },
                  maps: { list: [{ id: 'a', floor_id: 'upper' }] } }, { _floorId: 'upper', mapId: 'a' }, ev),
};
// Traced on a plan with no scale while another plan of the floor has one: said, with that plan's scale step, and
// points go on the other plan's outline meanwhile.
res.mixed = card({ _modelLoaded: true, model: { room_geometry_m: {}, map_transforms: { a: tf } },
                   maps: { list: [{ id: 'a', floor_id: 'upper' }, { id: 'u', floor_id: 'upper', room_bounds: traced }] } }, { _floorId: 'upper' }, ev);
const quiet = ev.length;
res.tracedNoScale = card({ _modelLoaded: true, model: { room_geometry_m: {}, map_transforms: {} },
                           maps: { list: [{ id: 'b', floor_id: 'upper', room_bounds: traced }] } }, { _floorId: 'upper' }, ev);
const cs = { _floorId: 'upper' };
res.unscaled = card({ _modelLoaded: true, model: { room_geometry_m: {}, map_transforms: {} }, maps: { list: [{ id: 'u', floor_id: 'upper' }] } }, cs, ev);
card({ _modelLoaded: true, model: { room_geometry_m: {}, map_transforms: {} }, maps: { list: [{ id: 'u', floor_id: 'upper' }] } }, cs, ev);
res.noPlan = card({ _modelLoaded: true, model: { room_geometry_m: {} }, maps: { list: [] } }, { _floorId: 'basement' }, ev);
console.log(JSON.stringify({ res, quiet, events: ev }));
"""
    run = tmp_path / "run.mjs"
    run.write_text(script, encoding="utf-8")
    out = _sp.run([node, str(run)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    lines = out.stdout.split("\n")
    assert [ln for ln in lines[:len(cases)]] == [_json.dumps(want) for *_, want in cases], out.stdout + out.stderr
    got = _json.loads(lines[len(cases)])
    r = got["res"]
    assert r["house"] is None and r["notLoaded"] is None
    # Traced on a plan with a scale: said, with the way to Put it on the map (the Setup Wizard's Finish on that plan),
    # never to its scale; calibration goes on (no report word: nothing is blocked).
    assert r["traced"]["note"] == "traced" and r["traced"]["wizard"] == {"step": 5, "mapId": "b"} and r["traced"]["view"] == "maps"
    assert "traced on the plan but not on the map of your house yet" in r["traced"]["text"] and "Put it on the map" in r["traced"]["button"]
    assert "Until then, points go on the rooms as traced on the plan." in r["traced"]["text"]
    assert r["outline"]["note"] == "outline" and r["outline"]["wizard"] == {"step": 3, "mapId": "a"}
    assert r["mixed"]["note"] == "traced" and r["mixed"]["wizard"] == {"step": 2, "mapId": "u"} and r["mixed"]["button"] == "Measure →"
    assert "Until then" not in r["mixed"]["text"] and "the plan they are traced on has no scale yet" in r["mixed"]["text"]
    assert got["quiet"] == 0
    # Nowhere for a point: traced on a plan with no scale (Measure, its scale step: Finish can't put rooms with no metres
    # on the map; it was Finish, which only said to set the scale),
    # a plan with no scale (its scale step), no plan (the upload step); the report's word once per floor.
    assert r["tracedNoScale"]["note"] == "traced" and r["tracedNoScale"]["wizard"] == {"step": 2, "mapId": "b"}
    assert r["tracedNoScale"]["button"] == "Measure →"
    assert r["unscaled"]["note"] == "none" and r["unscaled"]["wizard"] == {"step": 2, "mapId": "u"}
    assert r["noPlan"]["note"] == "none" and r["noPlan"]["wizard"] == {"step": 1, "mapId": None}
    assert got["events"] == ["calib_floor_no_rooms"] * 3, got["events"]


async def test_a_clear_on_purpose_is_counted_and_moves_the_reports_marker(monkeypatch):
    """So the next report does not read cleared points as lost."""
    import inspect
    from types import SimpleNamespace
    from custom_components.padspan_ha import ws_calibration as W
    from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
    counted = []
    monkeypatch.setattr(W, "_bump", lambda _h, name, n=1: counted.append(name))
    sets = {}

    async def _set(**kw):
        sets.update(kw)
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={}, async_set=_set)}}
    for cmd, word, msg in (("ws_calibration_clear", "calibration_cleared_all", {"id": 1}),
                           ("ws_calibration_clear_map", "calibration_cleared_map", {"id": 2, "map_id": "m1"})):
        cal = MagicMock()
        cal.data = {"points": [{"id": "keep"}] if cmd.endswith("_map") else []}
        cal.async_clear_all = AsyncMock(return_value=38)
        cal.async_clear_map = AsyncMock(return_value=3)
        monkeypatch.setattr(W, "_get_cal_store", AsyncMock(return_value=cal))
        fn = getattr(W, cmd)
        while hasattr(fn, "__wrapped__"):
            fn = fn.__wrapped__
        res = fn(hass, MagicMock(), msg)
        if inspect.isawaitable(res):
            await res
        assert counted[-1] == word
        assert sets["calibration_points_seen"] == len(cal.data["points"])
