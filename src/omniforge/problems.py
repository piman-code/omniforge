"""The HTTP problem that request handlers raise.

It lives apart from web.py on purpose: run_omniforge.py runs web.py as __main__
(runpy), and other modules import the same file again as omniforge.web. Two
copies of a class defined in web.py would not be the same class, so a Problem
raised through the omniforge.web copy slipped past the __main__ handler's
`except Problem` and the connection closed without a reply (2026-11-10).
Everything that raises or catches it imports this one module instead.
"""


class Problem(Exception):
    def __init__(self, status, code):
        super().__init__(status, code)
        self.status, self.code = status, code
