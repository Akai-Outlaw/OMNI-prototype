import re



class SentenceBuffer:
    def __init__(self):
        self.buf = ""
        self.is_first = True