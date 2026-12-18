import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import java.io.*;
import java.util.*;

// mode refsto : for each target address in the input list, list referencing instruction
//               addresses and the entry of the function that contains each.
//               out rows: target \t refInstr \t funcEntry
// mode refsfrom: for each instruction address in the input list, list the addresses it
//               references (data/pointer targets).  out rows: instr \t target[,target...]
public class ResolveData extends GhidraScript {
    public void run() throws Exception {
        String[] a = getScriptArgs();
        String mode = a[0], inp = a[1], out = a[2];
        Listing listing = currentProgram.getListing();
        ReferenceManager rm = currentProgram.getReferenceManager();
        FunctionManager fm = currentProgram.getFunctionManager();
        BufferedReader br = new BufferedReader(new FileReader(inp));
        PrintWriter w = new PrintWriter(new BufferedWriter(new FileWriter(out)));
        String line;
        while ((line = br.readLine()) != null) {
            line = line.trim();
            if (line.isEmpty()) continue;
            long val = Long.parseLong(line.replace("0x", ""), 16);
            Address addr = currentProgram.getAddressFactory().getDefaultAddressSpace().getAddress(val);
            if (mode.equals("funcdetail")) {
                Function f = fm.getFunctionAt(addr);
                if (f == null) f = fm.getFunctionContaining(addr);
                if (f == null) { w.printf("%x\tNOFUNC%n", val); continue; }
                long fe = f.getEntryPoint().getOffset();
                InstructionIterator ii = listing.getInstructions(f.getBody(), true);
                while (ii.hasNext()) {
                    Instruction in = ii.next();
                    long off = in.getAddress().getOffset() - fe;
                    StringBuilder tg = new StringBuilder();
                    for (Reference ref : in.getReferencesFrom()) {
                        if (ref.getReferenceType().isCall() || ref.getReferenceType().isData())
                            tg.append(Long.toHexString(ref.getToAddress().getOffset())).append(",");
                    }
                    w.printf("%x\t%x\t%s\t%s%n", fe, off, in.getMnemonicString(), tg.toString());
                }
            } else if (mode.equals("containing")) {
                Function f = fm.getFunctionContaining(addr);
                w.printf("%x\t%s%n", val, f != null ? Long.toHexString(f.getEntryPoint().getOffset()) : "-");
            } else if (mode.equals("refsto")) {
                ReferenceIterator it = rm.getReferencesTo(addr);
                while (it.hasNext()) {
                    Reference ref = it.next();
                    Address from = ref.getFromAddress();
                    Function f = fm.getFunctionContaining(from);
                    String fe = (f != null) ? Long.toHexString(f.getEntryPoint().getOffset()) : "-";
                    w.printf("%x\t%x\t%s%n", val, from.getOffset(), fe);
                }
            } else {
                Instruction ins = listing.getInstructionAt(addr);
                StringBuilder sb = new StringBuilder();
                if (ins != null) {
                    for (Reference ref : ins.getReferencesFrom()) {
                        if (ref.getReferenceType().isData() || ref.getReferenceType().isCall())
                            sb.append(Long.toHexString(ref.getToAddress().getOffset())).append(",");
                    }
                }
                w.printf("%x\t%s%n", val, sb.toString());
            }
        }
        br.close(); w.close();
        println("RESOLVEDATA done " + mode);
    }
}
