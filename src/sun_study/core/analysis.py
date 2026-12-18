"""Aggregating ray hits into direct sunlight duration.

The engine knows nothing about the ADG. It answers "how many minutes of direct
sun did this point receive, under this weighting" and hands the number to
``rules``, which owns every threshold and every citation.

Weighting -- read this before trusting a duration
-------------------------------------------------
An assessment window of 09:00 to 15:00 at a 10 minute step contains **37**
instants, not 36, because both endpoints are included. Counting sunlit instants
and multiplying by the timestep therefore reports up to 370 minutes of sun in a
360 minute window.

The bias is small, always optimistic, and lands squarely on the 2 hour
threshold that decides whether an apartment complies. So the weighting is
explicit and travels with the result:

``TRAPEZOIDAL`` (default) gives the two endpoints half weight, so the weights
sum to exactly the window length. ``UNIFORM`` gives every instant full weight
and is offered only because some reference tools do it that way; it will report
370 minutes for a fully sunlit ADG window.

Sun along a wall -- the angle cut-off
-------------------------------------
A wall the sun is barely in front of -- the sun a degree or two off its plane --
is "facing" it by the sign of a dot product, and its samples are lit in the
model. Behind a real window that sun does nothing: a 150 mm reveal shades
1.7 m of glass at 5 degrees and 4.3 m at 2. Practice in NSW counts a wall in sun
only where the sun stands at least a few degrees off it, 5 by convention, and
the court's first sunlight principle asked 22.5 (Parsonage v Ku-ring-gai [2004]
NSWLEC 347, set aside in 2010). ``min_sun_angle_deg`` is that angle, measured
in plan -- the horizontal angle between the sun and the wall, as practice and
Parsonage measure it -- and applied to walls and windows alone (a surface within
15 degrees of vertical). Floors, roofs and the ground are lit whenever the sun
is on their side of them, as before. 0 is the old reading, the dot product's
sign everywhere. The ruleset sets it (D199); 5 when nothing does.

Continuity
----------
Some DCPs require an unbroken duration rather than a cumulative total, and the
same building can pass under one reading and fail under the other. Both are
computed here; which one governs is a ruleset decision, never a default buried
in the engine.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise

import numpy as np
import numpy.typing as npt

from sun_study.core.occlusion import Occluder
from sun_study.core.sampling import SamplePoints

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

__all__ = [
    "DEFAULT_BAND_EDGES_MINUTES",
    "DEFAULT_MIN_SUN_ANGLE_DEG",
    "Band",
    "BandedResult",
    "SunlightResult",
    "Weighting",
    "area_weighted_mean",
    "band_by_area",
    "candidate_rays",
    "cumulative_minutes",
    "faces_sun",
    "instant_weights",
    "lit_share_per_instant",
    "longest_continuous_minutes",
    "reached_by_sun",
    "sunlit_matrix",
]


class Weighting(StrEnum):
    """How much of the window each sampled instant stands for."""

    TRAPEZOIDAL = "trapezoidal"
    UNIFORM = "uniform"


def instant_weights(
    instant_count: int,
    timestep_minutes: float,
    weighting: Weighting = Weighting.TRAPEZOIDAL,
) -> FloatArray:
    """Minutes represented by each instant.

    Trapezoidal weights sum to ``(n - 1) * timestep``, the true window length.
    Uniform weights sum to ``n * timestep``, which overstates it by one step.
    """
    if instant_count < 0:
        raise ValueError(f"instant_count must be non-negative, got {instant_count}")
    if timestep_minutes <= 0.0:
        raise ValueError(f"timestep_minutes must be positive, got {timestep_minutes}")
    if instant_count == 0:
        return np.zeros(0, dtype=np.float64)

    weights = np.full(instant_count, float(timestep_minutes), dtype=np.float64)
    if weighting is Weighting.TRAPEZOIDAL and instant_count > 1:
        weights[0] = weights[-1] = timestep_minutes / 2.0
    elif weighting is Weighting.TRAPEZOIDAL:
        # A single instant spans no time at all under trapezoidal weighting.
        weights[0] = 0.0
    return weights


#: Degrees the sun must stand off a wall's plane, in plan, for the wall to be lit:
#: the convention practice uses, and the ruleset's own when it names none (D199).
DEFAULT_MIN_SUN_ANGLE_DEG = 5.0

#: A surface whose normal is this close to horizontal is a wall, and the angle
#: cut-off applies to it: within 15 degrees of vertical.
_WALL_NORMAL_Z = float(np.sin(np.radians(15.0)))


def faces_sun(
    normals: FloatArray,
    directions: FloatArray,
    min_sun_angle_deg: float = DEFAULT_MIN_SUN_ANGLE_DEG,
) -> BoolArray:
    """(n_points, n_instants): does each surface face each sun position.

    Every surface faces a sun on its side of it (the dot product's sign). A
    wall -- a surface within 15 degrees of vertical -- faces it only where the
    sun also stands more than ``min_sun_angle_deg`` off its plane, measured in
    plan: the horizontal angle between the sun's bearing and the wall. 0 is
    the sign alone, the reading before the cut-off existed.
    """
    if not 0.0 <= min_sun_angle_deg < 90.0:
        raise ValueError(f"min_sun_angle_deg must be in [0, 90), got {min_sun_angle_deg}")
    normals = np.asarray(normals, dtype=np.float64)
    facing = (normals @ directions.T) > 0.0
    if min_sun_angle_deg == 0.0 or not len(normals) or not len(directions):
        return facing
    wall = np.abs(normals[:, 2]) < _WALL_NORMAL_Z
    if not wall.any():
        return facing
    plan_n = normals[wall, :2]
    plan_n = plan_n / np.linalg.norm(plan_n, axis=1, keepdims=True)
    plan_s = directions[:, :2]
    reach = np.linalg.norm(plan_s, axis=1)
    # a sun straight overhead has no bearing: it stands in every wall's plane
    plan_s = np.divide(plan_s, reach[:, None], out=np.zeros_like(plan_s), where=reach[:, None] > 0)
    off = (plan_n @ plan_s.T) > np.sin(np.radians(min_sun_angle_deg))
    facing[wall] &= off
    return facing


#: Samples cast together by ``sunlit_matrix``. Every (sample, instant) pair
#: that faces a sun above the horizon becomes a ray -- an origin and a
#: direction, 48 bytes, and 16 more of index -- and they were once all
#: gathered before the first was cast. A shadow grid two kilometres across at a
#: metre, over the three default days, is about a hundred million rays and
#: nine gigabytes before any work is done, which is how a larger model ran out
#: of memory (roadmap R1). A block at a time the peak is a block's worth, and
#: the answer is the same bit for bit: every ray is still cast once, alone.
SAMPLE_BLOCK = 65_536


def sunlit_matrix(
    points: SamplePoints,
    occluder: Occluder,
    sun_vectors: FloatArray,
    *,
    progress: Callable[[int, int], None] | None = None,
    min_sun_angle_deg: float = DEFAULT_MIN_SUN_ANGLE_DEG,
) -> BoolArray:
    """Boolean (n_points, n_instants): did this point see the sun at that instant.

    ``sun_vectors`` are unit vectors towards the sun **in the same frame as the
    geometry**. Use ``core.orientation.sun_vectors_in_model_frame`` to get
    there from a ``SolarPosition``; passing raw ENU vectors alongside a rotated
    model is the single easiest way to produce a confident wrong answer.

    Two things are resolved before any ray is cast, which is both a large
    speed-up and a correctness requirement:

    * An instant where the sun is at or below the horizon lights nothing. The
      test is on the +Z component, so the model frame must be Z-up.
    * A point whose normal faces away from the sun is self-shaded by the
      surface it sits on, whatever else is in the scene. Casting that ray would
      ask the wrong question and could return a spurious hit-free result. On a
      wall, so is a point the sun stands within ``min_sun_angle_deg`` of, in
      plan (``faces_sun``; 0 for the sign alone).

    Cast ``SAMPLE_BLOCK`` samples at a time, so memory stays flat however big
    the grid. ``progress`` is told ``(samples done, samples in all)`` after
    each block: a cast of an hour is otherwise an hour of silence in a log,
    and a log that ends in silence cannot say whether the caster was still
    working when it stopped.
    """
    directions = np.ascontiguousarray(sun_vectors, dtype=np.float64)
    if directions.ndim != 2 or directions.shape[1] != 3:
        raise ValueError(f"sun_vectors must have shape (n, 3), got {directions.shape}")

    point_count, instant_count = len(points), len(directions)
    sunlit = np.zeros((point_count, instant_count), dtype=np.bool_)
    if point_count == 0 or instant_count == 0:
        return sunlit

    above_horizon = directions[:, 2] > 0.0
    for begin in range(0, point_count, SAMPLE_BLOCK):
        end = min(begin + SAMPLE_BLOCK, point_count)
        facing = faces_sun(points.normals[begin:end], directions, min_sun_angle_deg)
        pairs = np.argwhere(facing & above_horizon[None, :])
        if pairs.size:
            rows = pairs[:, 0] + begin
            blocked = occluder.any_hit(points.positions[rows], directions[pairs[:, 1]])
            sunlit[rows, pairs[:, 1]] = ~blocked
        if progress is not None:
            progress(end, point_count)
    return sunlit


def candidate_rays(
    points: SamplePoints,
    sun_vectors: FloatArray,
    min_sun_angle_deg: float = DEFAULT_MIN_SUN_ANGLE_DEG,
) -> int:
    """How many rays ``sunlit_matrix`` would cast: the pairs facing a sun that
    is up. Counted a block at a time, for the same reason it casts that way."""
    directions = np.ascontiguousarray(sun_vectors, dtype=np.float64)
    if directions.ndim != 2 or directions.shape[1] != 3 or not len(points):
        return 0
    above_horizon = directions[:, 2] > 0.0
    total = 0
    for begin in range(0, len(points), SAMPLE_BLOCK):
        facing = faces_sun(
            points.normals[begin : begin + SAMPLE_BLOCK], directions, min_sun_angle_deg
        )
        total += int(np.count_nonzero(facing & above_horizon[None, :]))
    return total


def reached_by_sun(
    points: SamplePoints,
    sun_vectors: FloatArray,
    min_sun_angle_deg: float = DEFAULT_MIN_SUN_ANGLE_DEG,
) -> dict[str, bool]:
    """Per parent: does the sun ever stand in front of this surface at all?

    The ray-free half of ``sunlit_matrix`` -- the same two tests, above the
    horizon and facing, with nothing cast. Zero minutes has two causes that
    look identical in a report and are opposite in what they mean. A window
    the sun never comes round to is the building's aspect, settled at sketch
    stage and unfixable by moving anything; a window the sun reaches and
    something blocks is an obstruction, and worth finding. On Kogarah 4 of the
    22 sunless flats were the first kind and 18 the second, and the single
    figure said neither.

    False for a parent with no samples facing any sun position, True as soon
    as one does. It is an upper bound on sunlight, so True never means the
    apartment gets sun -- only that the question of what blocks it is worth
    asking.
    """
    directions = np.ascontiguousarray(sun_vectors, dtype=np.float64)
    if directions.ndim != 2 or directions.shape[1] != 3:
        raise ValueError(f"sun_vectors must have shape (n, 3), got {directions.shape}")

    reached: dict[str, bool] = {}
    if len(points) == 0 or len(directions) == 0:
        return dict.fromkeys(points.unique_parents, False)

    above_horizon = directions[:, 2] > 0.0
    facing = faces_sun(points.normals, directions, min_sun_angle_deg)
    candidate = facing & above_horizon[None, :]
    for parent in points.unique_parents:
        reached[parent] = bool(candidate[points.mask_for(parent)].any())
    return reached


def cumulative_minutes(sunlit: BoolArray, weights: FloatArray) -> FloatArray:
    """Total sunlit minutes per point, one entry per row of ``sunlit``."""
    if sunlit.shape[1] != len(weights):
        raise ValueError(
            f"{sunlit.shape[1]} instants in the sunlit matrix but {len(weights)} weights"
        )
    return np.asarray(sunlit.astype(np.float64) @ weights, dtype=np.float64)


def longest_continuous_minutes(sunlit: BoolArray, timestep_minutes: float) -> FloatArray:
    """Longest unbroken sunlit span per point, in minutes.

    A run of ``k`` consecutive sunlit instants spans ``(k - 1) * timestep`` of
    continuous time, so a single isolated instant counts as zero. That is the
    conservative reading, and continuity thresholds exist precisely to exclude
    brief flashes of sun.
    """
    if timestep_minutes <= 0.0:
        raise ValueError(f"timestep_minutes must be positive, got {timestep_minutes}")

    point_count, instant_count = sunlit.shape
    longest = np.zeros(point_count, dtype=np.int64)
    if instant_count == 0:
        return np.zeros(point_count, dtype=np.float64)

    current = np.zeros(point_count, dtype=np.int64)
    for instant in range(instant_count):
        column = sunlit[:, instant]
        current = np.where(column, current + 1, 0)
        longest = np.maximum(longest, current)

    return np.asarray(np.maximum(longest - 1, 0) * timestep_minutes, dtype=np.float64)


@dataclass(frozen=True)
class SunlightResult:
    """Per-parent sunlight durations, with the settings that produced them.

    The settings travel with the numbers on purpose. A duration is meaningless
    without the weighting and timestep that generated it, and a result record
    that has been separated from its assumptions is how an optimistic figure
    ends up in a table nobody can reproduce.
    """

    parent_ids: tuple[str, ...]
    cumulative_minutes: FloatArray
    continuous_minutes: FloatArray
    timestep_minutes: float
    weighting: Weighting
    instant_count: int
    surface_offset_m: float

    @property
    def window_minutes(self) -> float:
        """The total the weighting can award, for sanity-checking a result."""
        return float(
            np.sum(instant_weights(self.instant_count, self.timestep_minutes, self.weighting))
        )

    def as_dict(self) -> dict[str, float]:
        return dict(zip(self.parent_ids, self.cumulative_minutes.tolist(), strict=True))


def area_weighted_mean(values: FloatArray, areas: FloatArray) -> float:
    """The mean of ``values``, each counted for the area its sample stands for.

    The plain mean when the areas carry no weight at all, which is a group of
    samples nobody measured rather than a figure of zero.
    """
    total = float(np.sum(areas))
    if total <= 0.0:
        return float(np.mean(values))
    return float(areas @ values) / total


def lit_share_per_instant(points: SamplePoints, sunlit: BoolArray) -> FloatArray:
    """Area-weighted sunlit share of each parent at each instant.

    Shape ``(n_parents, n_instants)``, rows in ``points.unique_parents`` order,
    every value between 0 and 1. This is what a per-instant drawing colours by:
    the aggregate minutes say whether an apartment complies, and say nothing
    about *when*, which is the whole subject of a nine-to-three series.

    Weighted by area rather than by sample count because the grids are not
    uniform between elements -- a 6 m slider and a 0.8 m highlight window in
    the same room carry very different weight, and counting samples would let
    the small one outvote the large one.
    """
    parents = points.unique_parents
    if not parents or sunlit.size == 0:
        return np.zeros(
            (len(parents), sunlit.shape[1] if sunlit.ndim == 2 else 0), dtype=np.float64
        )

    shares = np.zeros((len(parents), sunlit.shape[1]), dtype=np.float64)
    for row, parent in enumerate(parents):
        mask = points.mask_for(parent)
        areas = points.areas[mask]
        total = float(areas.sum())
        if total <= 0.0:
            continue
        shares[row] = (areas @ sunlit[mask].astype(np.float64)) / total
    # A share is a fraction of an element's area by construction, but the
    # division of a sum by itself lands a hair over 1.0 for a fully lit
    # element, and a caller comparing against a threshold should not have to
    # know that.
    return np.clip(shares, 0.0, 1.0)


def summarise_by_parent(
    points: SamplePoints,
    sunlit: BoolArray,
    timestep_minutes: float,
    *,
    weighting: Weighting = Weighting.TRAPEZOIDAL,
    reducer: str = "mean",
) -> SunlightResult:
    """Reduce per-sample durations to one figure per parent element.

    ``reducer`` is ``mean`` (the share of the element's area in sun, expressed
    as minutes) or ``min`` (the worst-lit sample). Which is appropriate is a
    ruleset question, so it is a parameter rather than a decision made here.
    """
    if reducer not in {"mean", "min"}:
        raise ValueError(f"reducer must be 'mean' or 'min', got {reducer!r}")

    weights = instant_weights(sunlit.shape[1], timestep_minutes, weighting)
    per_sample_cumulative = cumulative_minutes(sunlit, weights)
    per_sample_continuous = longest_continuous_minutes(sunlit, timestep_minutes)

    parents = points.unique_parents

    # The mean is weighted by the area each sample stands for, as
    # ``lit_share_per_instant`` is and for its reason: an element's samples
    # are not all the same size once it has more than one face or window.
    def reduce(values: FloatArray, mask: BoolArray) -> float:
        if reducer == "mean":
            return area_weighted_mean(values[mask], points.areas[mask])
        return float(np.min(values[mask]))

    masks = [points.mask_for(pid) for pid in parents]
    cumulative = np.array([reduce(per_sample_cumulative, mask) for mask in masks], dtype=np.float64)
    continuous = np.array([reduce(per_sample_continuous, mask) for mask in masks], dtype=np.float64)

    return SunlightResult(
        parent_ids=parents,
        cumulative_minutes=cumulative,
        continuous_minutes=continuous,
        timestep_minutes=timestep_minutes,
        weighting=weighting,
        instant_count=int(sunlit.shape[1]),
        surface_offset_m=points.surface_offset_m,
    )


# ---------------------------------------------------------------------------
# Area-weighted banding.
#
# The office's massing decks report sunlight as a histogram of surface area
# rather than a per-apartment verdict, because at massing stage there are no
# apartments -- no Zones, no windows, just a mass. The metric that drives the
# design loop is "what share of the facade gets more than two hours", and it is
# a share of *square metres*.
#
# Three details of the published band scheme are load-bearing:
#
# * ``0hr`` is held separate from ``0-2hrs``. A surface that receives nothing
#   is a different finding from one that receives forty minutes, and it maps
#   directly onto ADG criterion 3.
# * The ``>2hrs`` roll-up is inclusive of exactly two hours, because the
#   criterion reads "a minimum of 2 hours".
# * Bands are area-weighted, not sample-counted. The two agree only when every
#   sample stands for the same area, which is never true on a triangle soup.
# ---------------------------------------------------------------------------

#: Upper edges in minutes. The final band is everything above the last edge.
DEFAULT_BAND_EDGES_MINUTES: tuple[float, ...] = (60.0, 120.0, 180.0, 240.0, 300.0)

#: A duration at or below this counts as no direct sunlight at all.
ZERO_TOLERANCE_MINUTES = 1e-9


@dataclass(frozen=True)
class Band:
    """One row of the histogram."""

    label: str
    lower_minutes: float
    upper_minutes: float | None
    area_m2: float
    share: float


@dataclass(frozen=True)
class BandedResult:
    """An area-weighted sunlight histogram, with the roll-ups reported."""

    bands: tuple[Band, ...]
    total_area_m2: float
    threshold_minutes: float

    at_or_above_threshold_m2: float
    below_threshold_m2: float
    """Area receiving *some* sun but less than the threshold. Excludes zero."""
    zero_m2: float

    @property
    def at_or_above_threshold_share(self) -> float:
        return self.at_or_above_threshold_m2 / self.total_area_m2 if self.total_area_m2 else 0.0

    @property
    def below_threshold_share(self) -> float:
        return self.below_threshold_m2 / self.total_area_m2 if self.total_area_m2 else 0.0

    @property
    def zero_share(self) -> float:
        return self.zero_m2 / self.total_area_m2 if self.total_area_m2 else 0.0

    def summary(self) -> str:
        hours = self.threshold_minutes / 60.0
        return (
            f">{hours:g}hrs {self.at_or_above_threshold_m2:.2f} m2 "
            f"{self.at_or_above_threshold_share:.2%} | "
            f"0-{hours:g}hrs {self.below_threshold_m2:.2f} m2 "
            f"{self.below_threshold_share:.2%} | "
            f"0hr {self.zero_m2:.2f} m2 {self.zero_share:.2%}"
        )


def _band_label(lower: float, upper: float | None) -> str:
    if upper is None:
        return f">{lower / 60.0:g}hrs"
    low, high = lower / 60.0, upper / 60.0
    unit = "hr" if high <= 1.0 else "hrs"
    return f"{low:g}-{high:g}{unit}"


def band_by_area(
    points: SamplePoints,
    minutes: FloatArray,
    *,
    edges_minutes: Sequence[float] = DEFAULT_BAND_EDGES_MINUTES,
    threshold_minutes: float = 120.0,
    mask: BoolArray | None = None,
) -> BandedResult:
    """Bucket per-sample durations into area-weighted bands.

    ``minutes`` is parallel to ``points``. ``mask`` optionally restricts the
    analysis to a subset without disturbing the sample arrays.

    Bands are half-open ``[lower, upper)`` above an exact-zero band, so a
    surface receiving precisely the threshold falls in the first band above it
    and counts toward the roll-up -- "a minimum of 2 hours" means two hours
    passes.
    """
    if len(minutes) != len(points):
        raise ValueError(f"{len(minutes)} durations for {len(points)} samples")
    if any(b <= a for a, b in pairwise(edges_minutes)):
        raise ValueError(f"edges_minutes must be strictly increasing, got {list(edges_minutes)}")

    areas = points.areas if mask is None else points.areas[mask]
    values = np.asarray(minutes, dtype=np.float64)
    values = values if mask is None else values[mask]

    total = float(np.sum(areas))
    zero = values <= ZERO_TOLERANCE_MINUTES

    raw: list[Band] = [Band("0hr", 0.0, 0.0, float(np.sum(areas[zero])), 0.0)]
    lower = ZERO_TOLERANCE_MINUTES
    for edge in edges_minutes:
        inside = (
            (values > lower) & (values < edge)
            if lower == ZERO_TOLERANCE_MINUTES
            else ((values >= lower) & (values < edge))
        )
        raw.append(
            Band(
                _band_label(0.0 if lower == ZERO_TOLERANCE_MINUTES else lower, edge),
                lower,
                edge,
                float(np.sum(areas[inside])),
                0.0,
            )
        )
        lower = edge
    top = values >= lower
    raw.append(Band(_band_label(lower, None), lower, None, float(np.sum(areas[top])), 0.0))

    # Shares are filled in only now, once the total is known.
    bands = tuple(
        Band(
            b.label,
            b.lower_minutes,
            b.upper_minutes,
            b.area_m2,
            (b.area_m2 / total) if total else 0.0,
        )
        for b in raw
    )

    at_or_above = float(np.sum(areas[values >= threshold_minutes]))
    below = float(np.sum(areas[(values > ZERO_TOLERANCE_MINUTES) & (values < threshold_minutes)]))
    return BandedResult(
        bands=bands,
        total_area_m2=total,
        threshold_minutes=threshold_minutes,
        at_or_above_threshold_m2=at_or_above,
        below_threshold_m2=below,
        zero_m2=float(np.sum(areas[zero])),
    )
