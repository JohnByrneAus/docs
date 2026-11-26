"""`python -m superscale` opens the GUI; with arguments it runs the command-line tool.

Use `python -m superscale.gui.app FILE...` to open the GUI with files already queued.
"""

import sys


def main() -> int:
    if len(sys.argv) > 1:
        from .cli import main as cli_main

        return cli_main(sys.argv[1:])
    from .gui.app import run

    return run()


if __name__ == "__main__":
    sys.exit(main())
