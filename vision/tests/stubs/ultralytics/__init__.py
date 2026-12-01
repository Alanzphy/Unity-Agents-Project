"""Minimal stand-in for ``ultralytics`` so vision tests run without installing it.

Only used when this folder is on ``PYTHONPATH`` (CI). Tests replace ``YOLO`` with a fake, so
this class only has to exist; using it for real is an error.
"""


class YOLO:
    def __init__(self, *args: object, **kwargs: object) -> None:
        raise RuntimeError("ultralytics stub: install requirements.txt to load a real model")
