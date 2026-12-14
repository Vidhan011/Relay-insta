"""Instagram through a real, manually signed-in browser.

- Sign-in: RELAY opens Chromium with a dedicated profile per account; a person
  signs in (2FA and security checks included). RELAY only watches for the
  session cookie and never sees or stores the password.
- Reads (posts, comments, post lookup) call the same JSON endpoints the
  Instagram website calls, from inside that signed-in page.
- Writes (comment, reply, publish) are carried out by Claude through computer
  use on that page, under hard guards (see agent.py), and are then verified by
  reading the result back.

Every action runs on one account's own profile under a lock; there is no
shared or pooled browser and no detection evasion.
"""
