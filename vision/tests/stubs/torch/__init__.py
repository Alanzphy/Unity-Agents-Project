"""Minimal stand-in for ``torch`` so vision tests run without installing PyTorch.

Only used when this folder is on ``PYTHONPATH`` (CI). Tests already fake the YOLO model, so the
detector only needs ``torch.cuda.is_available()`` at import time.
"""


class cuda:  # noqa: N801 - mirrors the torch.cuda module name
    @staticmethod
    def is_available() -> bool:
        return False
