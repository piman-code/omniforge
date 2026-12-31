"""The name model in a process of its own (started by name_model.py): notes in on stdin, places out on stdout.

    name_model_worker.py <folder>        <folder>/model (the pinned model files), <folder>/site (its libraries)

Protocol: one JSON line when ready; then per note a header line {"bytes": n}, n bytes of UTF-8, and one JSON
line back: {"spans": [[start, end], ...]} in bytes, or {"error": code}. No name, word or path is ever written.

The network is closed before this file runs (process.network_denied) and that is checked here again before
anything is loaded. onnxruntime carries a telemetry uploader (1DS): ORT_DISABLE_TELEMETRY=1, set before the
library is loaded, keeps the uploader, its events and its device identifier from being made at all.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time

os.environ['ORT_DISABLE_TELEMETRY'] = '1'      # must be set before onnxruntime is imported

# veil-pii-ko-lite (Apache-2.0). veil.py is code that is run, so it is pinned like the weights.
MODEL_FILES = {
    'config.json': 'edf420fb9cb569823a096ff58f9d65a11b6ff94470537527555fbcee754084d2',
    'model.int8.onnx': '35f8fd66a328b32b67b79f93a4c29d790dddaa8f094a165efc095ef5e312194d',
    'tokenizer.json': '6849f7236f75a1c86d5ce5ca28ef30ffeaa1addf5eb7ebf97302840e0f957e4a',
    'veil.py': '72e11e0970d99a804b1f87a1c4bb3c9efa283723352a214f8de52bbc0ffe0a9b',
}
PERSON = 'PERSON'
WINDOW = 510        # tokens between [CLS] and [SEP]
STRIDE = 128        # tokens two neighbouring windows share
PIECE_CHARS = 600   # text is cut at line ends into pieces of about this many characters


def network_closed():
    """True when this process may open no connection at all, not even to this Mac itself.

    Connecting a UDP socket sends nothing; a sandbox that denies the network answers with a permission error."""
    for family, address in ((socket.AF_INET, ('192.0.2.1', 9)), (socket.AF_INET6, ('2001:db8::1', 9)),
                            (socket.AF_INET, ('127.0.0.1', 9)), (socket.AF_INET6, ('::1', 9))):
        with socket.socket(family, socket.SOCK_DGRAM) as probe:
            try: probe.connect(address)
            except PermissionError: continue
            except OSError: pass
            return False
    return True


def verified(folder):
    for name, expected in MODEL_FILES.items():
        try:
            with open(folder / name, 'rb') as handle: actual = hashlib.file_digest(handle, 'sha256').hexdigest()
        except OSError: return False
        if actual != expected: return False
    return True


def pieces(text, size=PIECE_CHARS):
    """(offset, piece): whole lines, about `size` characters each."""
    begin = end = 0
    for line in text.splitlines(keepends=True):
        if end > begin and end - begin + len(line) > size:
            yield begin, text[begin:end]; begin = end
        end += len(line)
    if end > begin: yield begin, text[begin:end]


class Finder:
    """The model with its own decoder (veil.py); the `tokenizers` library stands in for its transformers tokenizer."""

    def __init__(self, folder, threads):
        global np
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        ort.disable_telemetry_events()
        self.tokenizer = Tokenizer.from_file(str(folder / 'tokenizer.json'))
        self.tokenizer.no_truncation(); self.tokenizer.no_padding()
        self.cls, self.sep = self.tokenizer.token_to_id('[CLS]'), self.tokenizer.token_to_id('[SEP]')
        self.labels = {int(k): v for k, v in json.loads((folder / 'config.json').read_text('utf-8'))['id2label'].items()}
        options = ort.SessionOptions(); options.intra_op_num_threads = threads; options.log_severity_level = 3
        self.session = ort.InferenceSession(str(folder / 'model.int8.onnx'), options, providers=['CPUExecutionProvider'])
        self.inputs = [i.name for i in self.session.get_inputs()]
        spec = importlib.util.spec_from_file_location('veil_decoder', str(folder / 'veil.py'))
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        self.decoder = module.Veil.__new__(module.Veil)     # its __init__ needs transformers; only the decoding is used
        self.decoder.id2label = self.labels
        self.decoder.T, self.decoder.s0, self.decoder.e0 = self.decoder._transition()

    def _windows(self, text):
        """(ids, offsets, first token kept, last token kept) for each token window of one piece of text."""
        encoded = self.tokenizer.encode(text, add_special_tokens=False)
        ids, offsets = encoded.ids, encoded.offsets
        start = 0
        while ids:
            end = min(start + WINDOW, len(ids))
            yield (ids[start:end], offsets[start:end], 0 if start == 0 else STRIDE // 2,
                   end - start if end == len(ids) else end - start - STRIDE // 2)
            if end == len(ids): return
            start = end - STRIDE

    def _scores(self, ids):
        row = np.asarray([[self.cls, *ids, self.sep]], np.int64)
        feeds = {'input_ids': row, 'attention_mask': np.ones_like(row), 'token_type_ids': np.zeros_like(row)}
        logits = self.session.run(None, {k: v for k, v in feeds.items() if k in self.inputs})[0][0][1:-1].astype(np.float32)
        top = logits.max(-1, keepdims=True)
        return logits - top - np.log(np.exp(logits - top).sum(-1, keepdims=True))

    def people(self, text):
        """[(start, end)] of every person's name, in characters."""
        found = []
        for base, piece in pieces(text):
            spans = []
            for number, (ids, offsets, first, last) in enumerate(self._windows(piece)):
                scores = self._scores(ids); path = self.decoder._decode(scores)
                chances = np.exp(scores[np.arange(len(path)), path])
                tags = [self.labels[i] if first <= k < last else 'O' for k, i in enumerate(path)]
                spans.extend(self.decoder._spans(tags, offsets, chances, number))
            found.extend((base + s['start'], base + s['end']) for s in self.decoder._post(spans, piece) if s['label'] == PERSON)
        return sorted(set(found))


def in_bytes(text, spans):
    """Character spans as byte spans of the same text in UTF-8."""
    out, at, size = [], 0, 0
    for a, b in spans:          # sorted by start
        size += len(text[at:a].encode()); at = a
        out.append([size, size + len(text[a:b].encode())])
    return out


def _stop_with_the_app(parent):
    """A note may take minutes: end with the app even in the middle of one."""
    while os.getppid() == parent: time.sleep(1)
    os._exit(1)


def main(argv):
    out = os.fdopen(os.dup(1), 'w', encoding='ascii'); os.dup2(2, 1)    # nothing a library prints reaches the protocol
    def say(value): out.write(json.dumps(value) + '\n'); out.flush()
    folder = Path(argv[1]); threads = max(1, min(4, (os.cpu_count() or 2) // 2))
    threading.Thread(target=_stop_with_the_app, args=(os.getppid(),), daemon=True).start()
    if not network_closed(): say({'error': 'NETWORK_OPEN'}); return 1
    if not verified(folder / 'model'): say({'error': 'FILES_CHANGED'}); return 1
    try:
        sys.path.insert(0, str(folder / 'site')); finder = Finder(folder / 'model', threads)
    except Exception: say({'error': 'LOAD_FAILED'}); return 1
    say({'ready': True})
    source = sys.stdin.buffer
    while True:
        header = source.readline(100)
        if not header: return 0
        data = source.read(json.loads(header)['bytes'])
        try: text = data.decode('utf-8'); say({'spans': in_bytes(text, finder.people(text))})
        except Exception: say({'error': 'NOTE_FAILED'})


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
