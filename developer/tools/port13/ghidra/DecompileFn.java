import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.listing.*;
import java.io.*;
public class DecompileFn extends GhidraScript {
    public void run() throws Exception {
        String[] a=getScriptArgs(); String inp=a[0], out=a[1];
        DecompInterface dec=new DecompInterface(); dec.setOptions(new DecompileOptions());
        dec.openProgram(currentProgram);
        FunctionManager fm=currentProgram.getFunctionManager();
        BufferedReader br=new BufferedReader(new FileReader(inp));
        PrintWriter w=new PrintWriter(new BufferedWriter(new FileWriter(out)));
        String line;
        while((line=br.readLine())!=null){ line=line.trim(); if(line.isEmpty())continue;
            long v=Long.parseLong(line.replace("0x",""),16);
            var addr=currentProgram.getAddressFactory().getDefaultAddressSpace().getAddress(v);
            Function f=fm.getFunctionContaining(addr);
            if(f==null){w.println("// NOFUNC "+line);continue;}
            DecompileResults dr=dec.decompileFunction(f,30,monitor);
            w.println("// ===== "+Long.toHexString(f.getEntryPoint().getOffset())+" =====");
            w.println(dr.getDecompiledFunction()!=null?dr.getDecompiledFunction().getC():"// decompile failed");
        }
        br.close(); w.close(); dec.dispose(); println("DECOMPILEDONE");
    }
}
