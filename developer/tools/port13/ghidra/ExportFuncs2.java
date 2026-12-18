import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.*;
import ghidra.program.model.scalar.Scalar;
import ghidra.program.model.block.*;
import ghidra.app.decompiler.*;
import ghidra.program.model.pcode.*;
import java.io.*;
import java.security.MessageDigest;
import java.util.*;

// Rich per-function export for multi-signal cross-model matching:
//   entry  ninsn  mnsig  callees(csv)  pcodesig  nblocks  constlist(semicolon hex)
// mnsig   = SHA-1[0:8] of ordered instruction mnemonics (operand-agnostic)
// pcodesig= SHA-1[0:8] of ordered decompiler high-pcode opcodes (semantic, robust to
//           instruction selection/scheduling differences across models) -- the strong signal
// constlist = distinct scalar immediates > 0xff used by the function (rare-constant anchoring)
public class ExportFuncs2 extends GhidraScript {
    String h8(String s) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-1");
        byte[] h = md.digest(s.getBytes("UTF-8"));
        StringBuilder x = new StringBuilder();
        for (int i = 0; i < 8; i++) x.append(String.format("%02x", h[i]));
        return x.toString();
    }
    public void run() throws Exception {
        String[] args = getScriptArgs();
        String out = args.length > 0 ? args[0] : "f2.tsv";
        FunctionManager fm = currentProgram.getFunctionManager();
        Listing listing = currentProgram.getListing();
        BasicBlockModel bbm = new BasicBlockModel(currentProgram);
        DecompInterface dec = new DecompInterface();
        dec.toggleCCode(false);
        dec.toggleSyntaxTree(true);
        dec.openProgram(currentProgram);
        PrintWriter w = new PrintWriter(new BufferedWriter(new FileWriter(out)));
        int n = 0;
        for (Function f : fm.getFunctions(true)) {
            long e = f.getEntryPoint().getOffset();
            StringBuilder mn = new StringBuilder();
            int cnt = 0;
            TreeSet<Long> consts = new TreeSet<>();
            InstructionIterator it = listing.getInstructions(f.getBody(), true);
            while (it.hasNext()) {
                Instruction ins = it.next();
                mn.append(ins.getMnemonicString()).append(",");
                cnt++;
                for (int oi = 0; oi < ins.getNumOperands(); oi++) {
                    for (Object o : ins.getOpObjects(oi)) {
                        if (o instanceof Scalar) {
                            long v = ((Scalar) o).getUnsignedValue();
                            if (v > 0xff && v != 0xffffffffL) consts.add(v);
                        }
                    }
                }
            }
            String mnsig = h8(mn.toString());
            StringBuilder cs = new StringBuilder();
            try { for (Function c : f.getCalledFunctions(monitor)) cs.append(Long.toHexString(c.getEntryPoint().getOffset())).append(","); } catch (Exception ex) {}
            String psig = "-";
            try {
                DecompileResults dr = dec.decompileFunction(f, 25, monitor);
                HighFunction hf = (dr != null) ? dr.getHighFunction() : null;
                if (hf != null) {
                    StringBuilder pb = new StringBuilder();
                    Iterator<PcodeOpAST> ops = hf.getPcodeOps();
                    while (ops.hasNext()) pb.append(ops.next().getOpcode()).append(",");
                    psig = h8(pb.toString());
                }
            } catch (Exception ex) {}
            int nb = 0;
            try { CodeBlockIterator ci = bbm.getCodeBlocksContaining(f.getBody(), monitor); while (ci.hasNext()) { ci.next(); nb++; } } catch (Exception ex) {}
            StringBuilder cl = new StringBuilder();
            for (Long v : consts) cl.append(Long.toHexString(v)).append(";");
            w.printf("%x\t%d\t%s\t%s\t%s\t%d\t%s%n", e, cnt, mnsig, cs.toString(), psig, nb, cl.toString());
            n++;
            if (n % 3000 == 0) println("progress " + n);
        }
        w.close();
        dec.dispose();
        println("EXPORTED2 " + n + " functions -> " + out);
    }
}
