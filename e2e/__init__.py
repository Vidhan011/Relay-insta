"""End-to-end browser tests for the RELAY console.

Each test agent gets its own isolated RELAY server (temp data dir, free port,
simulation only, Instagram live mode and Claude forced off) and its own browser,
either local Playwright or a BrowserStack session. See e2e/README.md.
"""
