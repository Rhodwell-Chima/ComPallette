"""CLI entrypoint for the ComPallette Protocol v3 ESP32 Simulator."""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import webbrowser
from pathlib import Path

from .bootstrap import (
    bootstrap_production_docker,
    default_profile_path,
    load_profile,
    teardown_production_docker,
)
from .engine import SimulatorEngine
from .server import create_server


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _cmd_bootstrap(args: argparse.Namespace) -> int:
    root = _project_root()
    profile_path = Path(args.profile).resolve() if args.profile else default_profile_path(root)
    profile = bootstrap_production_docker(
        root,
        profile_path=profile_path,
        compose_file=args.compose_file,
        site=args.site,
        wearables=args.wearables,
        ensure_zones=args.ensure_zones,
        gateway_id=args.gateway_id,
        backend_url=args.backend_url,
        connect_host=args.connect_host,
        connect_port=args.connect_port,
    )
    print("=" * 68)
    print("  COMPALLETTE ESP32 SIMULATOR BOOTSTRAP COMPLETE")
    print("=" * 68)
    print(f"  Profile      : {profile_path}")
    print(f"  Site         : {profile['site']['name']} (ID {profile['site']['id']}, code {profile['site']['code']})")
    print(f"  Installation : {profile['installation_id']}")
    print(f"  Target URL   : {profile['transport']['backend_url']} (via {profile['transport']['connect_host']}:{profile['transport']['connect_port']})")
    print(f"  Gateway      : {profile['gateway']['node_id']} ({profile['gateway']['hardware_id']})")
    print(f"  Anchors      : {len(profile['anchors'])} -> {', '.join(a['node_id'] for a in profile['anchors'])}")
    print(f"  Wearables    : {len(profile['wearables'])} -> {', '.join(w['node_id'] for w in profile['wearables'])}")
    print(f"  Physical DB  : {len(profile['physical_nodes'])} existing non-SIM nodes left untouched")
    if profile.get("warnings"):
        for w in profile["warnings"]:
            print(f"  [WARN] {w}")
    print("=" * 68)
    print("Next: run 'python -m simulator run --autostart --open'")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    root = _project_root()
    profile_path = Path(args.profile).resolve() if args.profile else default_profile_path(root)
    profile = load_profile(profile_path)
    engine = SimulatorEngine(profile, profile_path=profile_path, project_root=root)
    server = create_server(engine, host=args.host, port=args.port)
    url = f"http://{args.host}:{server.server_port}"

    if args.autostart:
        engine.start()

    print("=" * 68)
    print("  COMPALLETTE VIRTUAL ESP32 SIMULATOR CONSOLE (Protocol v3)")
    print("=" * 68)
    print(f"  Control UI : {url}")
    print(f"  Backend    : {profile['transport']['backend_url']} (via {profile['transport']['connect_host']}:{profile['transport']['connect_port']})")
    print(f"  Gateway    : {profile['gateway']['node_id']} | Wearables: {len(profile['wearables'])} | Anchors: {len(profile['anchors'])}")
    print(f"  Engine     : {'RUNNING' if args.autostart else 'PAUSED (click Start in UI)'}")
    print("  Press Ctrl+C to stop cleanly and persist sequence numbers.")
    print("=" * 68)

    if args.open:
        with contextlib.suppress(OSError, webbrowser.Error):
            webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down simulator...")
    finally:
        engine.stop()
        server.server_close()
    return 0


def _cmd_teardown(args: argparse.Namespace) -> int:
    root = _project_root()
    profile_path = Path(args.profile).resolve() if args.profile else default_profile_path(root)
    summary = teardown_production_docker(
        root,
        profile_path=profile_path,
        compose_file=args.compose_file,
        purge=args.purge,
    )
    print(json.dumps(summary, indent=2))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    root = _project_root()
    profile_path = Path(args.profile).resolve() if args.profile else default_profile_path(root)
    profile = load_profile(profile_path)
    safe = {
        "profile_path": str(profile_path),
        "installation_id": profile["installation_id"],
        "site": profile["site"],
        "transport": profile["transport"],
        "gateway": {
            "node_id": profile["gateway"]["node_id"],
            "hardware_id": profile["gateway"]["hardware_id"],
            "zone_code": profile["gateway"]["zone_code"],
            "next_seq": profile["gateway"].get("next_seq"),
        },
        "anchors": [
            {"node_id": a["node_id"], "zone_code": a["zone_code"], "next_seq": a.get("next_seq")}
            for a in profile.get("anchors", [])
        ],
        "wearables": [
            {
                "node_id": w["node_id"],
                "profile": w.get("profile"),
                "zone_code": w.get("zone_code"),
                "anchor_id": w.get("anchor_id"),
                "next_seq": w.get("next_seq"),
            }
            for w in profile.get("wearables", [])
        ],
        "physical_nodes": profile.get("physical_nodes", []),
    }
    print(json.dumps(safe, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m simulator",
        description="ComPallette Protocol v3 ESP32 Fleet Simulator & Control UI",
    )
    sub = parser.add_subparsers(dest="command")

    p_boot = sub.add_parser("bootstrap", help="Provision SIM-* virtual nodes in running production Docker.")
    p_boot.add_argument("--site", default=None, help="Target site ID or code (defaults to first active site)")
    p_boot.add_argument("--wearables", type=int, default=3, help="Number of virtual wearables (1-10, default 3)")
    p_boot.add_argument("--ensure-zones", action="store_true", help="Create SIM-* zones if fewer than 4 active zones exist")
    p_boot.add_argument("--gateway-id", default="GW-SIM-01", help="Virtual gateway node ID (must start with GW-SIM- or SIM-)")
    p_boot.add_argument("--backend-url", default=None, help="Override HTTPS/HTTP backend URL")
    p_boot.add_argument("--connect-host", default="127.0.0.1", help="Local TCP host for TLS routing (default 127.0.0.1)")
    p_boot.add_argument("--connect-port", type=int, default=443, help="Local TCP port for Nginx TLS (default 443)")
    p_boot.add_argument("--compose-file", default="docker-compose.yml", help="Docker Compose file (default docker-compose.yml)")
    p_boot.add_argument("--profile", default=None, help="Custom path for simulator profile JSON")

    p_run = sub.add_parser("run", help="Start the simulator engine and browser Control UI.")
    p_run.add_argument("--profile", default=None, help="Path to simulator profile JSON")
    p_run.add_argument("--host", default="127.0.0.1", help="UI bind address (default 127.0.0.1)")
    p_run.add_argument("--port", type=int, default=8787, help="UI HTTP port (default 8787)")
    p_run.add_argument("--autostart", action="store_true", help="Start telemetry loop immediately")
    p_run.add_argument("--open", action="store_true", help="Open control UI in default browser")

    p_tear = sub.add_parser("teardown", help="Revoke/archive (or --purge) SIM-* virtual nodes and keys.")
    p_tear.add_argument("--purge", action="store_true", help="Permanently delete SIM-* rows instead of archiving")
    p_tear.add_argument("--compose-file", default="docker-compose.yml", help="Docker Compose file")
    p_tear.add_argument("--profile", default=None, help="Path to simulator profile JSON")

    p_stat = sub.add_parser("status", help="Inspect current simulator profile and physical site summary.")
    p_stat.add_argument("--profile", default=None, help="Path to simulator profile JSON")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if (not raw_argv or raw_argv[0].startswith("-")) and "-h" not in raw_argv and "--help" not in raw_argv:
        # Default subcommand to 'run' unless --help/-h was requested at top level
        raw_argv = ["run", *raw_argv]
    args = parser.parse_args(raw_argv)

    try:
        if args.command == "bootstrap":
            return _cmd_bootstrap(args)
        if args.command == "teardown":
            return _cmd_teardown(args)
        if args.command == "status":
            return _cmd_status(args)
        return _cmd_run(args)
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
