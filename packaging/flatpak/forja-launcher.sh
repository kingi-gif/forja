#!/bin/sh
export PYTHONPATH="/app/share/forja${PYTHONPATH:+:$PYTHONPATH}"
export FORJA_DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/forja"
exec /usr/bin/python3 -m forja.launch "$@"
