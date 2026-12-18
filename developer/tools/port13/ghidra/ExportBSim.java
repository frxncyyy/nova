import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileOptions;
import ghidra.app.decompiler.signature.SignatureResult;
import ghidra.program.model.listing.*;
import java.io.*;

// Headless BSim feature-signature export: entry(hex) \t feat1,feat2,... (hex)
// BSim features are decompiler-derived; function similarity = feature-set overlap (fuzzy).
public class ExportBSim extends GhidraScript {
    public void run() throws Exception {
        String out = getScriptArgs().length > 0 ? getScriptArgs()[0] : "bsim.tsv";
        DecompInterface dec = new DecompInterface();
        dec.setOptions(new DecompileOptions());
        dec.toggleSyntaxTree(false);
        dec.setSignatureSettings(0x4d);
        if (!dec.openProgram(currentProgram)) { println("decomp init failed: " + dec.getLastMessage()); return; }
        PrintWriter w = new PrintWriter(new BufferedWriter(new FileWriter(out)));
        FunctionManager fm = currentProgram.getFunctionManager();
        int n = 0;
        for (Function f : fm.getFunctions(true)) {
            long e = f.getEntryPoint().getOffset();
            StringBuilder sb = new StringBuilder();
            try {
                SignatureResult sr = dec.generateSignatures(f, false, 10, monitor);
                if (sr != null) for (int feat : sr.features) sb.append(Integer.toHexString(feat)).append(",");
            } catch (Exception ex) {}
            w.printf("%x\t%s%n", e, sb.toString());
            n++;
            if (n % 3000 == 0) println("progress " + n);
        }
        w.close(); dec.closeProgram(); dec.dispose();
        println("EXPORTEDBSIM " + n + " -> " + out);
    }
}
