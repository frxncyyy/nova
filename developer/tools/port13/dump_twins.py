import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bsim_match import BSimMatcher, VERIFIED
EX = sys.argv[1]; out = sys.argv[2]
M = BSimMatcher(os.path.join(EX,"gx80_f2.tsv"), os.path.join(EX,"gx80_bsim.tsv"),
                os.path.join(EX,"g80_f2.tsv"), os.path.join(EX,"g80_bsim.tsv"))
n=0
with open(out,"w") as f:
    f.write("gx_v13\tg80\n")
    for s,t in M.pairs.items():
        if M.conf.get(s) in VERIFIED:
            f.write(f"{s:#x}\t{t:#x}\n"); n+=1
print(f"verified twins dumped: {n} (of {len(M.pairs)} total pairs)")
