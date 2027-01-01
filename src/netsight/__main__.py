"""支持 `python -m netsight` 方式调用 CLI。"""

from netsight.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
