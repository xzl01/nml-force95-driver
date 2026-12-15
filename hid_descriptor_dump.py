import subprocess, re
out=subprocess.run(['ioreg','-r','-c','IOHIDDevice','-l','-w','0'],capture_output=True,text=True).stdout
blocks=out.split('+-o ')
for b in blocks:
    if 'Force Sensor' in b and 'HIDReportDescriptor' in b:
        m=re.search(r'"HIDReportDescriptor" = <([0-9a-fA-F ]+)>', b)
        if m:
            data=bytes.fromhex(m.group(1).replace(' ',''))
            print('descriptor bytes',len(data)); break
else: raise SystemExit('no descriptor')
i=0; usage_page=0; usages=[]; usemin=None; usemax=None; rs=0; rc=0; rid=0
while i<len(data):
    b=data[i]; size=[0,1,2,4][b&3]; val=int.from_bytes(data[i+1:i+1+size],'little') if size else 0; typ=(b>>2)&3; tag=b>>4; i+=1+size
    if typ==0 and tag==0: usage_page=val
    elif typ==0 and tag==1: usages.append(val)
    elif typ==0 and tag==2: usemin=val
    elif typ==0 and tag==3: usemax=val
    elif typ==1 and tag==0: usages.append((usage_page<<16)|val)
    elif typ==1 and tag==1: usemin=val
    elif typ==1 and tag==2: usemax=val
    elif typ==2 and tag==0:  # usage page? actually global tag0 is usage page. skip
        pass
    elif typ==1 and tag==8: rid=val
    elif typ==1 and tag==7: rs=val
    elif typ==1 and tag==9: rc=val
    elif typ==0 and tag==8:  # Input
        us=[hex(u) for u in usages] if usages else [hex(usemin),hex(usemax)]; print('IN  rid=0x%02X usages=%s rs=%d rc=%d'%(rid,us,rs,rc))
    elif typ==0 and tag==9:  # Output
        us=[hex(u) for u in usages] if usages else [hex(usemin),hex(usemax)]; print('OUT rid=0x%02X usages=%s rs=%d rc=%d'%(rid,us,rs,rc))
    elif typ==0 and tag==11:  # Feature
        us=[hex(u) for u in usages] if usages else [hex(usemin),hex(usemax)]; print('FEAT rid=0x%02X usages=%s rs=%d rc=%d'%(rid,us,rs,rc))
    elif typ==0 and tag in (10,12): pass
    if typ==0: usages=[]; usemin=usemax=None
