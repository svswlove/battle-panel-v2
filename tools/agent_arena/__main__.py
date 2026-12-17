# -*- coding: utf-8 -*-
"""tools/agent_arena/__main__.py · 支持 python -m tools.agent_arena 启动。"""
from __future__ import annotations

import sys

from tools.agent_arena.cli import main

if __name__ == "__main__":
    sys.exit(main())
