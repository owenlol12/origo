"""Runs yt-dlp or gallery-dl for the standalone app, as a separate program.

The app ships them as archives and can fetch newer ones, so this only provides Python and the libraries they use.
Usage: downloader ARCHIVES MODULE [ARGS...], with one archive per line, because a folder's name can contain a colon.
"""
import runpy
import sys


def main():
    paths, module, *args = sys.argv[1:]
    sys.path[:0] = paths.split("\n")
    sys.argv = [module, *args]
    # Both change how they find their files when they are frozen themselves. Here only Python is.
    del sys.frozen
    runpy.run_module(module, run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
