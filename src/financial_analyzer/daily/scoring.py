"""Fusion du score professionnel (multi-facteurs) et du signal multi-sources."""

from __future__ import annotations

from typing import Dict, Iterable, Mapping

#: Part du signal fusionné (SignalFusionEngine) dans le score composite final.
#: 1.0 : seul le signal fusionné (momentum 12-1, validé) décide. Le « score
#: professionnel » (~300 facteurs) n'a pas été validé ; il reste calculé et
#: exporté pour information mais ne pèse plus (voir docs/research/VALIDATION_2026-12.md).
FUSED_SHARE = 1.0


def merge_fused_score(
    signal_data: Dict,
    fused_row: Mapping,
    sources: Iterable[str],
    fused_share: float = FUSED_SHARE,
) -> Dict:
    """Ajoute le signal fusionné à ``signal_data`` et recalcule le composite.

    composite = fused_share * fused + (1 - fused_share) * professional.
    Les sous-scores des sources présentes sont copiés (``<source>_score`` /
    ``<source>_confidence``). Modifie et renvoie ``signal_data``.
    """
    fused = float(fused_row["composite_score"])
    signal_data["fused_score"] = fused
    signal_data["fused_confidence"] = float(fused_row["confidence"])
    for source in sources:
        for suffix in ("_score", "_confidence"):
            key = f"{source}{suffix}"
            if key in fused_row:
                signal_data[key] = fused_row[key]
    original = float(signal_data.get("composite_score", 0.5))
    signal_data["composite_score"] = fused_share * fused + (1 - fused_share) * original
    return signal_data
