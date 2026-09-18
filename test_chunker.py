import re


class SentenceBuffer:
    FIRST_BREAK = r"[,.!?;:]\s"
    SECOND_BREAK = r"[.!?]\s"

    def __init__(self):
        self.buf = ""
        self.is_first = True


    def push(self, delta):
        self.buf += delta
        chunks = []

        while True:
            pattern = self.FIRST_BREAK if self.is_first else self.SECOND_BREAK
            match = re.search(pattern, self.buf)
            if not match:
                break
            cut = match.end()
            chunk = self.buf[:cut]
            self.buf = self.buf[cut:]
            chunks.append(chunk)
            self.is_first = False

        return chunks

    def flush(self):
        rest = self.buf
        self.buf = ""
        self.is_first = True
        if rest:
            return [rest]
        else:
            return []

        



buf = SentenceBuffer()
print(buf.push("Sure Sir"))
print(buf.push(", I can help"))
print(buf.push(" with that."))
print(buf.push(" What do"))
print(buf.push(" you need?"))
print(buf.push(" Yes. No. Maybe"))
print(buf.flush())
