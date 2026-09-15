#!/usr/bin/env python3
"""Print a session cookie for one member, for screenshot rigs.

Every page is behind a login since 2026-09-15 (`plans/multi-user.md`), and a
verification session does not know anyone's password -- nor should it. The
cookie is signed with `data/db/session.key`, the same file the container uses
through the bind mount, so this mints exactly what a real sign-in would. It
needs nothing a shell on this host does not already have: whoever can read the
key can read every deck file directly.

    SESSION=$(.venv/bin/python scripts/session_cookie.py chris)
    # puppeteer: await page.setCookie({name: 'ws_session', value: SESSION, url: BASE})

Changing the member's password (or `rm`-ing them) invalidates it, exactly as it
does a browser's.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import auth, db

name = sys.argv[1] if len(sys.argv) > 1 else db.resolve_user()
print(auth.issue(name, auth.epoch(db.connect(name))))
