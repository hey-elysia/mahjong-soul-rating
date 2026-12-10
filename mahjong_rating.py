"""Compatibility entry point for `python mahjong_rating.py`."""

if __name__ == "__main__":
    import runpy
    import sys
    from pathlib import Path

    app = Path(__file__).resolve().parent / "app"
    sys.path.insert(0, str(app))
    runpy.run_path(str(app / "mahjong_rating.py"), run_name="__main__")
