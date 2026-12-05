"""Tiny stand-in for a worker CLI. Usage: fake_cli.py <command>:<arg>"""
import os
import subprocess
import sys
import time

cmd, _, arg = sys.argv[1].partition(":")
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

if cmd == "echo":
    print(arg)
elif cmd == "sleep":
    time.sleep(float(arg))
    print("slept")
elif cmd == "grandchild_sleep":
    child = subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({arg})"])
    with open(os.environ["FAKE_PID_FILE"], "w") as f:
        f.write(str(child.pid))
    time.sleep(float(arg))
elif cmd == "fail":
    print(arg, file=sys.stderr)
    sys.exit(1)
elif cmd == "echo_n":
    print("x" * int(arg))
elif cmd == "env":
    print("\n".join(f"{k}={v}" for k, v in os.environ.items()))
elif cmd == "write":
    open(arg, "w", encoding="utf-8").write("hi")
    print("wrote")
elif cmd == "orphan":
    # the CLI exits at once but leaves a helper process running that still holds our stdout pipe
    child = subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({arg})"])
    with open(os.environ["FAKE_PID_FILE"], "w") as f:
        f.write(str(child.pid))
    print("parent-done", flush=True)
