#!/bin/bash
# 双击 / 页内「服务」拉起：本机英语页 http://127.0.0.1:18771/
cd "$(dirname "$0")/.." || exit 1
exec /usr/bin/env python3 ./serve.py
