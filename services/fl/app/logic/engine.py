"""Data-driven Mamdani fuzzy inference engine for software defect risk assessment.

Fuses three inputs into a risk score (0-100) and risk level using membership
functions derived at assessment time from the project's own data distribution
via the Five Number Summary method (Hasan & Sobhan, 2020).

Inputs (all in [0, 1], scaled to [0, 100] internally):
  - defect_probability  — ensemble-averaged ML defect score
  - severity_score      — SCA weighted severity mean
  - security_score      — SCA security-issue fraction

Five states per variable (VeryLow / Low / Medium / High / VeryHigh) yield
125 expert-weighted Mamdani rules.  Outlier detection is a natural by-product:
values with full membership in the VeryLow / VeryHigh states are extreme
outliers; partial membership indicates mild outliers (Hasan & Sobhan, 2020,
Section 4).
"""

from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np
import skfuzzy as fuzz
from skfuzzy import control as ctrl

logger = logging.getLogger("fl.engine")

# ------------------------------------------------------------------
# Constants
# ------------------------------------------------------------------

_STATES: tuple[str, ...] = ("very_low", "low", "medium", "high", "very_high")

# Risk level thresholds applied to the crisp defuzzified output (0-100).
# Format: (upper_bound_exclusive, label, confidence)
_THRESHOLDS: tuple[tuple[float, str, float], ...] = (
    (20.0, "VERY_LOW", 0.90),
    (40.0, "LOW", 0.85),
    (60.0, "MEDIUM", 0.80),
    (80.0, "HIGH", 0.85),
)


class FuzzyRiskEngine:
    """Per-request Mamdani fuzzy inference system.

    Membership functions are built from the Five Number Summary of the
    submitted file data (adaptive mode) when enough samples are present,
    or from fixed expert-chosen breakpoints (fallback mode) otherwise.

    Parameters
    ----------
    file_values:
        List of ``(defect_probability, severity_score, security_score)``
        tuples — all values in ``[0, 1]``.
    min_samples:
        Minimum file count required to activate adaptive mode.
        Defaults to ``FuzzyRiskEngine.MIN_SAMPLES`` (4).
    """

    MIN_SAMPLES: int = 4

    def __init__(
        self,
        file_values: list[tuple[float, float, float]],
        min_samples: int | None = None,
    ) -> None:
        threshold = min_samples if min_samples is not None else self.MIN_SAMPLES

        # Scale inputs to [0, 100]
        dp_vals = [v[0] * 100.0 for v in file_values]
        sv_vals = [v[1] * 100.0 for v in file_values]
        sc_vals = [v[2] * 100.0 for v in file_values]

        use_adaptive = len(file_values) >= threshold

        self._dp_stats = _five_number_stats(dp_vals) if use_adaptive else None
        self._sv_stats = _five_number_stats(sv_vals) if use_adaptive else None
        self._sc_stats = _five_number_stats(sc_vals) if use_adaptive else None

        # Adaptive only when at least one variable has a non-degenerate distribution
        self.is_adaptive: bool = use_adaptive and any(
            s is not None for s in (self._dp_stats, self._sv_stats, self._sc_stats)
        )

        self._build_system()

        logger.info(
            "Fuzzy engine ready — %s MFs, %d input file(s).",
            "data-driven" if self.is_adaptive else "fixed fallback",
            len(file_values),
        )

    # ------------------------------------------------------------------ #
    #  System construction                                                #
    # ------------------------------------------------------------------ #

    def _build_system(self) -> None:
        universe = np.arange(0, 101, 1)

        self.defect_prob = ctrl.Antecedent(universe, "defect_prob")
        self.severity = ctrl.Antecedent(universe, "severity")
        self.security = ctrl.Antecedent(universe, "security")
        self.risk = ctrl.Consequent(universe, "risk")

        _assign_input_mfs(self.defect_prob, self._dp_stats)
        _assign_input_mfs(self.severity, self._sv_stats)
        _assign_input_mfs(self.security, self._sc_stats)
        _assign_output_mfs(self.risk)

        rules = self._define_rules()
        self._ctrl = ctrl.ControlSystem(rules)
        self._sim = ctrl.ControlSystemSimulation(self._ctrl)

        logger.debug("Built %d Mamdani rules.", len(rules))

    def _define_rules(self) -> list[ctrl.Rule]:
        """Generate all 125 Mamdani rules.

        Output state index = round((d*5 + sc*3 + s*2) / 10), clamped to [0, 4].

        Rationale for weights:
        - defect_prob (5): primary driver — likelihood of actual bugs.
        - security    (3): amplifier — security issues elevate risk sharply.
        - severity    (2): modifier  — secondary contextual factor.
        """
        d, s, sc, r = self.defect_prob, self.severity, self.security, self.risk
        rules: list[ctrl.Rule] = []

        for di, d_st in enumerate(_STATES):
            for si, s_st in enumerate(_STATES):
                for sci, sc_st in enumerate(_STATES):
                    raw = (di * 5 + sci * 3 + si * 2) / 10
                    out_idx = min(4, max(0, _round_half_up(raw)))
                    rules.append(
                        ctrl.Rule(d[d_st] & s[s_st] & sc[sc_st], r[_STATES[out_idx]])
                    )

        return rules

    # ------------------------------------------------------------------ #
    #  Public API                                                         #
    # ------------------------------------------------------------------ #

    def assess_file(
        self,
        defect_probability: float,
        severity_score: float,
        security_score: float,
    ) -> dict[str, Any]:
        """Run fuzzy inference for a single file.

        All inputs are expected in ``[0, 1]`` and scaled to ``[0, 100]``
        internally.

        Returns a dict with keys: ``risk_score``, ``risk_level``,
        ``confidence``, ``memberships``, ``outlier_info``.
        """
        dp = min(defect_probability * 100.0, 100.0)
        sv = min(severity_score * 100.0, 100.0)
        sc = min(security_score * 100.0, 100.0)

        self._sim.input["defect_prob"] = dp
        self._sim.input["severity"] = sv
        self._sim.input["security"] = sc

        try:
            self._sim.compute()
            risk_value = float(self._sim.output["risk"])
        except Exception:
            # Weighted fallback when no rule fires (e.g. edge inputs)
            risk_value = 0.5 * dp + 0.3 * sc + 0.2 * sv
            logger.warning(
                "Fuzzy computation failed for inputs (%.2f, %.2f, %.2f); using fallback.",
                dp, sv, sc,
            )

        risk_level, confidence = _classify(risk_value)
        memberships = self._get_memberships(dp, sv, sc)
        outlier_info = _check_outliers(memberships)

        return {
            "risk_score": round(risk_value, 2),
            "risk_level": risk_level,
            "confidence": confidence,
            "memberships": memberships,
            "outlier_info": outlier_info,
        }

    def assess_project(
        self,
        file_results: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Aggregate per-file results into a project-level summary."""
        total = len(file_results)
        if total == 0:
            return {
                "overall_risk_level": "VERY_LOW",
                "overall_risk_score": 0.0,
                "very_high_risk_count": 0,
                "high_risk_count": 0,
                "medium_risk_count": 0,
                "low_risk_count": 0,
                "very_low_risk_count": 0,
                "outlier_count": 0,
                "total_files": 0,
                "is_adaptive": self.is_adaptive,
            }

        overall_score = sum(r["risk_score"] for r in file_results) / total
        overall_level, _ = _classify(overall_score)

        counts: dict[str, int] = {st.upper(): 0 for st in _STATES}
        for r in file_results:
            level = r.get("risk_level", "VERY_LOW")
            counts[level] = counts.get(level, 0) + 1

        outlier_count = sum(
            1 for r in file_results
            if r.get("outlier_info", {}).get("is_outlier", False)
        )

        return {
            "overall_risk_level": overall_level,
            "overall_risk_score": round(overall_score, 2),
            "very_high_risk_count": counts.get("VERY_HIGH", 0),
            "high_risk_count": counts.get("HIGH", 0),
            "medium_risk_count": counts.get("MEDIUM", 0),
            "low_risk_count": counts.get("LOW", 0),
            "very_low_risk_count": counts.get("VERY_LOW", 0),
            "outlier_count": outlier_count,
            "total_files": total,
            "is_adaptive": self.is_adaptive,
        }

    # ------------------------------------------------------------------ #
    #  Internals                                                          #
    # ------------------------------------------------------------------ #

    def _get_memberships(
        self, dp: float, sv: float, sc: float
    ) -> dict[str, dict[str, float]]:
        result: dict[str, dict[str, float]] = {}
        for var, val in [
            (self.defect_prob, dp),
            (self.severity, sv),
            (self.security, sc),
        ]:
            result[var.label] = {
                term: round(
                    float(fuzz.interp_membership(var.universe, var[term].mf, val)), 4
                )
                for term in _STATES
            }
        return result


# ------------------------------------------------------------------
# Module-level helpers
# ------------------------------------------------------------------

def _round_half_up(x: float) -> int:
    """Round to nearest integer, with ties going up (unlike Python's banker's rounding)."""
    return math.floor(x + 0.5)


def _five_number_stats(values: list[float]) -> dict[str, float] | None:
    """Compute the six fence points from the Five Number Summary.

    Returns ``None`` when the IQR is effectively zero (degenerate
    distribution — all files have the same score for this variable).
    """
    arr = np.array(values, dtype=float)
    q1 = float(np.percentile(arr, 25))
    q3 = float(np.percentile(arr, 75))
    iqr = q3 - q1

    if iqr < 1e-6:
        return None

    return {
        "q1": q1,
        "q3": q3,
        "iqr": iqr,
        "lower_inner": q1 - 1.5 * iqr,
        "upper_inner": q3 + 1.5 * iqr,
        "lower_outer": q1 - 3.0 * iqr,
        "upper_outer": q3 + 3.0 * iqr,
    }


def _assign_input_mfs(
    variable: ctrl.Antecedent,
    stats: dict[str, float] | None,
) -> None:
    """Assign five-state membership functions to an input variable.

    Uses data-driven breakpoints derived from *stats* when available;
    falls back to fixed expert-chosen breakpoints otherwise.

    Membership function shapes follow the paper directly:
      - VeryLow  : semi-trapezoidal (left shoulder)
      - Low      : triangular
      - Medium   : trapezoidal (flat top between Q1 and Q3)
      - High     : triangular
      - VeryHigh : semi-trapezoidal (right shoulder)
    """
    u = variable.universe

    if stats is None:
        variable["very_low"] = fuzz.trapmf(u, [0, 0, 10, 25])
        variable["low"] = fuzz.trimf(u, [10, 25, 45])
        variable["medium"] = fuzz.trapmf(u, [30, 45, 55, 70])
        variable["high"] = fuzz.trimf(u, [55, 75, 90])
        variable["very_high"] = fuzz.trapmf(u, [75, 90, 100, 100])
        return

    # Raw fence points (may lie outside [0, 100])
    raw = [
        stats["lower_outer"],   # 0 — lo
        stats["lower_inner"],   # 1 — li
        stats["q1"],            # 2 — q1
        stats["q3"],            # 3 — q3
        stats["upper_inner"],   # 4 — ui
        stats["upper_outer"],   # 5 — uo
    ]

    # Clamp to [0, 100] while preserving strict ascending order.
    # Reserve eps headroom from the right for each remaining point.
    eps = 0.5
    pts: list[float] = []
    prev = 0.0 - eps
    n = len(raw)
    for i, p in enumerate(raw):
        max_allowed = 100.0 - eps * (n - 1 - i)
        val = max(prev + eps, min(float(p), max_allowed))
        pts.append(val)
        prev = val

    lo, li, q1, q3, ui, uo = pts

    variable["very_low"] = fuzz.trapmf(u, [0, 0, lo, li])
    variable["low"] = fuzz.trimf(u, [lo, li, q1])
    variable["medium"] = fuzz.trapmf(u, [li, q1, q3, ui])
    variable["high"] = fuzz.trimf(u, [q3, ui, uo])
    variable["very_high"] = fuzz.trapmf(u, [ui, uo, 100, 100])


def _assign_output_mfs(risk: ctrl.Consequent) -> None:
    """Fixed five-state membership functions for the risk output variable."""
    u = risk.universe
    risk["very_low"] = fuzz.trapmf(u, [0, 0, 10, 25])
    risk["low"] = fuzz.trimf(u, [10, 25, 45])
    risk["medium"] = fuzz.trapmf(u, [30, 45, 55, 70])
    risk["high"] = fuzz.trimf(u, [55, 75, 90])
    risk["very_high"] = fuzz.trapmf(u, [75, 90, 100, 100])


def _classify(risk_value: float) -> tuple[str, float]:
    """Map a crisp risk score (0-100) to a level label and confidence."""
    for upper, level, confidence in _THRESHOLDS:
        if risk_value < upper:
            return level, confidence
    return "VERY_HIGH", 0.90


def _check_outliers(memberships: dict[str, dict[str, float]]) -> dict[str, Any]:
    """Detect outlier files from VeryLow / VeryHigh membership degrees.

    Per Hasan & Sobhan (2020), Section 4:
      - Full membership (≈ 1.0) in VeryLow or VeryHigh → extreme outlier.
      - Partial membership (> 0)                        → mild outlier.
    """
    details: dict[str, dict[str, str]] = {}

    for var_name, mf_vals in memberships.items():
        vl = mf_vals.get("very_low", 0.0)
        vh = mf_vals.get("very_high", 0.0)

        if vl >= 1.0 - 1e-6:
            details[var_name] = {"outlier_type": "extreme", "outlier_direction": "low"}
        elif vl > 1e-6:
            details[var_name] = {"outlier_type": "mild", "outlier_direction": "low"}
        elif vh >= 1.0 - 1e-6:
            details[var_name] = {"outlier_type": "extreme", "outlier_direction": "high"}
        elif vh > 1e-6:
            details[var_name] = {"outlier_type": "mild", "outlier_direction": "high"}

    is_outlier = bool(details)
    outlier_type: str | None = None
    outlier_direction: str | None = None

    for d in details.values():
        if d["outlier_type"] == "extreme":
            outlier_type = "extreme"
            outlier_direction = d["outlier_direction"]
            break
        if outlier_type is None:
            outlier_type = "mild"
            outlier_direction = d["outlier_direction"]

    return {
        "is_outlier": is_outlier,
        "outlier_type": outlier_type,
        "outlier_direction": outlier_direction,
        "details": details,
    }
