"""
This is the start file of the Windows build.
It starts the local server and opens the browser. Closing the console window stops the app.
"""
from pce.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main(["serve"]))
