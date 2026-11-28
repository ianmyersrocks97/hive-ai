import sys,warnings,time,importlib.util
warnings.simplefilter("ignore")
sys.path.insert(0,"D:/tmp/c5d-w04")
import lab
spec=importlib.util.spec_from_file_location("cand","C:/hive-work/cmp/build/campaign-5d/image/candidate.py");m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
seed=int(sys.argv[1]);n=int(sys.argv[2])
t=time.time();ok,tot,bad=lab.score(m.run,lab.dev_cases());print("dev",ok,tot,bad)
if n:
    ok,tot,bad=lab.score(m.run,lab.synth_cases(seed,n));print("synth seed",seed,ok,tot,bad)
print("%.0fs"%(time.time()-t))
