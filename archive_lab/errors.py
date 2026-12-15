"""Closed error vocabulary: every handled failure maps to one code, one stable detail code and one exit status."""

TABLE = {
    "INPUT_SCHEMA": ("INVALID_INPUT", 2),
    "INPUT_LIMIT": ("BOUND_EXCEEDED", 2),
    "INPUT_PATH": ("UNSAFE_PATH", 2),
    "SNAPSHOT_CHANGED": ("DRIFT", 3),
    "BUSY": ("LOCK_HELD", 3),
    "BUNDLE_INTEGRITY": ("INVALID_BUNDLE", 3),
    "TARGET_EXISTS": ("NAME_OCCUPIED", 3),
    "IO_ERROR": ("IO_FAILED", 3),
    "NOT_FOUND": ("SELECTOR_ABSENT", 4),
}


class LabError(Exception):
    """A handled failure. Carries only a code from TABLE, never a path or input content."""

    def __init__(self, code):
        if code not in TABLE:
            raise ValueError(code)
        super().__init__(code)
        self.code = code

    @property
    def exit_status(self):
        return TABLE[self.code][1]

    def payload(self):
        return {"error": {"code": self.code, "detail_code": TABLE[self.code][0]}}
