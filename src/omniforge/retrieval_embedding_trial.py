"""Explicit, bounded text-only embedding experiment. Never used by conversion.

The optional dependencies are imported only when the approved local experiment
is invoked. No model name resolution, remote code, downloads or answer generation.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import resource
import re
import sys
import time

from . import retrieval_trial as trial

MODEL_ID = 'google/embeddinggemma-2'
REVISION = '914f7f89142e33e77833254d9c9b90c3cef7303b'
WEIGHT_SHA = '197a32965d4b1105faf060417baa899e193fb73cd401f42ec9295234d5553d79'
VERSION = 'embedding-text-trial-v2'
MODEL_FILES = {'1_Pooling/config.json': '8759bdf7c77efc7df7723f64856a593c8943b71ee38baf2a88771fbaf78438f9', '2_Normalize/config.json': 'cdb09dfca347a56aa2d691744e38d5ad3c7cbc2834e7181272b9a15328b82524', 'README.md': 'b677a0ee2818c36f091b65fd3d9b4baea9f04d53b02b49cae916c74bf9682037', 'config.json': 'b8f1e9931b57fbc054acdb445c41765d55b0074c58d145fa82839941ad1b5bb3', 'model.safetensors': '197a32965d4b1105faf060417baa899e193fb73cd401f42ec9295234d5553d79', 'tokenizer.json': '4d777ef5bdc1aa36227abdfb77c3e49e7b9c892d16e1b6bda41c393504828be4', 'tokenizer.model': 'e594c8a90eb08d8bda498ff4747977dc827ae0c3c56b5c0d41a605a22d02ef03', 'tokenizer_config.json': '17bd5d6e9364ca49a534e1502076593317c298d4a663623091ed45388f004874'}
DIMENSION = 768
MAX_TOKENS = 1024
MAX_DOCUMENTS = 85
MAX_QUERIES = 48
MAX_RSS = 4 * 1024**3
MAX_BYTES = 16 * 1024**2


def validate_vector(vector):
    import math
    if (not isinstance(vector, list) or len(vector) != DIMENSION or
            any(type(x) not in (float, int) or not math.isfinite(x) for x in vector)):
        raise ValueError('EMBEDDING_VECTOR_INVALID')
    if abs(sum(x*x for x in vector)-1) > .001:
        raise ValueError('EMBEDDING_NORMALIZATION_INVALID')
    return vector


def namespace(documents):
    if not isinstance(documents, list) or not 1 <= len(documents) <= MAX_DOCUMENTS:
        raise ValueError('EMBEDDING_DOCUMENT_LIMIT')
    ids = set()
    bindings = []
    for d in documents:
        if not isinstance(d,dict):raise ValueError('EMBEDDING_DOCUMENT_ID')
        identifier = d.get('document_id')
        if not isinstance(identifier,str) or not re.fullmatch(r'(?:[a-f0-9]{32}|(?:DOC|PDF)[0-9]{3,6})',identifier) or identifier in ids:
            raise ValueError('EMBEDDING_DOCUMENT_ID')
        ids.add(identifier)
        body, title = d['body'], d['title']
        if not isinstance(body, str) or not isinstance(title, str) or len(body.encode()) > 1024*1024 or len(title.encode()) > 65536:
            raise ValueError('EMBEDDING_BODY_LIMIT')
        binding={'document_id': identifier, 'title_sha256': trial.sha(title.encode()),
                 'display_sha256': trial.sha(body.encode())}
        if 'source_binding' in d:
            source=d['source_binding']
            if (not isinstance(source,dict) or set(source)!={'result_sha256','attempt_id','scope_sha256'} or
                any(not isinstance(source.get(k),str) or not re.fullmatch(r'[a-f0-9]{64}',source[k])
                    for k in ('result_sha256','scope_sha256')) or
                type(source.get('attempt_id')) is not int or source['attempt_id']<1):
                raise ValueError('EMBEDDING_SOURCE_BINDING')
            binding['source_binding']=dict(source)
        bindings.append(binding)
    return {'index_version': VERSION, 'model_id': MODEL_ID, 'revision': REVISION,
            'weight_sha256': WEIGHT_SHA, 'dimension': DIMENSION, 'dtype': 'float32',
            'device': 'cpu', 'pooling': 'masked_mean_include_prompt', 'normalization': 'l2',
            'prefix_version': 'model-card-search-v1', 'chunker': 'whole-display-no-truncation-v1',
            'bindings': bindings, 'model_files':dict(MODEL_FILES),
            'transformers_version':'5.19.0',
            'encoder_sha256':trial.sha(Path(__file__).read_bytes())}


class Encoder:
    def __init__(self, model_path, *, seconds=1200):
        if type(seconds) not in (int, float) or not 0 < seconds <= 1200:
            raise ValueError('EMBEDDING_TIME_LIMIT')
        self.started = time.monotonic()
        self.deadline = self.started + seconds
        self.calls = 0
        self.tokens = 0
        root = Path(model_path)
        if any(p.is_symlink() for p in (root, *root.parents)):
            raise ValueError('EMBEDDING_UNSAFE_MODEL_PATH')
        for name,expected in MODEL_FILES.items():
            path=trial._file(root,name)
            maximum=2*1024**3 if name=='model.safetensors' else 64*1024**2
            if path.stat().st_size>maximum:
                raise ValueError('EMBEDDING_MODEL_FILE_LIMIT')
            digest=hashlib.sha256()
            with path.open('rb') as f:
                for block in iter(lambda:f.read(1024*1024),b''):
                    digest.update(block)
                    self.check()
            if digest.hexdigest()!=expected:
                raise ValueError('EMBEDDING_MODEL_FILES_CHANGED')
        import torch
        import transformers
        if transformers.__version__!='5.19.0':
            raise ValueError('EMBEDDING_RUNTIME_CHANGED')
        from transformers import AutoConfig, AutoModel, AutoTokenizer
        torch.set_num_threads(2)  # This process only. No shared daemon/settings.
        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(root, local_files_only=True, trust_remote_code=False)
        config = AutoConfig.from_pretrained(root, local_files_only=True, trust_remote_code=False,
                                            vision_config=None, audio_config=None)
        self.model = AutoModel.from_pretrained(root, config=config, local_files_only=True,
                                               trust_remote_code=False, dtype=torch.float32).eval()
        self.check()
        self.load_seconds = time.monotonic()-self.started

    def check(self):
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform != 'darwin':
            rss *= 1024
        if rss > MAX_RSS:
            raise ValueError('EMBEDDING_RSS_LIMIT')
        if time.monotonic() >= self.deadline:
            raise ValueError('EMBEDDING_TIMEOUT')
        return rss

    def encode(self, *, query=None, body=None, title=None):
        self.check()
        if (query is None) == (body is None):
            raise ValueError('EMBEDDING_INPUT_KIND')
        if self.calls >= MAX_DOCUMENTS + MAX_QUERIES:
            raise ValueError('EMBEDDING_CALL_LIMIT')
        text = ('task: search result | query: '+query if query is not None
                else 'title: '+title+' | text: '+body)
        if len(text.encode()) > 1024*1024:
            raise ValueError('EMBEDDING_BODY_LIMIT')
        tokens = self.tokenizer(text, return_tensors='pt', truncation=False)
        count = tokens['input_ids'].shape[1]
        if count > MAX_TOKENS:
            raise ValueError('EMBEDDING_TOKEN_LIMIT')
        self.calls += 1
        self.tokens += count
        with self.torch.inference_mode():
            output = self.model(**tokens).last_hidden_state
            mask = tokens['attention_mask'].unsqueeze(-1).to(output.dtype)
            vector = (output*mask).sum(dim=1)/mask.sum(dim=1).clamp(min=1)
            vector = self.torch.nn.functional.normalize(vector, p=2, dim=1)[0].tolist()
        self.check()
        return validate_vector(vector)

    def index(self, documents):
        contract = namespace(documents)
        vectors = []
        for d in documents:
            if time.monotonic()-self.started > 300:
                raise ValueError('EMBEDDING_INDEX_TIME_LIMIT')
            vectors.append({'document_id': d['document_id'],
                            'vector': self.encode(body=d['body'], title=d['title'])})
        return {'namespace': contract, 'namespace_sha256': trial.sha(trial.encoded(contract)),
                'vectors': vectors, 'index_seconds_including_load': time.monotonic()-self.started}


def validate_index(index, documents):
    contract = namespace(documents)
    if index.get('namespace') != contract or index.get('namespace_sha256') != trial.sha(trial.encoded(contract)):
        raise ValueError('EMBEDDING_INDEX_STALE')
    rows = index.get('vectors')
    if not isinstance(rows, list) or [r.get('document_id') for r in rows] != [d['document_id'] for d in documents]:
        raise ValueError('EMBEDDING_INDEX_BINDING_INVALID')
    for r in rows:
        validate_vector(r.get('vector'))


def rank(index, documents, query_vector, *, canonical_only=False, limit=5):
    validate_index(index, documents)
    validate_vector(query_vector)
    if type(canonical_only) is not bool or type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('EMBEDDING_SEARCH_LIMIT')
    values = []
    for d, r in zip(documents, index['vectors']):
        if canonical_only and not d['canonical']:
            continue
        score = sum(a*b for a,b in zip(query_vector, r['vector']))
        values.append({'document_id': d['document_id'], 'score': score,
                       'source_path': d['source_path'], 'display_sha256': trial.sha(d['body'].encode()),
                       'excerpt': d['body'][:300], 'excerpt_range': [0, min(300,len(d['body']))],
                       'evidence_kind': 'verified_whole_display_text_no_physical_locator',
                       'canonical': d['canonical'], 'record_state': d['record_state']})
    return sorted(values, key=lambda r:(-r['score'],r['document_id']))[:limit]


def save_index(destination, index):
    data = trial.encoded(index)
    if len(data) > MAX_BYTES:
        raise ValueError('EMBEDDING_OUTPUT_LIMIT')
    root = trial._new(destination)
    trial._write(root, 'INDEX.json', data)
    trial._write(root, 'COMMITTED.json', trial.encoded({'index_sha256': trial.sha(data)}))
    return root


def read_index(root, documents):
    data = trial._read(root, 'INDEX.json', MAX_BYTES)
    receipt = json.loads(trial._read(root, 'COMMITTED.json', 65536))
    if trial.sha(data) != receipt.get('index_sha256'):
        raise ValueError('EMBEDDING_INDEX_CHANGED')
    index = json.loads(data)
    validate_index(index, documents)
    return index
