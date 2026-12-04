# -*- coding: utf-8 -*-
"""PyInstaller 构建入口（python -m launcher 的等价包装）

launcher/__main__.py 使用包相对导入，PyInstaller 需要顶层脚本作为 Analysis 入口。
"""
import sys

from launcher.__main__ import main

if __name__ == "__main__":
    main()
