#!/usr/bin/env python3
"""Build-time only: let SystemConfig & PackageManager use runtime GPS availability."""
from pathlib import Path
import argparse,hashlib,os,re,struct,subprocess,tempfile,zipfile,zlib
TYPE='Lcom/android/internal/pm/RoSystemFeatures;'
FEATURE='android.hardware.location.gps'
def require(condition,msg):
    if not condition: raise ValueError(msg)
def disasm(dex,root):
    subprocess.run(['baksmali','disassemble','-a','35','--classes',TYPE,str(dex),'-o',str(root)],check=True)
    return (root/(TYPE[1:-1]+'.smali')).read_text()
def normalize(data):
    raw=bytearray(data)
    require(raw[:4]==b'dex\n' and int.from_bytes(raw[32:36],'little')==len(raw),'Invalid DEX')
    require(raw[12:32]==hashlib.sha1(raw[32:]).digest() and zlib.adler32(raw[12:])==int.from_bytes(raw[8:12],'little'),'Input integrity')
    with tempfile.TemporaryDirectory() as temp:
        p=Path(temp)
        orig=p/'original.dex'
        orig.write_bytes(raw)
        baseline=disasm(orig,p/'old')
        result=subprocess.check_output(['java','-cp','/usr/share/java/dexlib2.jar:/usr/share/java/guava.jar',str(Path(__file__).with_name('SpxGpsFeature.java')),str(orig)],text=True)
        selection,default=map(int,result.split())
        require(all(112<=v<len(raw)-1 and v%2==0 for v in [selection,default]),'unexpected dispatch')
        raw[selection:selection+2]=raw[default:default+2]
        raw[12:32]=hashlib.sha1(raw[32:]).digest()
        struct.pack_into('<I',raw,8,zlib.adler32(raw[12:]))
        out=p/'runtime.dex'
        out.write_bytes(raw)
        updated=disasm(out,p/'new')
        pattern=r'(const-string v\d+, "'+re.escape(FEATURE)+r'".{1,400}?const/4 v\d+, )0x[0-9a-f]+'
        target,n=re.subn(pattern,r'\g<1>-0x1',baseline,flags=re.S)
        require(n==1 and target==updated,'Unexpected round-trip code change')
        require(len(raw)==len(data) and sum(a!=b for a,b in zip(data[32:],raw[32:]))==1,'DEX layout drift')
    return bytes(raw)
def patch(source,target):
    require(not target.exists() and source.resolve()!=target.resolve(),'Fresh target required')
    blob=bytearray(source.read_bytes())
    with zipfile.ZipFile(source) as jar:
        require(jar.testzip() is None,'Input ZIP CRC mismatch')
        require(not any(re.match(r'META-INF/.*\.(RSA|DSA|EC|SF)$',f,re.I) for f in jar.namelist()),'Signed jar needs platform rebuild')
        choices=[f for f in jar.namelist() if re.fullmatch('classes[0-9]*[.]dex',f) and FEATURE.encode() in jar.read(f) and TYPE.encode() in jar.read(f) and b'maybeHasFeature' in jar.read(f)]
        candidates=[]
        with tempfile.TemporaryDirectory() as tmp:
            for f in choices:
                file=Path(tmp)/f;file.write_bytes(jar.read(f))
                if TYPE in subprocess.check_output(['baksmali','list','classes',file],text=True).splitlines():candidates.append(f)
        require(len(candidates)==1,'Expect one generated read-only feature class')
        name=candidates[0]; info=jar.getinfo(name)
        old=jar.read(info)
        updated=normalize(old)
        require(info.compress_type==zipfile.ZIP_STORED and info.flag_bits==0,'Expected aligned stored dex')
        offset=info.header_offset
        fn,extra=struct.unpack_from('<HH',blob,offset+26)
        start=offset+30+fn+extra
        require(start%4==0 and blob[start:start+len(old)]==old,'Unexpected member encoding')
        # Update the target member in place within the copy, preserving zip alignment.
        blob[start:start+len(old)]=updated
        central=jar.start_dir
        for f in jar.infolist():
            require(blob[central:central+4]==b'PK\x01\x02','Invalid zip directory')
            if f.filename==name:break
            central+=46+sum(struct.unpack_from('<HHH',blob,central+28))
        require(struct.unpack_from('<I',blob,central+42)[0]==offset,'Member offset mismatch')
        for pos in (offset+14,central+16):
            require(struct.unpack_from('<I',blob,pos)[0]==info.CRC,'Original CRC')
            struct.pack_into('<I',blob,pos,zlib.crc32(updated))
        with tempfile.TemporaryDirectory(dir=target.parent) as d:
            out=Path(d)/'framework.jar'
            out.write_bytes(blob)
            with zipfile.ZipFile(out) as result:
                require(result.testzip() is None and result.namelist()==jar.namelist(),'Invalid result')
                require(all(result.read(x)==(updated if x==name else jar.read(x)) for x in jar.namelist()),'Unrelated member changed')
            os.link(out,target)
    print('Dynamic GPS feature:',name,'only; all other entries identical. Output',hashlib.sha256(blob).hexdigest())
if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source',type=Path); cli.add_argument('target',type=Path)
    args=cli.parse_args();patch(args.source,args.target)
