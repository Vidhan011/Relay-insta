"""Run the RELAY console E2E suite on a platform matrix, one parallel agent per platform.

    .venv/bin/python -m e2e.run                              # local Chromium/Firefox/WebKit
    .venv/bin/python -m e2e.run --provider browserstack      # BrowserStack matrix via BrowserStack Local
    .venv/bin/python -m e2e.run --platforms local-chromium -k engagement --headed

Every agent: own RELAY server (temp data, free port, Instagram + Claude off) -> own browser
(one BrowserStack session per agent) -> every selected scenario in a fresh context.
Exit code: 0 all passed, 1 a scenario failed, 2 configuration / infrastructure error.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import shutil
import subprocess
import sys
import time
import traceback
import uuid
import xml.etree.ElementTree as ET
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from importlib.metadata import version as pkg_version
from pathlib import Path

from .platforms import (BROWSERSTACK_HOST, BrowserStackCredentials, MatrixError, Platform, browserstack_caps,
                        browserstack_endpoint, context_options, load_matrix, redact, select, set_browserstack_status)
from .relay_server import ROOT, RelayServer

REPORTS = Path(__file__).with_name("reports")
CREDS_FILE = Path(__file__).with_name(".env.browserstack")


@dataclass
class Result:
    scenario: str
    status: str          # passed | failed | error | skipped
    seconds: float
    attempts: int = 1
    message: str = ""
    artifacts: list[str] = field(default_factory=list)


@dataclass
class AgentReport:
    platform: str
    label: str
    provider: str
    results: list[Result] = field(default_factory=list)
    infra_error: str = ""
    session_url: str = ""
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return not self.infra_error and all(r.status in ("passed", "skipped") for r in self.results)


# ----------------------------------------------------------------------------- agent (runs in a child process)

def _open_browser(pw, platform: Platform, opts: dict):
    engine = getattr(pw, platform.engine)
    if platform.provider == "local":
        return engine.launch(headless=not opts["headed"], slow_mo=opts["slow_mo"])
    creds = BrowserStackCredentials(**opts["creds"])
    caps = browserstack_caps(platform, creds, build=opts["build"], session_name=f"{platform.id} · RELAY console",
                             local_identifier=opts["local_identifier"], playwright_version=opts["playwright_version"])
    return engine.connect(browserstack_endpoint(caps), timeout=120_000)


def run_agent(platform: Platform, opts: dict) -> AgentReport:
    from playwright.sync_api import sync_playwright

    from .scenarios import SCENARIOS, Ctx

    started = time.monotonic()
    report = AgentReport(platform.id, platform.label, platform.provider)
    out = Path(opts["out_dir"]) / platform.id
    out.mkdir(parents=True, exist_ok=True)
    creds = BrowserStackCredentials(**opts["creds"]) if opts.get("creds") else None
    chosen = [(n, f) for n, f in SCENARIOS if not opts["filter"] or any(k in n for k in opts["filter"])]
    server = RelayServer(platform.id, keep_data=opts["keep_data"])
    try:
        server.start()
        host = BROWSERSTACK_HOST if platform.provider == "browserstack" else "127.0.0.1"
        base_url = server.url_for(host)
        with sync_playwright() as pw:
            browser = _open_browser(pw, platform, opts)
            try:
                for name, fn in chosen:
                    report.results.append(_run_scenario(browser, platform, base_url, name, fn, Ctx, out, opts))
            finally:
                if platform.provider == "browserstack":
                    failed = [r.scenario for r in report.results if r.status not in ("passed", "skipped")]
                    page = browser.new_page()
                    set_browserstack_status(page, not failed, f"failed: {', '.join(failed)}" if failed
                                            else f"{len(report.results)} scenarios passed")
                    page.close()
                browser.close()
    except Exception as exc:  # infrastructure: server would not start, grid refused the session, ...
        report.infra_error = redact(f"{type(exc).__name__}: {exc}", creds)
    finally:
        failed = not report.ok
        if failed and server.log_path and server.log_path.exists():
            shutil.copy(server.log_path, out / "relay-server.log")
        server.stop()
    report.seconds = round(time.monotonic() - started, 1)
    return report


def _run_scenario(browser, platform, base_url, name, fn, Ctx, out: Path, opts) -> Result:
    attempts, t0 = 0, time.monotonic()
    while True:
        attempts += 1
        context = browser.new_context(base_url=base_url, **context_options(platform))
        context.set_default_timeout(opts["timeout_ms"])
        trace = platform.provider == "local" and opts["trace"]
        if trace:
            context.tracing.start(screenshots=True, snapshots=True)
        page = context.new_page()
        ctx = Ctx(page=page, base_url=base_url, platform=platform)
        page.on("pageerror", lambda e: ctx.page_errors.append(str(e)))
        try:
            fn(ctx)
            if trace:
                context.tracing.stop()
            context.close()
            return Result(name, "passed", round(time.monotonic() - t0, 1), attempts)
        except Exception as exc:
            artifacts = []
            stem = out / f"{name}-attempt{attempts}"
            try:
                page.screenshot(path=f"{stem}.png", full_page=True)
                artifacts.append(f"{stem.name}.png")
            except Exception:
                pass
            if trace:
                try:
                    context.tracing.stop(path=f"{stem}.trace.zip")
                    artifacts.append(f"{stem.name}.trace.zip")
                except Exception:
                    pass
            context.close()
            if attempts <= opts["retries"]:
                continue
            kind = "failed" if isinstance(exc, AssertionError) or type(exc).__name__ == "AssertionError" else "error"
            msg = "".join(traceback.format_exception_only(type(exc), exc)).strip()
            return Result(name, kind, round(time.monotonic() - t0, 1), attempts, msg[:4000], artifacts)


# ----------------------------------------------------------------------------- reporting

def write_junit(report: AgentReport, path: Path) -> None:
    suite = ET.Element("testsuite", name=f"relay-e2e.{report.platform}", tests=str(len(report.results) or 1),
                       failures=str(sum(r.status == "failed" for r in report.results)),
                       errors=str(sum(r.status == "error" for r in report.results) + bool(report.infra_error)),
                       time=str(report.seconds))
    ET.SubElement(ET.SubElement(suite, "properties"), "property", name="platform", value=report.label)
    if report.infra_error:
        case = ET.SubElement(suite, "testcase", classname=f"relay-e2e.{report.platform}", name="agent_setup")
        ET.SubElement(case, "error", message=report.infra_error[:300]).text = report.infra_error
    for r in report.results:
        case = ET.SubElement(suite, "testcase", classname=f"relay-e2e.{report.platform}", name=r.scenario, time=str(r.seconds))
        if r.status in ("failed", "error"):
            ET.SubElement(case, "failure" if r.status == "failed" else "error", message=r.message[:300]).text = r.message
        if r.attempts > 1:
            ET.SubElement(case, "system-out").text = f"passed after {r.attempts} attempts" if r.status == "passed" else f"{r.attempts} attempts"
    ET.ElementTree(suite).write(path, encoding="utf-8", xml_declaration=True)


def print_summary(reports: list[AgentReport], out_dir: Path) -> None:
    print()
    for rep in sorted(reports, key=lambda r: r.platform):
        mark = "PASS" if rep.ok else "FAIL"
        print(f"[{mark}] {rep.platform:<24} {rep.label}  ({rep.seconds}s)")
        if rep.infra_error:
            print(f"       setup error: {rep.infra_error.splitlines()[0][:200]}")
        for r in rep.results:
            if r.status != "passed" or r.attempts > 1:
                note = f" after {r.attempts} attempts" if r.attempts > 1 else ""
                first = r.message.splitlines()[0][:200] if r.message else ""
                print(f"       {r.status:<6} {r.scenario}{note} {first}")
    total = sum(len(r.results) for r in reports)
    bad = sum(1 for rep in reports for r in rep.results if r.status in ("failed", "error"))
    print(f"\n{total - bad}/{total} scenario runs passed on {len(reports)} platform(s). Reports: {out_dir}")


# ----------------------------------------------------------------------------- BrowserStack Local tunnel

class Tunnel:
    def __init__(self, creds: BrowserStackCredentials, identifier: str):
        self.creds, self.identifier, self._local = creds, identifier, None

    def __enter__(self):
        try:
            from browserstack.local import Local
        except ImportError:
            raise MatrixError("BrowserStack Local is not installed: .venv/bin/pip install -r requirements-e2e.txt") from None
        args = {"key": self.creds.access_key, "localIdentifier": self.identifier, "forcelocal": "true",
                "onlyAutomate": "true", "logfile": str(REPORTS / "browserstack-local.log")}
        if os.getenv("BROWSERSTACK_LOCAL_BINARY"):
            args["binarypath"] = os.environ["BROWSERSTACK_LOCAL_BINARY"]
        self._local = Local()
        print(f"Starting BrowserStack Local tunnel ({self.identifier}) …", flush=True)
        self._local.start(**args)
        if not self._local.isRunning():
            raise MatrixError("BrowserStack Local did not start; see e2e/reports/browserstack-local.log")
        return self

    def __exit__(self, *exc):
        if self._local:
            try:
                self._local.stop()
            except Exception:
                pass


# ----------------------------------------------------------------------------- CLI

def _load_creds() -> BrowserStackCredentials:
    if CREDS_FILE.exists():
        from dotenv import dotenv_values
        for k, v in dotenv_values(CREDS_FILE).items():
            if k.startswith("BROWSERSTACK_") and v and not os.getenv(k):
                os.environ[k] = v
    return BrowserStackCredentials.from_env()


def _build_name() -> str:
    if os.getenv("BROWSERSTACK_BUILD_NAME"):
        return os.environ["BROWSERSTACK_BUILD_NAME"]
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except OSError:
        sha = ""
    return f"relay-e2e {sha or 'local'} {datetime.now(timezone.utc):%Y-%m-%d %H:%M}"


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="python -m e2e.run", description=__doc__.split("\n\n")[0])
    p.add_argument("--provider", choices=["local", "browserstack"], default="local")
    p.add_argument("--platforms", help="Comma-separated platform ids from e2e/platforms.yaml (default: all for the provider)")
    p.add_argument("-k", dest="filter", action="append", default=[], help="Only scenarios whose name contains this (repeatable)")
    p.add_argument("--workers", type=int, default=None, help="Parallel agents (default: local 2, BrowserStack $BROWSERSTACK_PARALLELS or 2)")
    p.add_argument("--retries", type=int, default=0, help="Re-run a failed scenario this many times (reported as flaky)")
    p.add_argument("--timeout", type=float, default=15, help="Default per-action timeout in seconds")
    p.add_argument("--headed", action="store_true", help="Local only: show the browser")
    p.add_argument("--slow-mo", type=int, default=0, help="Local only: ms delay between actions")
    p.add_argument("--no-trace", action="store_true", help="Local only: skip Playwright traces on failure")
    p.add_argument("--keep-data", action="store_true", help="Keep each agent's RELAY data dir for debugging")
    p.add_argument("--no-tunnel", action="store_true", help="BrowserStack: a BrowserStack Local tunnel is already running "
                                                             "with $BROWSERSTACK_LOCAL_IDENTIFIER")
    p.add_argument("--list", action="store_true", help="List platforms and scenarios, then exit")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    from .scenarios import SCENARIOS
    try:
        platforms = select(load_matrix(args.provider), args.platforms)
    except MatrixError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.list:
        for p in platforms:
            print(f"platform  {p.id:<24} {p.label}")
        for name, fn in SCENARIOS:
            print(f"scenario  {name:<40} {(fn.__doc__ or '').strip().splitlines()[0] if fn.__doc__ else ''}")
        return 0

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + args.provider
    out_dir = REPORTS / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = {"out_dir": str(out_dir), "filter": args.filter, "retries": max(0, args.retries),
            "timeout_ms": int(args.timeout * 1000), "headed": args.headed, "slow_mo": args.slow_mo,
            "trace": not args.no_trace, "keep_data": args.keep_data, "creds": None}
    tunnel = None
    if args.provider == "browserstack":
        try:
            creds = _load_creds()
        except MatrixError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        identifier = os.getenv("BROWSERSTACK_LOCAL_IDENTIFIER") or f"relay-e2e-{uuid.uuid4().hex[:10]}"
        if args.no_tunnel and not os.getenv("BROWSERSTACK_LOCAL_IDENTIFIER"):
            print("error: --no-tunnel needs BROWSERSTACK_LOCAL_IDENTIFIER of the running tunnel", file=sys.stderr)
            return 2
        opts.update(creds=asdict(creds), build=_build_name(), local_identifier=identifier,
                    playwright_version=pkg_version("playwright"))
        tunnel = None if args.no_tunnel else Tunnel(creds, identifier)
    workers = args.workers or (int(os.getenv("BROWSERSTACK_PARALLELS", "2")) if args.provider == "browserstack" else 2)
    workers = max(1, min(workers, len(platforms)))
    print(f"Run {run_id}: {len(platforms)} platform(s), {workers} parallel agent(s)", flush=True)

    reports: list[AgentReport] = []
    try:
        if tunnel:
            tunnel.__enter__()
        with ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn")) as pool:
            futures = {pool.submit(run_agent, p, opts): p for p in platforms}
            for fut in as_completed(futures):
                p = futures[fut]
                try:
                    rep = fut.result()
                except Exception as exc:
                    rep = AgentReport(p.id, p.label, p.provider, infra_error=f"agent crashed: {exc}")
                reports.append(rep)
                print(f"  {'✓' if rep.ok else '✗'} {rep.platform} ({rep.seconds}s)", flush=True)
    except MatrixError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        if tunnel:
            tunnel.__exit__(None, None, None)

    for rep in reports:
        write_junit(rep, out_dir / f"junit-{rep.platform}.xml")
    (out_dir / "summary.json").write_text(json.dumps([asdict(r) | {"ok": r.ok} for r in reports], indent=2))
    print_summary(reports, out_dir)
    if any(r.infra_error for r in reports) and not any(r.results for r in reports):
        return 2
    return 0 if all(r.ok for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
