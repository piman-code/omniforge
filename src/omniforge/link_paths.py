"""How a relative path is written as a Markdown link destination.

Obsidian resolves a link's destination the way JavaScript's decodeURI does: it
turns %20 or an encoded Korean letter back into the character, but leaves the
reserved ones (%2C for a comma, %3B, %40, %26, %3D, %2B, %24) as they are. A
folder named "가, 나" written as "가%2C%20나" is then a broken link there. So
those characters are written as themselves; every other character is encoded
as before. "#" and "?" still have to be encoded (they end the path), and ":"
stays encoded so a first folder like "a:b" never reads as a URL scheme.
"""
import re
from urllib.parse import quote

LITERAL = ',;@&=+$'


def destination(path, safe='/.-_'):
    text = quote(path, safe=safe + LITERAL)
    # "&name;" would be read as an HTML entity by Markdown; that one "&" stays encoded.
    return re.sub(r'&(?=#?[A-Za-z0-9]+;)', '%26', text)
