"""On-device text recognition with the macOS Vision framework, called through the Objective-C runtime.

No helper binary and no model file: Vision is part of macOS and recognizes inside this process. The caller
runs this only in a fresh network-denied worker. Recognized text is a candidate, never verified content.
"""
import ctypes
from ctypes import c_bool, c_char_p, c_double, c_float, c_long, c_ulong, c_void_p

LANGUAGES = ('ko-KR', 'en-US')
MAX_LINES = 4000
MAX_LINE_CHARACTERS = 2000


class _Rect(ctypes.Structure):
    _fields_ = [('x', c_double), ('y', c_double), ('w', c_double), ('h', c_double)]


_loaded = None


def _load():
    global _loaded
    if _loaded is None:
        objc = ctypes.CDLL('/usr/lib/libobjc.A.dylib')
        foundation = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        imageio = ctypes.CDLL('/System/Library/Frameworks/ImageIO.framework/ImageIO')
        ctypes.CDLL('/System/Library/Frameworks/Foundation.framework/Foundation')
        ctypes.CDLL('/System/Library/Frameworks/Vision.framework/Vision')
        objc.objc_getClass.restype, objc.objc_getClass.argtypes = c_void_p, [c_char_p]
        objc.sel_registerName.restype, objc.sel_registerName.argtypes = c_void_p, [c_char_p]
        objc.objc_autoreleasePoolPush.restype = c_void_p
        objc.objc_autoreleasePoolPop.argtypes = [c_void_p]
        foundation.CFDataCreate.restype, foundation.CFDataCreate.argtypes = c_void_p, [c_void_p, c_char_p, c_long]
        foundation.CFRelease.argtypes = [c_void_p]
        imageio.CGImageSourceCreateWithData.restype, imageio.CGImageSourceCreateWithData.argtypes = c_void_p, [c_void_p, c_void_p]
        imageio.CGImageSourceCreateImageAtIndex.restype = c_void_p
        imageio.CGImageSourceCreateImageAtIndex.argtypes = [c_void_p, c_ulong, c_void_p]
        _loaded = objc, foundation, imageio
    return _loaded


def _send(objc, restype, receiver, selector, *typed):
    """objc_msgSend with exact argument types: (ctype, value) pairs."""
    function = ctypes.cast(objc.objc_msgSend, ctypes.CFUNCTYPE(restype, c_void_p, c_void_p, *[kind for kind, _ in typed]))
    return function(receiver, objc.sel_registerName(selector), *[value for _, value in typed])


def recognize(image):
    """Lines Vision reads in one encoded image (PNG bytes), in Vision's own order. Nothing is written to disk.

    Each line: text, confidence (0..1, not a probability of being right) and its box in page fractions with
    the origin at the top left. Raises RuntimeError('VISION_…') when the image cannot be read or recognized.
    """
    import platform
    if platform.machine() != 'arm64':   # the struct return below follows the arm64 calling convention
        raise RuntimeError('VISION_UNAVAILABLE')
    objc, foundation, imageio = _load()
    encoded = bytes(image)
    pool = objc.objc_autoreleasePoolPush()
    data = source = image = None
    try:
        data = foundation.CFDataCreate(None, encoded, len(encoded))
        source = imageio.CGImageSourceCreateWithData(data, None) if data else None
        image = imageio.CGImageSourceCreateImageAtIndex(source, 0, None) if source else None
        if not image:
            raise RuntimeError('VISION_IMAGE_UNREADABLE')
        cls = lambda name: objc.objc_getClass(name)
        string = lambda text: _send(objc, c_void_p, cls(b'NSString'), b'stringWithUTF8String:', (c_char_p, text.encode()))
        languages = _send(objc, c_void_p, cls(b'NSMutableArray'), b'array')
        for language in LANGUAGES:
            _send(objc, None, languages, b'addObject:', (c_void_p, string(language)))
        request = _send(objc, c_void_p, _send(objc, c_void_p, cls(b'VNRecognizeTextRequest'), b'alloc'), b'init')
        if not request:
            raise RuntimeError('VISION_UNAVAILABLE')
        _send(objc, None, request, b'setRecognitionLevel:', (c_long, 0))            # accurate
        _send(objc, None, request, b'setRecognitionLanguages:', (c_void_p, languages))
        _send(objc, None, request, b'setUsesLanguageCorrection:', (c_bool, False))  # keep numbers and names as seen
        options = _send(objc, c_void_p, cls(b'NSDictionary'), b'dictionary')
        handler = _send(objc, c_void_p, _send(objc, c_void_p, cls(b'VNImageRequestHandler'), b'alloc'),
                        b'initWithCGImage:options:', (c_void_p, image), (c_void_p, options))
        requests = _send(objc, c_void_p, cls(b'NSArray'), b'arrayWithObject:', (c_void_p, request))
        try:
            if not handler or not _send(objc, c_bool, handler, b'performRequests:error:', (c_void_p, requests), (c_void_p, None)):
                raise RuntimeError('VISION_RECOGNITION_FAILED')
            results = _send(objc, c_void_p, request, b'results')
            count = _send(objc, c_ulong, results, b'count') if results else 0
            if count > MAX_LINES:
                raise RuntimeError('VISION_LINE_LIMIT')
            lines = []
            for index in range(count):
                observation = _send(objc, c_void_p, results, b'objectAtIndex:', (c_ulong, index))
                candidates = _send(objc, c_void_p, observation, b'topCandidates:', (c_ulong, 1))
                if not candidates or not _send(objc, c_ulong, candidates, b'count'):
                    continue
                best = _send(objc, c_void_p, candidates, b'objectAtIndex:', (c_ulong, 0))
                characters = _send(objc, c_char_p, _send(objc, c_void_p, best, b'string'), b'UTF8String')
                text = (characters or b'').decode('utf-8', 'replace')[:MAX_LINE_CHARACTERS]
                box = _send(objc, _Rect, observation, b'boundingBox')
                lines.append({'text': text, 'confidence': round(float(_send(objc, c_float, best, b'confidence')), 4),
                              'x': round(box.x, 5), 'y': round(1 - box.y - box.h, 5), 'w': round(box.w, 5), 'h': round(box.h, 5)})
            revision = _send(objc, c_ulong, request, b'revision')
            return {'lines': lines, 'revision': int(revision)}
        finally:
            for owned in (handler, request):
                if owned:
                    _send(objc, None, owned, b'release')
    finally:
        for owned in (image, source, data):
            if owned:
                foundation.CFRelease(owned)
        objc.objc_autoreleasePoolPop(pool)
