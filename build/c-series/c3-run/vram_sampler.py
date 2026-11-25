"""Samples nvidia-smi memory.used every 2 s into vram.csv until the file STOP_SAMPLER appears."""
import os, subprocess, time
while not os.path.exists("STOP_SAMPLER"):
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.strip()
    with open("vram.csv", "a") as f:
        f.write(f"{time.time():.0f},{out}\n")
    time.sleep(2)
