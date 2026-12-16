// Host build helper for SPX: allow the standard runtime GPS feature declaration.
// Parse the generated read-only feature switch, never force hardware present.
import java.nio.file.*;
import java.util.*;
import org.jf.dexlib2.*;
import org.jf.dexlib2.dexbacked.*;
import org.jf.dexlib2.dexbacked.instruction.DexBackedInstruction;
import org.jf.dexlib2.iface.*;
import org.jf.dexlib2.iface.instruction.*;
import org.jf.dexlib2.iface.reference.*;
import org.jf.dexlib2.iface.instruction.formats.*;
class SpxGpsFeature {
    static void check(boolean b) { if(!b) throw new IllegalArgumentException("Unexpected RoSystemFeatures layout"); }
    static int address(Instruction i) { return ((DexBackedInstruction)i).instructionStart; }
    static int target(Instruction i) {return address(i)+2*((OffsetInstruction)i).getCodeOffset();}
    static final String KEY="android.hardware.location.gps";
    public static void main(String[] a) throws Exception {
        check(a.length==1);
        DexBackedDexFile dex=DexFileFactory.loadDexFile(new java.io.File(a[0]),Opcodes.forApi(35));
        int matched=0;
        for(ClassDef c:dex.getClasses()){
            if(!c.getType().equals("Lcom/android/internal/pm/RoSystemFeatures;"))continue;
            for(Method m:c.getMethods()){
                if(!m.getName().equals("maybeHasFeature"))continue;
                check(m.getReturnType().equals("Ljava/lang/Boolean;") && m.getParameterTypes().toString().equals("[Ljava/lang/String;, I]"));
                List<Instruction> ins=new ArrayList<>();
                Map<Integer,Instruction> pc=new HashMap<>();
                for(Instruction i:m.getImplementation().getInstructions()){ins.add(i);pc.put(address(i),i);}
                int k=-1, sw=-1;
                for(int n=0;n<ins.size();n++){
                    Instruction i=ins.get(n);
                    if(i.getOpcode()==Opcode.PACKED_SWITCH){check(sw<0);sw=n;}
                    if(i.getOpcode()==Opcode.CONST_STRING && KEY.equals(((StringReference)((ReferenceInstruction)i).getReference()).getString())){
                        check(k<0); k=n;
                    }
                }
                if(k<0)continue;
                check(sw>k+5 && ins.get(k+1).getOpcode()==Opcode.INVOKE_VIRTUAL);
                MethodReference eq=(MethodReference)((ReferenceInstruction)ins.get(k+1)).getReference();
                check(eq.getName().equals("equals") && eq.getDefiningClass().equals("Ljava/lang/Object;"));
                check(ins.get(k+2).getOpcode()==Opcode.MOVE_RESULT && ins.get(k+3).getOpcode()==Opcode.IF_EQZ);
                Instruction selection=ins.get(k+4), fallback=ins.get(sw-1), jump=ins.get(k+5), dispatch=ins.get(sw);
                check(jump.getOpcode()==Opcode.GOTO && target(jump)==address(dispatch));
                check(selection.getOpcode()==Opcode.CONST_4 && fallback.getOpcode()==Opcode.CONST_4);
                int reg=((OneRegisterInstruction)dispatch).getRegisterA();
                check(((OneRegisterInstruction)selection).getRegisterA()==reg && ((OneRegisterInstruction)fallback).getRegisterA()==reg);
                int def=((NarrowLiteralInstruction)fallback).getNarrowLiteral();
                int index=((NarrowLiteralInstruction)selection).getNarrowLiteral();
                check(def==-1 && index>=0);
                Instruction ret=ins.get(sw+1);
                check(ret.getOpcode()==Opcode.RETURN_OBJECT && ins.get(0).getOpcode()==Opcode.CONST_4);
                int nullReg=((OneRegisterInstruction)ret).getRegisterA();
                check(((OneRegisterInstruction)ins.get(0)).getRegisterA()==nullReg && ((NarrowLiteralInstruction)ins.get(0)).getNarrowLiteral()==0 && nullReg!=reg);
                boolean found=false;
                for(SwitchElement e:((SwitchPayload)pc.get(target(dispatch))).getSwitchElements()){
                    check(e.getKey()!=def);
                    if(e.getKey()!=index)continue;
                    Instruction call=pc.get(address(dispatch)+2*e.getOffset());
                    check(call.getOpcode()==Opcode.INVOKE_STATIC);
                    MethodReference val=(MethodReference)((ReferenceInstruction)call).getReference();
                    check(val.getDefiningClass().equals("Ljava/lang/Boolean;") && val.getName().equals("valueOf"));
                    int v=((FiveRegisterInstruction)call).getRegisterC();
                    boolean zero=false;
                    for(int n=0;n<k;n++)if(ins.get(n).getOpcode()==Opcode.CONST_4 && ((OneRegisterInstruction)ins.get(n)).getRegisterA()==v)
                        zero=((NarrowLiteralInstruction)ins.get(n)).getNarrowLiteral()==0;
                    check(zero && v!=reg);
                    found=true;
                }
                check(found);
                System.out.printf("%d %d%n",address(selection),address(fallback));
                matched++;
            }
        }
        check(matched==1);
    }
}
