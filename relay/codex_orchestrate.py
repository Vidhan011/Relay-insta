"""Run headless Codex with RELAY as its only configured MCP server."""
import argparse
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from .codex_runtime import DEFAULT_MODEL, executable, launch_env


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("objective",help="A request to inspect or operate a RELAY simulation.")
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    load_dotenv(root/".env")
    binary=executable()
    if not binary:
        parser.error("Codex CLI is unavailable.")
    data=os.getenv("RELAY_DATA") or str(root/"data")
    model=os.getenv("RELAY_CODEX_MODEL") or DEFAULT_MODEL
    with TemporaryDirectory(prefix="relay-orchestrate-") as scratch:
        cfg=lambda key,value:f"mcp_servers.relay.{key}="+json.dumps(value)
        import subprocess
        result=subprocess.run([binary,"-a","never","exec","--ignore-user-config","--ephemeral","--skip-git-repo-check",
            "--sandbox","read-only","--disable","shell_tool","--disable","unified_exec","--disable","apps","--disable","plugins","-c",'web_search="disabled"',"-C",scratch,"-m",model,"-c",cfg("command",sys.executable),
            "-c",cfg("args",["-m","relay.mcp_server"]),"-c",cfg("cwd",str(root)),
            "-c",cfg("env.RELAY_DATA",str(Path(data).resolve())),"--json"],
            input=("Use the RELAY MCP tools to carry out this objective. Simulations may be modified. "
                   "Live campaigns are read-only. Never send or publish anything to Instagram.\n\n"+args.objective),
            text=True,env=launch_env())
    raise SystemExit(result.returncode)


if __name__=="__main__":
    main()
