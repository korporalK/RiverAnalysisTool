# Prevent pytest from collecting one-off diagnostic scripts in experiments/diagnostics/
# that execute GDB queries at module import time.
collect_ignore = ["diagnostics"]
