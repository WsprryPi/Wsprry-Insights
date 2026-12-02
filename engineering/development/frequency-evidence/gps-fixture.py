import json, subprocess, shlex, hashlib, hmac
from pathlib import Path
root=Path('/private/tmp/insights-applied-periods')
build=root/'pico-build'
src=root/'pico/tests/standalone_tests.cpp'
s=src.read_text().replace("if (boot == 'b' || boot == 'c') {","{")
s=s.replace("config.manual_correction_ppb = 1000;", "config.manual_correction_ppb = boot == 'b' ? -125 : 0;")
s=s.replace("""history_run(argv[2], "PJ4/AA0NT", "EM18IG", 'a', 1, 2);""","")
s=s.replace("""history_run(argv[2], "AA0NT/Q", "EM18", 'c', 3, 1);""","""history_run(argv[2], "AA0NT", "EM18IG", 'a', 3, 1);""")
s=s.replace("""history_run(argv[2], "<AA0NT>", "EM18IG", 'd', 4, 1);""","")
overlay=root/'gps-standalone.cpp'
overlay.write_text(s)
cmd=next(v['command'] for v in json.loads((build/'compile_commands.json').read_text()) if v['file']==str(src))
args=shlex.split(cmd)
args[args.index('-o')+1]=str(root/'gps.o')
args[args.index(str(src))]=str(overlay)
subprocess.run([args[0],'-I'+str(src.parent),*args[1:]],cwd=build,check=True)
args=shlex.split((build/'CMakeFiles/standalone_tests.dir/link.txt').read_text())
args[args.index('-o')-1]=str(root/'gps.o')
args[args.index('-o')+1]=str(root/'gps-tests')
subprocess.run(args,cwd=build,check=True)
proc=subprocess.Popen([root/'gps-tests','--history-pair','2'*32],text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
codes=[]
for line in proc.stdout:
    w=json.loads(line)
    body=json.dumps(w[:-1],separators=(',',':')).encode()
    if w[1]=='completion':
        codes.append(w[9][15])
    ack=json.dumps([w[0],'ack',*w[2:9],[w[1],hashlib.sha256(body).hexdigest()]],separators=(',',':'))
    tag=hmac.digest(bytes([0x55])*32,b'wsprry-history-udp/1 pi-to-pico\0'+ack.encode(),'sha256').hex()
    proc.stdin.write(ack[:-1]+',"%s"]\n'%tag)
    proc.stdin.flush()
assert proc.wait()==0
assert codes==['m18623','p1d4c0186a0'], codes
print('GPS-qualified UTC on both executions. Manual then PPS completion codes:', codes)
