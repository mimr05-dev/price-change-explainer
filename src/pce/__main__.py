"""
This is the command line and the launcher of the app.

To run:
1. python -m pce                  - start the local web page and open the browser
2. python -m pce clean OUT        - save the cleaned and linked data as CSV files into the OUT folder
3. python -m pce explain PRODUCT  - print the answer of one product as Markdown
4. python -m pce check            - check that our costing gives the same figures as SAP's costed BOM
"""
import argparse
import socket
import sys
import threading
import webbrowser
from pathlib import Path

from . import config


def _free_port(preferred:int):
    """The first free port from the preferred one, or any free port"""
    for port in [preferred] + list(range(preferred + 1, preferred + 50)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(open_browser:bool = True):
    """Start the web page on this computer only and open the browser"""
    from waitress import serve as wserve

    from .web import app
    cfg = config.load()
    port = _free_port(int(cfg["PORT"]))
    url = f"http://127.0.0.1:{port}/"
    print(f"Price change explainer is running at {url}")
    print("Close this window to stop it.")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    wserve(app, host="127.0.0.1", port=port, threads=8)


def main(argv:list | None = None):
    p = argparse.ArgumentParser(prog="pce")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("serve")
    s.add_argument("--no-browser", action="store_true")
    c = sub.add_parser("clean")
    c.add_argument("out", type=Path)
    e = sub.add_parser("explain")
    e.add_argument("product")
    sub.add_parser("check")
    for sp in (c, e, sub.choices["check"]):
        sp.add_argument("--exports", type=Path)
        sp.add_argument("--company", type=Path)
    a = p.parse_args(argv)

    # no command means start the web page
    if a.cmd in (None, "serve"):
        serve(open_browser=not getattr(a, "no_browser", False))
        return 0
    from . import pipeline
    cfg = config.load()
    exp, comp = config.data_folders(cfg)
    ds = pipeline.load(a.exports or exp, a.company or comp)
    if a.cmd == "clean":
        for f in pipeline.write_clean(ds, a.out):
            print("wrote", f)
        for prob in ds.problems:
            print("problem:", prob)
    elif a.cmd == "check":
        r = ds.reproduction
        print(f"lines checked: {r['lines_checked']}; mismatching lines: {len(r['line_mismatches'])}; "
              f"mismatching product totals: {r['total_mismatches']}")
        return 0 if r["ok"] else 1
    elif a.cmd == "explain":
        from . import answer
        print(answer.to_markdown(answer.view(answer.explain(ds, a.product.lstrip("0")))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
