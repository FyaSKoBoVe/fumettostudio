"""Effetti "disegno" (vedi ``engine.py``)."""

try:
    from .engine import (
        EFFECTS,
        EffectDef,
        PreviewCache,
        apply_effect,
        list_effects,
        register_effect,
    )
except Exception as e:
    import warnings
    warnings.warn(f"Failed to import effects engine: {e}")

    # Minimal stub implementations allowing the rest of the codebase to import.
    EFFECTS = {}

    class EffectDef:  # pragma: no cover
        """Placeholder for effect definition when the engine is unavailable."""
        pass

    class PreviewCache:  # pragma: no cover
        """Placeholder cache implementation."""
        def __init__(self, *args, **kwargs):
            pass

    def apply_effect(img, params, image_id="", use_cache=True):  # pragma: no cover
        """Fallback that informs the caller that OpenCV is required.

        The real implementation lives in ``effects.engine``.
        """
        raise ImportError("OpenCV (cv2) is required for effect processing")

    def list_effects():  # pragma: no cover
        """Return an empty list when the engine cannot be imported."""
        return []

    def register_effect(effect):  # pragma: no cover
        """No‑op stub used when the engine is unavailable."""
        pass
