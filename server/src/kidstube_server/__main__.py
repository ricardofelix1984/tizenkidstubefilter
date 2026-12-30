"""CLI: kidstube-server {web,semear,pin}."""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

from .db import Database, parse_rules_file


def _load_env(*paths: str) -> None:
    for p in paths:
        path = Path(p)
        if path.is_file():
            for line in path.read_text().splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kidstube-server")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("web", help="API da TV + painel dos pais")
    s = sub.add_parser("semear", help="cria perfis e importa a lista comum (não duplica)")
    s.add_argument("--crianca", action="append", default=[])
    s.add_argument("--adulto", default="Adulto")
    s.add_argument("--regras", help="arquivo de regras (uma por linha, re: = regex)")
    sub.add_parser("pin", help="define o PIN do Adulto (sequência de setas lida da entrada padrão)")
    args = ap.parse_args(argv)

    _load_env(".env", ".secrets.env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    db = Database(os.environ.get("KIDSTUBE_DB", "./data/kidstube.db"))

    if args.cmd == "pin":
        import sys
        db.set_pin(sys.stdin.readline())
        print("PIN do Adulto definido")
        return 0

    if args.cmd == "semear":
        for name in args.crianca:
            db.add_profile(name, "child")
        if args.adulto:
            db.add_profile(args.adulto, "adult")
        if args.regras:
            rules = parse_rules_file(Path(args.regras).read_text(encoding="utf-8"))
            for pattern, is_regex in rules:
                db.add_rule(pattern, is_regex)
            print(f"{len(rules)} regras na lista comum")
        print("perfis:", ", ".join(p["name"] for p in db.profiles()))
        return 0

    import uvicorn

    from .app import create_app
    from .telegram import TelegramBot

    password = os.environ.get("KIDSTUBE_PANEL_PASSWORD", "")
    if not password:
        logging.warning("KIDSTUBE_PANEL_PASSWORD vazio: o painel recusa todo acesso")
    bot = TelegramBot(db, os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", ""))
    bot.start()
    app = create_app(db, password, bot.notify)
    uvicorn.run(app, host=os.environ.get("KIDSTUBE_HOST", "0.0.0.0"), port=int(os.environ.get("KIDSTUBE_PORT", "8080")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
