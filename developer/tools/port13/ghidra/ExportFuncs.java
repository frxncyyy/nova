// Ghidra headless postScript: export one TSV row per function:
//   entry(hex)  <tab> instr_count <tab> mnemonic_sig(hex) <tab> callee_entries(comma hex)
//
// mnemonic_sig = first 8 bytes of SHA-1 over the function's ordered instruction
// mnemonics (operands dropped) -> stable across models/relocations. callee list
// is the static call graph (getCalledFunctions), used for callgraph propagation.
//
// Usage (both GX80 and G80 decrypted `program.plaintext.bin`, raw ARM, base 0x20000):
//   analyzeHeadless <projloc> <proj> -import program.plaintext.bin \
//     -processor "ARM:LE:32:v7" -loader BinaryLoader -loader-baseAddr 0x20000 \
//     -scriptPath <dir> -postScript ExportFuncs.java <out.tsv>
// Re-run on an already-analyzed project with: -process program.plaintext.bin -noanalysis
//
// Ghidra 12 dropped Jython; this is Java so it needs no Python interpreter.
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.*;
import java.io.*;
import java.security.MessageDigest;
import java.util.Set;

public class ExportFuncs extends GhidraScript {
    public void run() throws Exception {
        String[] args = getScriptArgs();
        String out = (args.length > 0) ? args[0] : "funcs.tsv";
        FunctionManager fm = currentProgram.getFunctionManager();
        Listing listing = currentProgram.getListing();
        PrintWriter w = new PrintWriter(new FileWriter(out));
        int n = 0;
        for (Function f : fm.getFunctions(true)) {
            long e = f.getEntryPoint().getOffset();
            StringBuilder mn = new StringBuilder();
            int cnt = 0;
            InstructionIterator it = listing.getInstructions(f.getBody(), true);
            while (it.hasNext()) { mn.append(it.next().getMnemonicString()).append(","); cnt++; }
            MessageDigest md = MessageDigest.getInstance("SHA-1");
            byte[] h = md.digest(mn.toString().getBytes("UTF-8"));
            StringBuilder hx = new StringBuilder();
            for (int i = 0; i < 8; i++) hx.append(String.format("%02x", h[i]));
            StringBuilder cs = new StringBuilder();
            try {
                Set<Function> callees = f.getCalledFunctions(monitor);
                for (Function c : callees) cs.append(Long.toHexString(c.getEntryPoint().getOffset())).append(",");
            } catch (Exception ex) {}
            w.printf("%x\t%d\t%s\t%s%n", e, cnt, hx.toString(), cs.toString());
            n++;
        }
        w.close();
        println("EXPORTED " + n + " functions -> " + out);
    }
}
