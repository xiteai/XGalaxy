"""Reader for Austin's MOJO binary stream (written for XGalaxy, Apache-2.0).

The stream is "MOJ" + a version byte, then events, each one byte id and its fields. Numbers are variable-length:
the first byte holds a continue bit (0x80), a sign bit (0x40) and 6 value bits; each following byte adds 7 bits.
Strings are NUL-terminated UTF-8 and are usually sent once, then referred to by key.
A sample is a STACK event, its frames, an optional IDLE marker, then its metrics."""

METADATA, STACK, FRAME, FRAME_INVALID, FRAME_REF, FRAME_KERNEL, GC, IDLE, TIME, MEMORY, STRING, STRING_REF = range(1, 13)
SAME_STACK = 13  # version 4: this thread's stack is unchanged since its last sample


class MojoError(Exception):
    pass


class _Stream:
    def __init__(self, f):
        self.f, self.buf, self.pos = f, b"", 0

    def _fill(self, n):
        while len(self.buf) - self.pos < n:
            chunk = self.f.read1(65536) if hasattr(self.f, "read1") else self.f.read(65536)
            if not chunk:
                raise EOFError
            self.buf = self.buf[self.pos:] + chunk
            self.pos = 0

    def byte(self):
        self._fill(1)
        b = self.buf[self.pos]
        self.pos += 1
        return b

    def int(self):
        b = self.byte()
        neg, n, shift = b & 0x40, b & 0x3F, 6
        while b & 0x80:
            b = self.byte()
            n |= (b & 0x7F) << shift
            shift += 7
        return -n if neg else n

    def str(self):
        while True:
            end = self.buf.find(b"\0", self.pos)
            if end >= 0:
                s = self.buf[self.pos:end].decode("utf-8", "replace")
                self.pos = end + 1
                return s
            self._fill(len(self.buf) - self.pos + 1)


def samples(f):
    """Yields (pid, thread, idle, frames) per sample; frames outermost -> innermost as (filename, function, line)."""
    s = _Stream(f)
    if s.f.read(3) != b"MOJ":
        raise MojoError("not a MOJO stream")
    version = s.byte()
    strings, frames, meta, last = {}, {}, {}, {}  # last: (pid, thread) -> its previous frames
    metrics_per_sample = 1
    cur = None  # [pid, thread, idle, frames, metrics seen]

    def finish():
        nonlocal cur
        if cur:
            last[(cur[0], cur[1])] = cur[3]
            out, cur = (cur[0], cur[1], cur[2], cur[3]), None
            return out
        return None

    try:
        while True:
            ev = s.byte()
            if ev == METADATA:
                k, v = s.str(), s.str()
                meta[k] = v
                if k == "mode":
                    metrics_per_sample = 2 if v == "full" else 1
            elif ev == STACK:
                done = finish()
                if done:
                    yield done
                pid = s.int()
                if version >= 3:
                    s.int()  # interpreter id
                cur = [pid, s.str(), False, [], 0]
            elif ev == FRAME:
                key, fn, scope, line = s.int(), s.int(), s.int(), s.int()
                if version >= 2:
                    s.int(); s.int(); s.int()  # line end, column, column end
                frames[key] = (strings.get(fn, "?"), strings.get(scope, "?"), line)
            elif ev == FRAME_REF:
                fr = frames.get(s.int())
                if cur is not None and fr:
                    cur[3].append(fr)
            elif ev == SAME_STACK:
                if cur is not None:
                    cur[3] = list(last.get((cur[0], cur[1]), ()))
            elif ev == FRAME_INVALID:
                pass
            elif ev == FRAME_KERNEL:
                s.str()
            elif ev == GC:
                pass
            elif ev == IDLE:
                if cur is not None:
                    cur[2] = True
            elif ev in (TIME, MEMORY):
                s.int()
                if cur is not None:
                    cur[4] += 1
                    if cur[4] >= metrics_per_sample:
                        yield finish()
            elif ev == STRING:
                k = s.int()
                strings[k] = s.str()
            elif ev == STRING_REF:
                s.int()
            else:
                raise MojoError(f"unknown event {ev}")
    except EOFError:
        done = finish()
        if done:
            yield done
